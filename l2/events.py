"""World events and the bot's event bus.

The protocol layer parses a packet, the world applies it to its state, and then the bus broadcasts
a neutral event. Bot logic subscribes to events and waits on them; it never sees packets.

    ev = ctx.events
    ev.on(Died, on_died, key="combat")            # the same key on a hot reload replaces the old handler
    ev.on((Attack, SkillCast), on_hit, key="bus")
    fut = ev.wait(TradeRequested, lambda e: e.sender_id == oid, timeout=180)   # listening already now
    await chat.whisper(...)                        # the action whose answer will come
    req = await fut                                # the event or None (timeout, connection dropped)

Handlers are synchronous and run right after the world has applied the packet: by that moment
ctx.world is already updated. An exception in a handler is logged (listener_error) and does not
disturb the others. Call order is subscription order.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .model import ClanMemberInfo, Hit, ItemInfo, PartyMember, ShopItem, TradeItem, WhItem


class Event:
    """Base class of events. Subscribing to Event catches every event."""


# --- objects and movement --------------------------------------------------------------------------


@dataclass
class ObjectGone(Event):
    """An object left visibility (walked away, corpse despawned, item picked up by someone)."""
    object_id: int


@dataclass
class Moving(Event):
    object_id: int
    dst: tuple[int, int, int]
    src: tuple[int, int, int]


@dataclass
class MovingToTarget(Event):
    """The object is running to a target (attack, pickup, talk)."""
    object_id: int
    target_id: int
    distance: int
    pos: tuple[int, int, int]
    target_pos: tuple[int, int, int]


@dataclass
class Stopped(Event):
    object_id: int
    x: int
    y: int
    z: int
    heading: int


@dataclass
class PositionSynced(Event):
    """The server corrected the object's position (ValidateLocation)."""
    object_id: int
    x: int
    y: int
    z: int
    heading: int


@dataclass
class Teleported(Event):
    object_id: int
    x: int
    y: int
    z: int


@dataclass
class SitChanged(Event):
    object_id: int
    sitting: bool


# --- combat and state ------------------------------------------------------------------------------


@dataclass
class Attack(Event):
    """A hit (or a series of hits) by attacker_id on targets hits[*].target_id."""
    attacker_id: int
    hits: list[Hit]


@dataclass
class AutoAttackStarted(Event):
    object_id: int


@dataclass
class AutoAttackStopped(Event):
    object_id: int


@dataclass
class Died(Event):
    object_id: int
    can_teleport: bool
    sweepable: bool


@dataclass
class Revived(Event):
    object_id: int


@dataclass
class StatusChanged(Event):
    """Some of the object's stats: attrs — {"hp": .., "max_hp": .., "mp": .., "level": .., ...}."""
    object_id: int
    attrs: dict


@dataclass
class MeUpdated(Event):
    """A full update of my own character (UserInfo). The values are already in world.me."""
    object_id: int
    name: str
    level: int
    exp: int
    sp: int
    hp: int
    max_hp: int
    mp: int
    max_mp: int
    class_id: int


@dataclass
class TargetSet(Event):
    """The server confirmed MY target."""
    object_id: int


@dataclass
class TargetChanged(Event):
    """Someone (object_id) took target_id as target."""
    object_id: int
    target_id: int


@dataclass
class TargetCleared(Event):
    """object_id dropped its target."""
    object_id: int


@dataclass
class ActionFailed(Event):
    """The server rejected the last action (click, attack, cast) with no explanation."""


# --- skills -----------------------------------------------------------------------------------------


@dataclass
class SkillCast(Event):
    """Cast start (MagicSkillUse)."""
    caster_id: int
    target_id: int
    skill_id: int
    level: int
    hit_time: int
    reuse: int


@dataclass
class SkillLaunched(Event):
    """The cast landed (MagicSkillLaunched)."""
    caster_id: int
    skill_id: int
    level: int
    targets: list[int]


@dataclass
class SkillCanceled(Event):
    """The cast was interrupted (MagicSkillCanceled)."""
    caster_id: int


@dataclass
class PartyBuffs(Event):
    """Buffs of a party member (PartySpelled): skill_id -> (level, seconds left)."""
    object_id: int
    buffs: dict[int, tuple[int, int]]


@dataclass
class SkillsLoaded(Event):
    """My own skill list: {skill_id: (level, passive)}. Already in world.skills."""
    skills: dict


@dataclass
class SkillLearnList(Event):
    """Trainer window: skills — [(skill_id, level, sp_cost, ...)]."""
    skill_type: int
    skills: list


@dataclass
class SkillLearnDone(Event):
    """Nothing left for the trainer to teach."""


