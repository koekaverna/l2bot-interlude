"""SDK: the event bus, translating packets into events, body commands on top of events."""

from __future__ import annotations

import asyncio
import struct
from dataclasses import fields
from types import SimpleNamespace

import pytest

from l2 import events as E
from l2.body import Body
from l2.model import ChatType, Hit, ItemInfo, TradeItem
from l2.protocol.game import packets as p
from l2.protocol.game import to_events as TE
from l2.protocol.game import trade as T
from l2.sysmsg import SM_TRADE_DENIED


class Log:
    def __init__(self):
        self.events = []

    def event(self, name, **kw):
        self.events.append((name, kw))


def run(coro):
    return asyncio.run(coro)


# --- the bus -------------------------------------------------------------------------------------------


def test_on_calls_handler_for_type_and_subclass():
    bus, got = E.Events(), []
    bus.on(E.Died, got.append)
    bus.on(E.Event, lambda e: got.append(("any", type(e).__name__)))
    bus.emit(E.Died(1, False, False))
    bus.emit(E.Revived(1))
    assert got == [E.Died(1, False, False), ("any", "Died"), ("any", "Revived")]


def test_key_replaces_previous_subscription():
    bus, got = E.Events(), []
    bus.on(E.Died, lambda e: got.append("old"), key="combat")
    bus.on(E.Died, lambda e: got.append("new"), key="combat")
    bus.emit(E.Died(1, False, False))
    assert got == ["new"]
    bus.off("combat")
    bus.emit(E.Died(1, False, False))
    assert got == ["new"]
    assert not bus.subscribed("combat")


def test_subscription_off_and_handler_error_is_logged():
    log = Log()
    bus, got = E.Events(log), []
    sub = bus.on(E.Died, lambda e: 1 / 0)
    bus.on(E.Died, got.append)
    bus.emit(E.Died(5, False, False))
    assert got and log.events[0][0] == "listener_error"
    sub.off()
    bus.emit(E.Died(6, False, False))
    assert len(log.events) == 1


def test_wait_listens_from_call_not_from_await():
    async def go():
        bus = E.Events()
        fut = bus.wait(E.TradeRequested, lambda e: e.sender_id == 7, timeout=1)
        bus.emit(E.TradeRequested(3))
        bus.emit(E.TradeRequested(7))  # arrived before the await
        return await fut
    assert run(go()) == E.TradeRequested(7)


def test_wait_timeout_and_close_give_none():
    async def go():
        bus = E.Events()
        t = await bus.wait(E.Died, timeout=0.01)
        fut = bus.wait(E.Died)
        bus.close("bye")
        return t, await fut, bus.wait(E.Died).result(), bus._waiters
    t, closed, after, waiters = run(go())
    assert t is None and closed is None and after is None and waiters == []


def test_cancelled_wait_is_removed():
    async def go():
        bus = E.Events()
        fut = bus.wait(E.Died)
        fut.cancel()
        await asyncio.sleep(0)
        return bus._waiters
    assert run(go()) == []


def test_close_emits_disconnected():
    bus, got = E.Events(), []
    bus.on(E.Disconnected, got.append)
    bus.close("eof")
    assert got == [E.Disconnected("eof")]


# --- translating packets --------------------------------------------------------------------------------


@pytest.mark.parametrize("pkt_cls,ev_cls", list(TE._SAME.items()), ids=lambda c: c.__name__)
def test_event_fields_exist_in_packet(pkt_cls, ev_cls):
    pkt_fields = {f.name for f in fields(pkt_cls)}
    missing = [f.name for f in fields(ev_cls) if f.name not in pkt_fields]
    assert not missing, f"{ev_cls.__name__}: missing from {pkt_cls.__name__}: {missing}"


def test_to_event_copies_fields():
    ev = TE.to_event(p.Attack(10, [Hit(20, 55, 0x20)]))
    assert ev == E.Attack(10, [Hit(20, 55, 0x20)]) and ev.hits[0].crit
    assert TE.to_event(p.SystemMessage(119, ["x"])) == E.SystemMsg(119, ["x"])
    assert TE.to_event(p.ChangeWaitType(5, 0)) == E.SitChanged(5, True)
    assert TE.to_event(p.ChangeWaitType(5, 1)) == E.SitChanged(5, False)
    assert TE.to_event(p.JoinParty(1)) == E.PartyAnswer(True)
    assert TE.to_event(T.TradeDone(1)) == E.TradeFinished(1)
    assert TE.to_event(p.NetPing(1)) is None


