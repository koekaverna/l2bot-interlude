"""Reading and writing L2 packet fields.

Everything is little-endian. Names match Mobius in meaning:
writeByte/readByte = u8, writeShort = u16/i16, writeInt = i32, writeLong = i64,
writeDouble = f64, writeString = str (UTF-16LE with a terminating zero).
"""

from __future__ import annotations

import struct


class PacketReader:
    def __init__(self, data: bytes, pos: int = 0) -> None:
        self.data = data
        self.pos = pos

    @property
    def remaining(self) -> int:
        return len(self.data) - self.pos

    def _unpack(self, fmt: str):
        size = struct.calcsize(fmt)
        if self.pos + size > len(self.data):
            raise ValueError(f"packet ended: need {size} bytes at position {self.pos}, have {self.remaining}")
        (value,) = struct.unpack_from(fmt, self.data, self.pos)
        self.pos += size
        return value

    def u8(self) -> int:
        return self._unpack("<B")

    def u16(self) -> int:
        return self._unpack("<H")

    def i16(self) -> int:
        return self._unpack("<h")

    def i32(self) -> int:
        return self._unpack("<i")

    def u32(self) -> int:
        return self._unpack("<I")

    def i64(self) -> int:
        return self._unpack("<q")

    def f64(self) -> float:
        return self._unpack("<d")

    def bytes(self, n: int) -> bytes:
        if self.pos + n > len(self.data):
            raise ValueError(f"packet ended: need {n} bytes at position {self.pos}, have {self.remaining}")
        chunk = self.data[self.pos : self.pos + n]
        self.pos += n
        return chunk

    def str(self) -> str:
        end = self.pos
        while end + 1 < len(self.data) and (self.data[end] or self.data[end + 1]):
            end += 2
        if end + 1 >= len(self.data):
            raise ValueError("string without a terminating zero")
        text = self.data[self.pos : end].decode("utf-16-le")
        self.pos = end + 2
        return text


class PacketWriter:
    def __init__(self) -> None:
        self._buf = bytearray()

    def u8(self, v: int) -> PacketWriter:
        self._buf += struct.pack("<B", v & 0xFF)
        return self

    def u16(self, v: int) -> PacketWriter:
        self._buf += struct.pack("<H", v & 0xFFFF)
        return self

    def i32(self, v: int) -> PacketWriter:
        self._buf += struct.pack("<I", v & 0xFFFFFFFF)
        return self

    def i64(self, v: int) -> PacketWriter:
        self._buf += struct.pack("<Q", v & 0xFFFFFFFFFFFFFFFF)
        return self

    def f64(self, v: float) -> PacketWriter:
        self._buf += struct.pack("<d", v)
        return self

    def bytes(self, b: bytes) -> PacketWriter:
        self._buf += b
        return self

    def str(self, s: str) -> PacketWriter:
        self._buf += s.encode("utf-16-le") + b"\x00\x00"
        return self

    def getvalue(self) -> bytes:
        return bytes(self._buf)