@dataclass
class RecipeBook(Event):
    """Recipe book: recipes — recipe list ids (Recipes.xml item id), not recipe item ids."""
    dwarven: bool
    max_mp: int
    recipes: list[int]


@dataclass
class CraftResult(Event):
    """The outcome of crafting recipe recipe_id (a list id): success — the luck roll; mp — MP after the craft."""
    recipe_id: int
    mp: int
    max_mp: int
    success: bool


# --- items -----------------------------------------------------------------------------------------


@dataclass
class ItemSpawned(Event):
    object_id: int
    item_id: int
    x: int
    y: int
    z: int
    count: int


@dataclass
class ItemDropped(Event):
    dropper_id: int
    object_id: int
    item_id: int
    x: int
    y: int
    z: int
    count: int


@dataclass
class ItemPickedUp(Event):
    player_id: int
    object_id: int


@dataclass
class InventoryLoaded(Event):
    """Full inventory (already in world.inventory)."""
    show_window: bool
    items: list[ItemInfo]


@dataclass
class InventoryChanged(Event):
    """Inventory changes: [(ITEM_ADDED|ITEM_MODIFIED|ITEM_REMOVED, ItemInfo)]."""
    changes: list[tuple[int, ItemInfo]]


@dataclass
class ShopOpened(Event):
    """An NPC buy list."""
    adena: int
    list_id: int
    items: list[ShopItem]


@dataclass
class SellListOpened(Event):
    adena: int
    list_id: int
    items: list


# --- NPCs, quests, messages ------------------------------------------------------------------------


@dataclass
class NpcHtml(Event):
    npc_oid: int
    html: str
    item_id: int


@dataclass
class QuestsLoaded(Event):
    """{quest_id: cond} — already in world.quests."""
    quests: dict


@dataclass
class SystemMsg(Event):
    """System message: msg_id — a code from l2/sysmsg.py, params — substitutions."""
    msg_id: int
    params: list


@dataclass
class Chat(Event):
    """A chat message: chat_type — l2.model.ChatType."""
    object_id: int
    chat_type: int
    sender: str
    text: str


@dataclass
class Gauge(Event):
    """The bar above a character (SetupGauge): color 2 — air underwater; ms — duration."""
    color: int
    ms: int
    ms2: int


# --- party --------------------------------------------------------------------------------------------


@dataclass
class ConfirmDialog(Event):
    """The server asks a yes/no question (ConfirmDlg): msg_id — a system message id (1510 — resurrection), name — the first
    name/text parameter ('' — none)."""
    msg_id: int
    name: str


@dataclass
class PartyInvite(Event):
    """I am invited to a party."""
    requestor: str
    distribution: int


@dataclass
class PartyAnswer(Event):
    """The answer to my invitation: accepted."""
    accepted: bool


@dataclass
class PartyLoaded(Event):
    leader_id: int
    distribution: int
    members: list[PartyMember]


@dataclass
class PartyMemberAdded(Event):
    leader_id: int
    distribution: int
    member: PartyMember


@dataclass
class PartyMemberUpdated(Event):
    member: PartyMember


@dataclass
class PartyMemberLeft(Event):
    object_id: int
    name: str


@dataclass
class PartyDisbanded(Event):
    pass


@dataclass
class PartyPositions(Event):
    positions: dict


# --- clan ---------------------------------------------------------------------------------------------


@dataclass
class ClanInvite(Event):
    """I am invited to a clan."""
    requestor_id: int
    pledge_name: str
    pledge_type: int
    sub_pledge_name: str


@dataclass
class ClanJoined(Event):
    clan_id: int


@dataclass
class ClanMemberAdded(Event):
    member: ClanMemberInfo


@dataclass
class ClanMemberUpdated(Event):
    member: ClanMemberInfo


@dataclass
class ClanInfoUpdated(Event):
    clan_id: int
    level: int
    reputation: int
    ally_id: int
    ally_name: str


# --- trade ---------------------------------------------------------------------------------------------


@dataclass
class TradeRequested(Event):
    """Someone offers me a trade."""
    sender_id: int


@dataclass
class TradeStarted(Event):
    partner_id: int
    items: list


@dataclass
class TradeOwnItemAdded(Event):
    item: TradeItem


@dataclass
class TradePartnerItemAdded(Event):
    item: TradeItem


@dataclass
class TradePartnerConfirmed(Event):
    pass


@dataclass
class TradeFinished(Event):
    """result 1 — the trade happened (or was closed), 0 — cancelled."""
    result: int


# --- warehouse -----------------------------------------------------------------------------------------


@dataclass
class WarehouseDepositList(Event):
    """What can be deposited: kind — l2.model.Warehouse."""
    kind: int
    adena: int
    items: list[WhItem]


