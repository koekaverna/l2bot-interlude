"""Blowfish in the L2 variant (Mobius commons/crypt/BlowfishEngine).

The key schedule is standard, but the 32-bit halves of the block are read and
written little-endian. So: swap the bytes of each word -> standard
Blowfish ECB -> swap them back.
"""

from __future__ import annotations

import struct

from cryptography.hazmat.decrepit.ciphers.algorithms import Blowfish
from cryptography.hazmat.primitives.ciphers import Cipher, modes


def _swap_words(data: bytes) -> bytes:
    n = len(data) // 4
    return struct.pack(f">{n}I", *struct.unpack(f"<{n}I", data))


class L2Blowfish:
    def __init__(self, key: bytes) -> None:
        self.key = bytes(key)
        self._cipher = Cipher(Blowfish(self.key), modes.ECB())

    def encrypt(self, data: bytes) -> bytes:
        if len(data) % 8:
            raise ValueError(f"length {len(data)} is not a multiple of 8")
        enc = self._cipher.encryptor()
        return _swap_words(enc.update(_swap_words(data)) + enc.finalize())

    def decrypt(self, data: bytes) -> bytes:
        if len(data) % 8:
            raise ValueError(f"length {len(data)} is not a multiple of 8")
        dec = self._cipher.decryptor()
        return _swap_words(dec.update(_swap_words(data)) + dec.finalize())
