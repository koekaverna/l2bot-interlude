"""Protocol-neutral SDK types: what the logic sees, with no binding to a protocol version.

Interlude packets (l2/protocol/game) parse bytes into these types; the world model (l2/world.py)
and events (l2/events.py) store and expose only these. When switching to another protocol,
the parsing changes, not these classes.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Hit:
    target_id: int
    damage: int
    flags: int

    # Flags from gameserver/model/Hit.java (Interlude): 0x10 soulshot, 0x20 crit, 0x40 shield, 0x80 miss.
    @property
    def miss(self) -> bool:
        return bool(self.flags & 0x80)

    @property
    def crit(self) -> bool:
        return bool(self.flags & 0x20)


@dataclass
class ItemInfo:
    """An item from one's own inventory."""
    object_id: int
    item_id: int
    count: int
    type1: int
    type2: int  # 0 weapon, 1 armor/shield, 2 jewelry, 3 quest, 4 adena, 5 other
    equipped: bool
    body_part: int
    enchant: int


# Inventory change (InventoryChanged.changes: [(change, ItemInfo)]).
ITEM_ADDED, ITEM_MODIFIED, ITEM_REMOVED = 1, 2, 3


@dataclass
class ShopItem:
    item_id: int
    price: int
    stock: int
    type2: int
    body_part: int


@dataclass
class PartyMember:
    object_id: int
    name: str
    hp: int
    max_hp: int
    mp: int
    max_mp: int
    level: int
    class_id: int
    cp: int = 0  # PartySmallWindow*: CP and max CP (read and discarded until 27.11)
    max_cp: int = 0


@dataclass
class ClanMemberInfo:
    name: str
    level: int
    class_id: int
    object_id: int  # 0 — offline
    pledge_type: int = 0

    @property
    def online(self) -> bool:
        return self.object_id != 0


@dataclass
class TradeItem:
    object_id: int
    item_id: int
    count: int
    type2: int
    enchant: int


@dataclass
class WhItem:
    object_id: int
    item_id: int
    count: int
    type2: int
    enchant: int


class ChatType:
    """Chat channels (Say2 / CreatureSay.chat_type)."""
    ALL = 0
    SHOUT = 1
    WHISPER = 2
    PARTY = 3
    CLAN = 4
    TRADE = 8
    ALLIANCE = 9
    HERO = 17


class Warehouse:
    """Warehouse kind (WareHouseDepositList / WareHouseWithdrawalList.kind)."""
    PRIVATE = 1
    CLAN = 2
    CASTLE = 3
    FREIGHT = 4


WAREHOUSE_FEE_PER_ITEM = 30  # SendWareHouseDepositList.feePerItem — per list entry, not per item