@dataclass
class WarehouseWithdrawList(Event):
    """The contents of the warehouse."""
    kind: int
    adena: int
    items: list[WhItem]


# --- service -------------------------------------------------------------------------------------------


@dataclass
class RawPacket(Event):
    """A packet the SDK does not parse yet. Escape hatch: bot logic that subscribes to it
    is listed in the layer test's exclusion list."""
    opcode: int
    body: bytes


@dataclass
class Disconnected(Event):
    reason: str = ""


# =====================================================================================================
# Bus
# =====================================================================================================


Types = type | tuple[type, ...]


@dataclass(eq=False)
class Subscription:
    types: tuple[type, ...]
    fn: Callable[[Any], None]
    key: str | None = None
    active: bool = field(default=True)
    _bus: Events | None = field(default=None, repr=False)

    def off(self) -> None:
        if self._bus is not None:
            self._bus._remove(self)


class Events:
    """The event bus of one bot (one connection)."""

    def __init__(self, log=None) -> None:
        self.log = log
        self._subs: list[Subscription] = []
        self._by_key: dict[str, Subscription] = {}
        self._waiters: list[tuple[tuple[type, ...], Callable[[Any], bool] | None, asyncio.Future]] = []
        self.closed = False

    # --- subscription -----------------------------------------------------------------------------

    def on(self, types: Types, fn: Callable[[Any], None], *, key: str | None = None) -> Subscription:
        """Call fn(event) for every event of the given types (or their subclasses).

        key — the subscription name: a new subscription with the same key removes the previous one.
        This is how a logic module re-installs its handler after a hot reload without keeping
        the old one in ctx.extra."""
        tt = types if isinstance(types, tuple) else (types,)
        if key is not None:
            old = self._by_key.pop(key, None)
            if old is not None:
                self._remove(old)
        sub = Subscription(tt, fn, key, True, self)
        self._subs.append(sub)
        if key is not None:
            self._by_key[key] = sub
        return sub

    def off(self, sub: Subscription | str) -> None:
        """Remove a subscription (object or key). An unknown one is silently ignored."""
        if isinstance(sub, str):
            sub = self._by_key.get(sub)
            if sub is None:
                return
        self._remove(sub)

    def _remove(self, sub: Subscription) -> None:
        sub.active = False
        if sub in self._subs:
            self._subs.remove(sub)
        if sub.key is not None and self._by_key.get(sub.key) is sub:
            del self._by_key[sub.key]

    def subscribed(self, key: str) -> bool:
        return key in self._by_key

    # --- waiting -------------------------------------------------------------------------------------

    def wait(self, types: Types, pred: Callable[[Any], bool] | None = None,
             timeout: float | None = None) -> asyncio.Future:
        """A future that receives the first matching event, or None — on timeout or when the connection drops.

        It listens from the moment of the call, not from the await: create the wait BEFORE the action
        whose answer you expect. Cancelling the future removes the wait."""
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        if self.closed:
            fut.set_result(None)
            return fut
        tt = types if isinstance(types, tuple) else (types,)
        item = (tt, pred, fut)
        self._waiters.append(item)
        handle = loop.call_later(timeout, _resolve, fut, None) if timeout is not None else None

        def cleanup(_f) -> None:
            if handle is not None:
                handle.cancel()
            try:
                self._waiters.remove(item)
            except ValueError:
                pass

        fut.add_done_callback(cleanup)
        return fut

    # --- broadcast -------------------------------------------------------------------------------------

    def emit(self, ev: Event) -> None:
        for sub in list(self._subs):
            if sub.active and isinstance(ev, sub.types):
                try:
                    sub.fn(ev)
                except Exception as e:  # noqa: BLE001 — a handler must not bring the connection down
                    if self.log is not None:
                        self.log.event("listener_error", error=repr(e), key=sub.key, ev=type(ev).__name__)
        for tt, pred, fut in list(self._waiters):
            if fut.done() or not isinstance(ev, tt):
                continue
            try:
                ok = pred is None or pred(ev)
            except Exception as e:  # noqa: BLE001
                if self.log is not None:
                    self.log.event("listener_error", error=repr(e), where="wait", ev=type(ev).__name__)
                ok = False
            if ok:
                fut.set_result(ev)

    def close(self, reason: str = "") -> None:
        """The connection is closed: a Disconnected event and None to everyone waiting."""
        if self.closed:
            return
        self.emit(Disconnected(reason))
        self.closed = True
        for _, _, fut in list(self._waiters):
            _resolve(fut, None)


def _resolve(fut: asyncio.Future, value) -> None:
    if not fut.done():
        fut.set_result(value)
