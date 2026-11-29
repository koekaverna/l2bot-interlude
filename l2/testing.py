"""SDK fakes for testing bot logic: a client with no network but a real event bus.

    c = FakeClient(reply=lambda pkt: [E.TradeStarted(7, [])] if pkt[0] == 0x15 else [])
    body = Body(c)                  # the real body on top of the fake
    c.emit(E.Died(5, False, False))  # an event "from the server", right now
    c.sent                          # the bytes sent (compare with the packet builders in the SDK tests)
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from .events import Event, Events


class FakeLog:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def event(self, name: str, **kw) -> None:
        self.events.append((name, kw))

    def packet(self, *a, **k) -> None:
        pass

    def names(self) -> list[str]:
        return [n for n, _ in self.events]


class FakeClient:
    """reply(packet_bytes) -> [Event]: the server's answer to a sent packet (broadcast on the next
    step of the event loop, like a real network reply)."""

    def __init__(self, world=None, reply=None, log=None) -> None:
        self.log = log or FakeLog()
        self.events = Events(self.log)
        self.world = world if world is not None else SimpleNamespace(me=None)
        self.sent: list[bytes] = []
        self.reply = reply or (lambda pkt: [])
        self.closed = asyncio.Event()
        self._last_action = 0.0

    def emit(self, ev: Event) -> None:
        self.events.emit(ev)

    async def send(self, pkt: bytes) -> None:
        self.sent.append(pkt)
        for ev in self.reply(pkt):
            asyncio.get_running_loop().call_soon(self.events.emit, ev)

    async def send_action(self, pkt: bytes) -> None:
        await self.send(pkt)

    async def close(self) -> None:
        self.closed.set()
        self.events.close("test")