def test_unknown_packets_parsed():
    launched = TE.to_event(p.Unknown(0x76, struct.pack("<iiiiii", 1, 1011, 3, 2, 50, 60)))
    assert launched == E.SkillLaunched(1, 1011, 3, [50, 60])
    assert TE.to_event(p.Unknown(0x49, struct.pack("<i", 9))) == E.SkillCanceled(9)
    spelled = TE.to_event(p.Unknown(0xEE, struct.pack("<iii", 0, 4, 1) + struct.pack("<ihi", 1040, 2, 1200)))
    assert spelled == E.PartyBuffs(4, {1040: (2, 1200)})
    assert TE.to_event(p.Unknown(0x6D, struct.pack("<iii", 2, 5000, 5000))) == E.Gauge(2, 5000, 5000)
    assert TE.to_event(p.Unknown(0x99, b"\x01")) == E.RawPacket(0x99, b"\x01")
    assert TE.to_event(p.Unknown(0x76, b"\x01\x02")) == E.RawPacket(0x76, b"\x01\x02")  # garbled — passed through as-is


def test_protocol_types_are_model_types():
    assert p.ItemInfo is ItemInfo and p.Hit is Hit and T.TradeItem is TradeItem


# --- body commands ---------------------------------------------------------------------------------------


class FakeClient:
    """Sent packets are recorded in sent; the server's answer is a function reply(packet_bytes) -> [event]."""

    def __init__(self, reply=None):
        self.events = E.Events()
        self.log = Log()
        self.sent: list[bytes] = []
        self.reply = reply or (lambda pkt: [])
        self.world = SimpleNamespace(me=SimpleNamespace(pos=lambda: (0, 0, 0), sitting=False))

    async def send(self, pkt: bytes) -> None:
        self.sent.append(pkt)
        for ev in self.reply(pkt):
            asyncio.get_running_loop().call_soon(self.events.emit, ev)

    async def send_action(self, pkt: bytes) -> None:
        await self.send(pkt)


def _op(pkt: bytes) -> int:
    return pkt[0]


def test_trade_request_ok_and_denied():
    async def go(answer):
        c = FakeClient(lambda pkt: [answer] if _op(pkt) == 0x15 else [])
        b = Body(c)
        b._throttle_transaction = _noop
        return await b.trade.request(42, timeout=1), [_op(x) for x in c.sent]
    assert run(go(E.TradeStarted(42, []))) == ("ok", [0x15])
    reason, ops = run(go(E.SystemMsg(SM_TRADE_DENIED, [])))
    assert reason == "denied" and ops == [0x15, 0x17]  # the refusal — plus cancelling the hanging window


def test_trade_full_give_flow():
    def reply(pkt):
        op = _op(pkt)
        if op == 0x44:
            return [E.TradeStarted(7, [])]
        if op == 0x16:
            return [E.TradeOwnItemAdded(TradeItem(1, 57, 100, 4, 0))]
        if op == 0x17 and pkt[1] == 1:
            return [E.TradeFinished(1)]
        return []

    async def go():
        c = FakeClient(reply)
        b = Body(c)
        b._throttle_transaction = _noop
        ok = (await b.trade.accept(timeout=1), await b.trade.add(1, 100, timeout=1), await b.trade.confirm(timeout=1))
        return ok, [_op(x) for x in c.sent]
    assert run(go()) == ((True, True, True), [0x44, 0x16, 0x17])


def test_trade_partner_item_timeout_cancels():
    async def go():
        c = FakeClient()
        b = Body(c)
        return await b.trade.partner_item(timeout=0.01), [_op(x) for x in c.sent]
    assert run(go()) == (None, [0x17])


def test_cast_no_wait_and_chat():
    async def go():
        c = FakeClient()
        b = Body(c)
        await b.cast(1177, wait=False)
        await b.chat.say("hi", ChatType.PARTY)
        await b.party.invite("bob")
        await b.chat.emote(3)
        return c.sent
    sent = run(go())
    assert sent[0] == p.magic_skill_use(1177)
    assert sent[1] == p.say("hi", 3)
    assert sent[2] == p.request_join_party("bob")
    assert sent[3] == bytes([0x1B]) + struct.pack("<i", 3)


def test_refresh_quests_waits_for_list():
    async def go():
        c = FakeClient(lambda pkt: [E.QuestsLoaded({101: 2})] if pkt == p.request_quest_list() else [])
        return await Body(c).refresh_quests(timeout=1)
    assert run(go()) == {101: 2}


async def _noop(*a, **k):
    return None
