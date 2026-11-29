"""Interlude packets -> SDK events (l2/events.py).

The only place where a parsed packet becomes an event. When moving to another protocol
an identical translator is written here, and the logic does not change.

Packets that the packet model does not parse yet (they arrive as Unknown) but that the logic
already needs are parsed here: MagicSkillLaunched 0x76, MagicSkillCanceled 0x49, SetupGauge 0x6D
(PartySpelled 0xEE since 27.11 — packet packets.PartySpelled; the Unknown branch for it is kept for old records) (formats — gameserver/network/serverpackets of the public Mobius CT_0_Interlude).
The remaining Unknown become RawPacket.
"""

from __future__ import annotations

import struct
from dataclasses import fields

from ... import events as E
from . import packets as p
from . import trade as T
from . import warehouse as W

OP_SKILL_LAUNCHED, OP_SKILL_CANCELED, OP_PARTY_SPELLED, OP_GAUGE = 0x76, 0x49, 0xEE, 0x6D

# Packet -> event with the same field names (all event fields are copied).
_SAME = {
    p.SystemMessage: E.SystemMsg,
    p.Die: E.Died,
    p.Revive: E.Revived,
    p.Attack: E.Attack,
    p.TeleportToLocation: E.Teleported,
    p.DeleteObject: E.ObjectGone,
    p.MagicSkillUse: E.SkillCast,
    p.GetItem: E.ItemPickedUp,
    p.SpawnItem: E.ItemSpawned,
    p.DropItem: E.ItemDropped,
    p.StatusUpdate: E.StatusChanged,
    p.ItemList: E.InventoryLoaded,
    p.InventoryUpdate: E.InventoryChanged,
    p.SkillList: E.SkillsLoaded,
    p.MyTargetSelected: E.TargetSet,
    p.TargetSelected: E.TargetChanged,
    p.TargetUnselected: E.TargetCleared,
    p.MoveToLocation: E.Moving,
    p.MoveToPawn: E.MovingToTarget,
    p.StopMove: E.Stopped,
    p.ValidateLocation: E.PositionSynced,
    p.AutoAttackStart: E.AutoAttackStarted,
    p.AutoAttackStop: E.AutoAttackStopped,
    p.ActionFailed: E.ActionFailed,
    p.CreatureSay: E.Chat,
    p.NpcHtmlMessage: E.NpcHtml,
    p.AcquireSkillList: E.SkillLearnList,
    p.AcquireSkillDone: E.SkillLearnDone,
    p.RecipeBookItemList: E.RecipeBook,
    p.RecipeItemMakeInfo: E.CraftResult,
    p.QuestList: E.QuestsLoaded,
    p.UserInfo: E.MeUpdated,
    p.BuyList: E.ShopOpened,
    p.SellList: E.SellListOpened,
    p.AskJoinParty: E.PartyInvite,
    p.PartySmallWindowAll: E.PartyLoaded,
    p.PartySmallWindowAdd: E.PartyMemberAdded,
    p.PartySmallWindowUpdate: E.PartyMemberUpdated,
    p.PartySmallWindowDelete: E.PartyMemberLeft,
    p.PartySmallWindowDeleteAll: E.PartyDisbanded,
    p.PartyMemberPosition: E.PartyPositions,
    p.AskJoinPledge: E.ClanInvite,
    p.JoinPledge: E.ClanJoined,
    p.PledgeShowMemberListAdd: E.ClanMemberAdded,
    p.PledgeShowMemberListUpdate: E.ClanMemberUpdated,
    p.PledgeShowInfoUpdate: E.ClanInfoUpdated,
    T.SendTradeRequest: E.TradeRequested,
    T.TradeStart: E.TradeStarted,
    T.TradeOwnAdd: E.TradeOwnItemAdded,
    T.TradeOtherAdd: E.TradePartnerItemAdded,
    T.TradeOtherDone: E.TradePartnerConfirmed,
    T.TradeDone: E.TradeFinished,
    W.WareHouseDepositList: E.WarehouseDepositList,
    W.WareHouseWithdrawalList: E.WarehouseWithdrawList,
}
_FIELDS = {pkt: (ev, tuple(f.name for f in fields(ev))) for pkt, ev in _SAME.items()}


def to_event(pkt) -> E.Event | None:
    """Event for the packet, or None when the packet is not needed by the logic (service, world-only)."""
    m = _FIELDS.get(type(pkt))
    if m is not None:
        ev, names = m
        return ev(*(getattr(pkt, n) for n in names))
    if isinstance(pkt, p.ChangeWaitType):
        return E.SitChanged(pkt.object_id, pkt.wait_type == 0)
    if isinstance(pkt, p.PartySpelled):
        return E.PartyBuffs(pkt.object_id, dict(pkt.effects))
    if isinstance(pkt, p.JoinParty):
        return E.PartyAnswer(pkt.response == 1)
    if isinstance(pkt, p.ConfirmDlg):
        return E.ConfirmDialog(pkt.msg_id, _dlg_name(pkt.body))
    if isinstance(pkt, p.Unknown):
        return _unknown(pkt)
    return None


def _dlg_name(b: bytes) -> str:
    """First parameter of ConfirmDlg when it is a text (0) or a player name (12): [count i32][type i32][utf-16 string]."""
    try:
        n, typ = struct.unpack_from("<ii", b, 0)
        if n < 1 or typ not in (0, 12):
            return ""
        raw = b[8:]
        end = next((i for i in range(0, len(raw) - 1, 2) if raw[i] == 0 and raw[i + 1] == 0), len(raw))
        return raw[:end].decode("utf-16-le", "ignore")
    except struct.error:
        return ""


def _unknown(pkt) -> E.Event:
    op, b = pkt.opcode, pkt.body
    try:
        if op == OP_SKILL_LAUNCHED and len(b) >= 16:
            caster, sid, lvl, n = struct.unpack_from("<iiii", b, 0)
            n = max(0, min(n, (len(b) - 16) // 4))
            return E.SkillLaunched(caster, sid, lvl, list(struct.unpack_from(f"<{n}i", b, 16)))
        if op == OP_SKILL_CANCELED and len(b) >= 4:
            return E.SkillCanceled(struct.unpack_from("<i", b, 0)[0])
        if op == OP_PARTY_SPELLED and len(b) >= 12:
            _typ, oid, n = struct.unpack_from("<iii", b, 0)
            buffs, off = {}, 12
            for _ in range(min(n, 40)):
                if off + 10 > len(b):
                    break
                sid, lvl, secs = struct.unpack_from("<ihi", b, off)
                off += 10
                buffs[sid] = (lvl, secs)
            return E.PartyBuffs(oid, buffs)
        if op == OP_GAUGE and len(b) >= 8:
            color, ms = struct.unpack_from("<ii", b, 0)
            ms2 = struct.unpack_from("<i", b, 8)[0] if len(b) >= 12 else ms
            return E.Gauge(color, ms, ms2)
    except struct.error:
        pass
    return E.RawPacket(op, b)
