"""XOR encryption of the Interlude game server (Mobius gameserver/network/Encryption.java).

The key is 16 bytes: 8 random ones from KeyPacket plus a constant tail (BlowFishKeygen).
Each byte is XORed with the key and the previous encrypted byte; after each packet
the key word at offset 8 is increased by the packet length. The incoming and outgoing
streams keep their own copies of the key.

Activation order: ProtocolVersion (from the client) and KeyPacket (from the server) go
unencrypted, everything after them is encrypted in both directions.
"""

from __future__ import annotations

import struct

KEY_TAIL = bytes.fromhex("c8279301a16c3197")


def full_key(key8: bytes) -> bytes:
    if len(key8) != 8:
        raise ValueError("expected 8 key bytes in KeyPacket")
    return bytes(key8) + KEY_TAIL


def _advance(key: bytearray, size: int) -> None:
    old = struct.unpack_from("<I", key, 8)[0]
    struct.pack_into("<I", key, 8, (old + size) & 0xFFFFFFFF)


class GameCrypt:
    def __init__(self) -> None:
        self._in: bytearray | None = None
        self._out: bytearray | None = None

    @property
    def enabled(self) -> bool:
        return self._in is not None

    def set_key(self, key16: bytes) -> None:
        self._in = bytearray(key16)
        self._out = bytearray(key16)

    def decrypt(self, data: bytes) -> bytes:
        if self._in is None:
            return data
        key = self._in
        out = bytearray(len(data))
        last = 0
        for i, enc in enumerate(data):
            out[i] = enc ^ key[i & 15] ^ last
            last = enc
        _advance(key, len(data))
        return bytes(out)

    def encrypt(self, data: bytes) -> bytes:
        if self._out is None:
            return data
        key = self._out
        out = bytearray(len(data))
        prev = 0
        for i, raw in enumerate(data):
            prev = raw ^ key[i & 15] ^ prev
            out[i] = prev
        _advance(key, len(data))
        return bytes(out)
