"""Trade between players, Interlude per the public Mobius CT_0_Interlude.

A new module rather than a patch to packets.py: the logic imports it on hot reload,
and its server packets are registered in the common SERVER_PACKETS table without restarting the process.

Client → server (ClientPackets.java):
  0x15 TradeRequest        d objectId of the target (≤150 in 3D, no targeting required)
  0x16 AddTradeItem        d tradeId (the server ignores it), d item objectId, d count
  0x17 TradeDone           d 1 — confirm, 0 — cancel (transaction flood protector)
  0x44 AnswerTradeRequest  d 1 — accept, 0 — decline (the request lives 15 s: Player.REQUEST_TIMEOUT)

Server → client (ServerPackets.java):
  0x5E SendTradeRequest    d objectId of the offerer
  0x1E TradeStart          d partnerOid, h n, n × [h type1, d oid, d itemId, d count, h type2, h 0,
                           d bodyPart, h enchant, h 0, h customType2]
  0x20 TradeOwnAdd /
  0x21 TradeOtherAdd       h 1, h type1, d oid, d itemId, d count, h type2, h customType1, d bodyPart,
                           h enchant, h 0, h customType2
  0x22 TradeDone           d 1 — the trade went through (or was closed), 0 — cancelled
  0x74 TradeUpdate         h n, n × [h 3|2, h type1, d oid, d itemId, d remaining, h type2, h 0, d bodyPart,
                           h enchant, h 0, h 0]
  0x7C TradeOtherDone      (empty) — the partner confirmed
"""

from __future__ import annotations

from dataclasses import dataclass

from ...model import TradeItem
from ..buffer import PacketWriter
from .packets import server_packet

from ...sysmsg import (SM_ALREADY_TRADING, SM_NOT_ONLINE, SM_OUT_OF_RANGE, SM_PARTNER_BUSY,  # noqa: E402,F401
                       SM_TRADE_BEGIN, SM_TRADE_CANCELED, SM_TRADE_CONFIRMED, SM_TRADE_DENIED, SM_TRADE_OK,
                       SM_TRADE_REQUESTED, TRADE_FAIL)


def _read_item(r) -> TradeItem:
    r.u16()  # type1
    oid, item_id, count = r.i32(), r.i32(), r.i32()
    type2 = r.u16()
    r.u16()
    r.i32()  # bodyPart
    enchant = r.u16()
    r.u16()
    r.u16()
    return TradeItem(oid, item_id, count, type2, enchant)


@server_packet(0x5E)
@dataclass
class SendTradeRequest:
    sender_id: int

    @classmethod
    def parse(cls, r):
        return cls(r.i32())


@server_packet(0x1E)
@dataclass
class TradeStart:
    partner_id: int
    items: list[TradeItem]

    @classmethod
    def parse(cls, r):
        partner = r.i32()
        return cls(partner, [_read_item(r) for _ in range(r.u16())])


@server_packet(0x20)
@dataclass
class TradeOwnAdd:
    item: TradeItem

    @classmethod
    def parse(cls, r):
        r.u16()  # item count — always 1
        return cls(_read_item(r))


@server_packet(0x21)
@dataclass
class TradeOtherAdd:
    item: TradeItem

    @classmethod
    def parse(cls, r):
        r.u16()
        return cls(_read_item(r))


@server_packet(0x22)
@dataclass
class TradeDone:
    result: int  # 1 — finished, 0 — cancelled

    @classmethod
    def parse(cls, r):
        return cls(r.i32())


@server_packet(0x74)
@dataclass
class TradeUpdate:
    items: list[TradeItem]  # count = how much is left in the inventory

    @classmethod
    def parse(cls, r):
        out = []
        for _ in range(r.u16()):
            r.u16()
            out.append(_read_item(r))
        return cls(out)


@server_packet(0x7C)
@dataclass
class TradeOtherDone:
    @classmethod
    def parse(cls, r):
        return cls()


def trade_request(object_id: int) -> bytes:
    return PacketWriter().u8(0x15).i32(object_id).getvalue()


def add_trade_item(object_id: int, count: int, trade_id: int = 0) -> bytes:
    return PacketWriter().u8(0x16).i32(trade_id).i32(object_id).i32(count).getvalue()


def trade_done(confirm: bool) -> bytes:
    return PacketWriter().u8(0x17).i32(int(confirm)).getvalue()


def answer_trade_request(accept: bool) -> bytes:
    return PacketWriter().u8(0x44).i32(int(accept)).getvalue()
