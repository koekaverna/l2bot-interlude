"""Framing packets over TCP: 2 bytes of length (LE), the length includes the header itself."""

from __future__ import annotations

import asyncio

HEADER_SIZE = 2


async def read_frame(reader: asyncio.StreamReader) -> bytes:
    header = await reader.readexactly(HEADER_SIZE)
    size = int.from_bytes(header, "little") - HEADER_SIZE
    if size <= 0:
        raise ValueError(f"invalid packet length: {size + HEADER_SIZE}")
    return await reader.readexactly(size)


def make_frame(payload: bytes) -> bytes:
    size = len(payload) + HEADER_SIZE
    if size > 0xFFFF:
        raise ValueError(f"packet too large: {size}")
    return size.to_bytes(HEADER_SIZE, "little") + payload
