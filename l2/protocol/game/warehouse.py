"""Warehouse (private and clan), Interlude per the public Mobius CT_0_Interlude.

A new module rather than a patch to packets.py (like trade.py): the logic imports it on hot reload,
and its server packets are registered in the common SERVER_PACKETS table without restarting the process.

Dialogue (bypass from the warehouse-keeper's html, npc_<oid>_<command>; handlers ClanWarehouse / PrivateWarehouse):
  DepositC / DepositP   -> the server sends WareHouseDepositList (ONLY the player's items that can be deposited)
  WithdrawC / WithdrawP -> the server sends WareHouseWithdrawalList (the warehouse contents; clan — only with the
                           ACCESS_WAREHOUSE right, and with AltMembersCanWithdrawFromClanWH=False — only the clan leader;
                           an empty warehouse — SystemMessage «no items have been deposited», no list)
  The clan warehouse requires clan level >= 1 (otherwise SystemMessage 710 in reply to DepositC/WithdrawC).

Server -> client:
  0x41 WareHouseDepositList     h kind (1 private, 2 clan, 3 castle, 4 freight), d adena, h n, n × entry
  0x42 WareHouseWithdrawalList  the same; entry (40 bytes):
        h type1, d objectId, d itemId, d count, h type2, h customType1, d bodyPart, h enchant, h 0,
        h customType2, d objectId, d aug1, d aug2
Client -> server:
  0x31 SendWareHouseDepositList   d n, n × [d objectId, d count]   (a fee of 30 adena per view; ≤150 in 3D to the warehouse keeper)
  0x32 SendWareHouseWithDrawList  d n, n × [d objectId, d count]   (clan — only the leader, see above)
"""

from __future__ import annotations

from dataclasses import dataclass

from ...model import WhItem
from ..buffer import PacketWriter
from .packets import server_packet

WH_PRIVATE, WH_CLAN, WH_CASTLE, WH_FREIGHT = 1, 2, 3, 4
from ...model import WAREHOUSE_FEE_PER_ITEM as FEE_PER_ITEM  # noqa: E402,F401
from ...sysmsg import (SM_CLAN_WH_LEVEL, SM_CLAN_WH_NO_RIGHT, SM_NOT_ENOUGH_ADENA,  # noqa: E402,F401
                       SM_QUANTITY_EXCEEDED, SM_TOO_FAR, SM_WH_EMPTY)
from ...sysmsg import WAREHOUSE_FAIL as SM_FAIL  # noqa: E402,F401


def _read_item(r) -> WhItem:
    r.u16()  # type1
    oid, item_id, count = r.i32(), r.i32(), r.i32()
    type2 = r.u16()
    r.u16()  # customType1
    r.i32()  # bodyPart
    enchant = r.u16()
    r.u16()
    r.u16()  # customType2
    r.i32()  # objectId (duplicate)
    r.i32()
    r.i32()  # augmentation
    return WhItem(oid, item_id, count, type2, enchant)


@server_packet(0x41)
@dataclass
class WareHouseDepositList:
    kind: int
    adena: int
    items: list[WhItem]

    @classmethod
    def parse(cls, r):
        kind, adena = r.u16(), r.i32()
        return cls(kind, adena, [_read_item(r) for _ in range(r.u16())])


@server_packet(0x42)
@dataclass
class WareHouseWithdrawalList:
    kind: int
    adena: int
    items: list[WhItem]

    @classmethod
    def parse(cls, r):
        kind, adena = r.u16(), r.i32()
        return cls(kind, adena, [_read_item(r) for _ in range(r.u16())])


def deposit_items(items: list[tuple[int, int]]) -> bytes:
    """items — [(objectId, count)]."""
    w = PacketWriter().u8(0x31).i32(len(items))
    for oid, n in items:
        w.i32(oid).i32(n)
    return w.getvalue()


def withdraw_items(items: list[tuple[int, int]]) -> bytes:
    w = PacketWriter().u8(0x32).i32(len(items))
    for oid, n in items:
        w.i32(oid).i32(n)
    return w.getvalue()
