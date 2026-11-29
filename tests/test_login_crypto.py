"""Login encryption: verified against a mirror of the server side, rewritten from Mobius."""

import os
import random
import struct

from cryptography.hazmat.primitives.asymmetric import rsa

from l2.protocol.buffer import PacketReader, PacketWriter
from l2.protocol.crypto.blowfish import L2Blowfish
from l2.protocol.crypto.login import (
    STATIC_BLOWFISH_KEY,
    LoginCrypt,
    append_checksum,
    checksum_ok,
    dec_xor_pass,
    rsa_encrypt_credentials,
    unscramble_modulus,
)
from l2.protocol.login import packets as p

M32 = 0xFFFFFFFF


# --- the server side (a port of the Mobius Java code) -------------------------


def server_enc_xor_pass(data: bytearray, key: int) -> None:
    """NewCrypt.encXORPass(raw, 0, size, key)."""
    pos = 4
    end = len(data) - 8
    while pos < end:
        block = struct.unpack_from("<I", data, pos)[0]
        key = (key + block) & M32
        struct.pack_into("<I", data, pos, block ^ key)
        pos += 4
    struct.pack_into("<I", data, pos, key)


def server_encrypted_size(size: int, static: bool) -> int:
    """LoginEncryption.encryptedSize."""
    with_header = size + (8 if static else 4)
    with_header += 8 - with_header % 8
    return with_header + 8


def server_scramble(mod: bytes) -> bytes:
    """ScrambledKeyPair.scrambleModulus."""
    m = bytearray(mod)
    for i in range(4):
        m[i], m[0x4D + i] = m[0x4D + i], m[i]
    for i in range(0x40):
        m[i] ^= m[0x40 + i]
    for i in range(4):
        m[0x0D + i] ^= m[0x34 + i]
    for i in range(0x40):
        m[0x40 + i] ^= m[i]
    return bytes(m)


def server_encrypt(payload: bytes, session: L2Blowfish | None) -> bytes:
    """LoginEncryption.encrypt: static=True for the first packet."""
    static = session is None
    raw = bytearray(server_encrypted_size(len(payload), static))
    raw[: len(payload)] = payload
    if static:
        server_enc_xor_pass(raw, random.getrandbits(32))
        return L2Blowfish(STATIC_BLOWFISH_KEY).encrypt(bytes(raw))
    append_checksum(raw)
    return session.encrypt(bytes(raw))


# --- tests --------------------------------------------------------------------


def test_blowfish_matches_standard_vector_with_le_words():
    # Standard vector: key 0x00*8, block 0x00*8 -> 4EF997456198DD78 (big-endian words).
    ct = L2Blowfish(bytes(8)).encrypt(bytes(8))
    assert ct == bytes.fromhex("4597f94e78dd9861")


def test_blowfish_roundtrip():
    bf = L2Blowfish(os.urandom(16))
    data = os.urandom(64)
    assert bf.decrypt(bf.encrypt(data)) == data


def test_xor_pass_roundtrip():
    for size in (16, 24, 200, 208):
        original = bytearray(os.urandom(size - 8)) + bytearray(8)
        data = bytearray(original)
        server_enc_xor_pass(data, random.getrandbits(32))
        dec_xor_pass(data)
        assert data[: size - 8] == original[: size - 8]


def test_checksum():
    data = bytearray(os.urandom(28)) + bytearray(4)
    append_checksum(data)
    assert checksum_ok(bytes(data))
    data[3] ^= 1
    assert not checksum_ok(bytes(data))


def test_unscramble_modulus():
    mod = os.urandom(128)
    assert unscramble_modulus(server_scramble(mod)) == mod


def test_init_packet_decrypts_and_parses():
    modulus = os.urandom(128)
    bf_key = os.urandom(16)
    payload = (
        PacketWriter()
        .u8(0x00).i32(0x12345678).i32(p.PROTOCOL_REVISION)
        .bytes(server_scramble(modulus))
        .i32(0x29DD954E).i32(0x77C39CFC).i32(0x97ADB620).i32(0x07BDE0F7)
        .bytes(bf_key).u8(0)
        .getvalue()
    )
    crypt = LoginCrypt()
    init = p.parse_server_packet(crypt.decrypt(server_encrypt(payload, None)))
    assert isinstance(init, p.Init)
    assert init.session_id == 0x12345678
    assert init.protocol == p.PROTOCOL_REVISION
    assert init.blowfish_key == bf_key
    assert unscramble_modulus(init.scrambled_modulus) == modulus

    # The next server packet is already encrypted with the session key and carries a checksum.
    crypt.set_session_key(bf_key)
    gg = p.parse_server_packet(crypt.decrypt(server_encrypt(bytes([0x0B]) + struct.pack("<i", 0x12345678) + bytes(16), L2Blowfish(bf_key))))
    assert gg == p.GGAuth(response=0x12345678)


def test_client_packet_passes_server_checksum():
    bf_key = os.urandom(16)
    crypt = LoginCrypt()
    crypt._first = False
    crypt.set_session_key(bf_key)
    packet = p.auth_game_guard(42)
    raw = L2Blowfish(bf_key).decrypt(crypt.encrypt(packet))
    assert len(raw) % 8 == 0
    assert checksum_ok(raw)
    r = PacketReader(raw)
    assert r.u8() == 0x07 and r.i32() == 42
    assert r.remaining >= 16  # AuthGameGuard wants >= 20 bytes after the opcode, counting the sum


def test_rsa_credentials_offsets():
    key = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    nums = key.private_numbers()
    n = nums.public_numbers.n
    block = rsa_encrypt_credentials(n.to_bytes(128, "big"), "botuser", "secret123")
    plain = pow(int.from_bytes(block, "big"), nums.d, n).to_bytes(128, "big")
    assert plain[0x5E : 0x5E + 14].rstrip(b"\0") == b"botuser"
    assert plain[0x6C : 0x6C + 16].rstrip(b"\0") == b"secret123"


def test_server_list_parse():
    w = PacketWriter().u8(0x04).u8(1).u8(1)
    w.u8(1).bytes(bytes([127, 0, 0, 1])).i32(7777).u8(0).u8(1).u16(5).u16(1000).u8(1).i32(1).u8(0)
    w.u16(0).u8(0)
    sl = p.parse_server_packet(w.getvalue())
    assert isinstance(sl, p.ServerList)
    s = sl.servers[0]
    assert (s.server_id, s.ip, s.port, s.up, s.max_players) == (1, "127.0.0.1", 7777, True, 1000)
