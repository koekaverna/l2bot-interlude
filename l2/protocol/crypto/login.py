"""Encryption of the Interlude login server (protocol 0xC621).

Sources in Mobius: loginserver/network/LoginEncryption.java,
commons/crypt/NewCrypt.java, loginserver/controller/ScrambledKeyPair.java,
loginserver/network/clientpackets/RequestAuthLogin.java.

Server -> client:
  * first packet (Init): an XOR pass with a random key, then Blowfish
    with the static key; no checksum;
  * the rest: checksum, then Blowfish with the session key from Init.
Client -> server: always checksum + Blowfish with the session key.
"""

from __future__ import annotations

import struct

from .blowfish import L2Blowfish

STATIC_BLOWFISH_KEY = bytes.fromhex("6b60cb5b82ce90b1cc2b6c556c6c6c6c")
RSA_EXPONENT = 65537
MASK32 = 0xFFFFFFFF


def _u32(data: bytes | bytearray, pos: int) -> int:
    return struct.unpack_from("<I", data, pos)[0]


def checksum_ok(data: bytes) -> bool:
    """NewCrypt.verifyChecksum: the XOR of all words except the last equals the last."""
    if len(data) % 4 or len(data) <= 4:
        return False
    acc = 0
    for pos in range(0, len(data) - 4, 4):
        acc ^= _u32(data, pos)
    return acc == _u32(data, len(data) - 4)


def append_checksum(data: bytearray) -> None:
    """NewCrypt.appendChecksum: write the checksum into the last 4 bytes."""
    acc = 0
    for pos in range(0, len(data) - 4, 4):
        acc ^= _u32(data, pos)
    struct.pack_into("<I", data, len(data) - 4, acc)


def dec_xor_pass(data: bytearray) -> None:
    """Inverse of NewCrypt.encXORPass.

    The forward pass goes word by word from byte 4 to size-8: key += plain; cipher = plain ^ key,
    and it leaves the final key at position size-8. We unroll from the end.
    """
    size = len(data)
    key = _u32(data, size - 8)
    pos = size - 12
    while pos >= 4:
        plain = _u32(data, pos) ^ key
        struct.pack_into("<I", data, pos, plain)
        key = (key - plain) & MASK32
        pos -= 4


def unscramble_modulus(scrambled: bytes) -> bytes:
    """Inverse of ScrambledKeyPair.scrambleModulus (steps 4, 3, 2, 1 in reverse order)."""
    if len(scrambled) != 0x80:
        raise ValueError(f"the RSA modulus must be 128 bytes, not {len(scrambled)}")
    m = bytearray(scrambled)
    for i in range(0x40):
        m[0x40 + i] ^= m[i]
    for i in range(4):
        m[0x0D + i] ^= m[0x34 + i]
    for i in range(0x40):
        m[i] ^= m[0x40 + i]
    for i in range(4):
        m[i], m[0x4D + i] = m[0x4D + i], m[i]
    return bytes(m)


def rsa_encrypt_credentials(modulus: bytes, user: str, password: str) -> bytes:
    """RequestAuthLogin block (old format, 128 bytes): login at 0x5E (14 bytes), password at 0x6C (16 bytes).

    RSA without padding, like the server's Cipher "RSA/ECB/nopadding".
    """
    user_b = user.encode("ascii")
    pass_b = password.encode("ascii")
    if len(user_b) > 14:
        raise ValueError("a login longer than 14 characters does not fit the old RequestAuthLogin format")
    if len(pass_b) > 16:
        raise ValueError("a password longer than 16 characters does not fit in RequestAuthLogin")
    block = bytearray(128)
    block[0x5E : 0x5E + len(user_b)] = user_b
    block[0x6C : 0x6C + len(pass_b)] = pass_b
    n = int.from_bytes(modulus, "big")
    c = pow(int.from_bytes(block, "big"), RSA_EXPONENT, n)
    return c.to_bytes(128, "big")


class LoginCrypt:
    def __init__(self) -> None:
        self._static = L2Blowfish(STATIC_BLOWFISH_KEY)
        self._session: L2Blowfish | None = None
        self._first = True

    def set_session_key(self, key: bytes) -> None:
        self._session = L2Blowfish(key)

    def decrypt(self, payload: bytes) -> bytes:
        """Decrypt a packet from the server (without the 2-byte length header)."""
        if self._first:
            self._first = False
            data = bytearray(self._static.decrypt(payload))
            dec_xor_pass(data)
            return bytes(data)
        if self._session is None:
            raise RuntimeError("the session key has not been received yet (no Init)")
        data = self._session.decrypt(payload)
        if not checksum_ok(data):
            raise ValueError("bad checksum of a login-server packet")
        return data

    def encrypt(self, packet: bytes) -> bytes:
        """Encrypt a client packet: pad to a multiple of 8 with room for the checksum, compute it, then Blowfish."""
        if self._session is None:
            raise RuntimeError("the session key has not been received yet (no Init)")
        size = (len(packet) + 4 + 7) // 8 * 8
        data = bytearray(size)
        data[: len(packet)] = packet
        append_checksum(data)
        return self._session.encrypt(bytes(data))
