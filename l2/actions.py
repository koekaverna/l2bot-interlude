"""Body commands by topic: body.chat, body.party, body.clan, body.trade, body.skills, body.warehouse, body.craft, body.raw.

Each command either only sends (and returns None) or waits for the server's answer and returns
a result: True/False, a refusal reason as a string, an event or None (no answer). No exceptions
arise from world behaviour. Answers are awaited through events (l2/events.py); the wait is set up BEFORE sending.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import events as E
from .model import ChatType
from .protocol.game import packets as p
from .protocol.game import trade as T
from .protocol.game import warehouse as W
from .sysmsg import (CRAFT_FAIL, CRYSTALLIZE_FAIL, RECIPE_FAIL, SM_ITEMS_EARNED, SM_NO_SPELLBOOK, SM_RECIPE_ADDED,
                     TRADE_FAIL, WAREHOUSE_FAIL)

if TYPE_CHECKING:
    from .body import Body


class _Part:
    def __init__(self, body: Body) -> None:
        self.b = body

    @property
    def _c(self):
        return self.b.c

    @property
    def _ev(self):
        return self.b.c.events


class ChatActions(_Part):
    async def say(self, text: str, chat_type: int = ChatType.ALL, to: str | None = None) -> None:
        """Say into the chat_type channel (l2.model.ChatType); to is for whispers."""
        await self._c.send(p.say(text, chat_type, to))

    async def whisper(self, to: str, text: str) -> None:
        await self._c.send(p.say(text, ChatType.WHISPER, to))

    async def emote(self, action_id: int) -> None:
        """Social action (RequestSocialAction): 2 greeting, 3 victory, 6 yes, 5 no, 7 bow ..."""
        await self._c.send(p.social_action(action_id))


class PartyActions(_Part):
    async def invite(self, name: str, distribution: int = 0) -> None:
        """Invite to a party. The answer is the PartyAnswer event (or a SystemMsg with a refusal)."""
        await self._c.send(p.request_join_party(name, distribution))

    async def answer(self, accept: bool) -> None:
        """Answer a PartyInvite."""
        await self._c.send(p.answer_join_party(accept))

    async def leave(self) -> None:
        await self._c.send(p.leave_party())

    async def kick(self, name: str) -> None:
        await self._c.send(p.oust_party_member(name))

    async def change_leader(self, name: str) -> None:
        """Hand over party leadership (leader only; the new one is a party member). The result is PartySmallWindowAll with the new leader_id."""
        await self._c.send(p.change_party_leader(name))


class ClanActions(_Part):
    async def invite(self, object_id: int, pledge_type: int = 0) -> None:
        """Invite the character with object_id into the clan. The answer is a SystemMsg (sysmsg.SM_CLAN_*)."""
        await self._c.send(p.request_join_pledge(object_id, pledge_type))

    async def answer(self, accept: bool) -> None:
        """Answer a ClanInvite."""
        await self._c.send(p.answer_join_pledge(accept))

    async def leave(self) -> None:
        await self._c.send(p.withdraw_pledge())

    async def request_members(self) -> None:
        await self._c.send(p.request_pledge_member_list())

    async def request_info(self, clan_id: int) -> None:
        await self._c.send(p.request_pledge_info(clan_id))


class TradeActions(_Part):
    """Player-to-player trade. Steps where something went wrong cancel the trade themselves
    (a stuck trade blocks UseItem and pickup)."""

    async def request(self, object_id: int, timeout: float = 20) -> str:
        """Offer a trade. "ok" — the window is open; otherwise the reason (sysmsg.TRADE_FAIL or "no_answer")."""
        start = self._ev.wait((E.TradeStarted, E.SystemMsg),
                              lambda e: isinstance(e, E.TradeStarted) or e.msg_id in TRADE_FAIL, timeout)
        await self._c.send(T.trade_request(object_id))
        res = await start
        if isinstance(res, E.TradeStarted):
            return "ok"
        await self.cancel()  # TradeStart may arrive later than the window
        return TRADE_FAIL.get(res.msg_id, "fail") if isinstance(res, E.SystemMsg) else "no_answer"

    async def accept(self, timeout: float = 8) -> bool:
        """Accept an incoming TradeRequested. True — the window is open."""
        start = self._ev.wait((E.TradeStarted, E.TradeFinished), timeout=timeout)
        await self._c.send(T.answer_trade_request(True))
        if isinstance(await start, E.TradeStarted):
            return True
        await self.cancel()
        return False

    async def decline(self) -> None:
        await self._c.send(T.answer_trade_request(False))

    async def add(self, object_id: int, count: int, timeout: float = 8) -> bool:
        """Put in one of my items. True — the server confirmed (TradeOwnItemAdded)."""
        added = self._ev.wait((E.TradeOwnItemAdded, E.TradeFinished),
                              lambda e: isinstance(e, E.TradeOwnItemAdded) or e.result == 0, timeout)
        await self._c.send(T.add_trade_item(object_id, count))
        if isinstance(await added, E.TradeOwnItemAdded):
            return True
        await self.cancel()
        return False

    async def partner_item(self, timeout: float = 25):
        """Wait until the partner puts in an item: TradeItem or None (trade cancelled)."""
        res = await self._ev.wait((E.TradePartnerItemAdded, E.TradeFinished),
                                  lambda e: isinstance(e, E.TradePartnerItemAdded) or e.result == 0, timeout)
        if isinstance(res, E.TradePartnerItemAdded):
            return res.item
        await self.cancel()
        return None

    async def confirm(self, timeout: float = 40) -> bool:
        """Confirm. True — the server reported that the trade happened (TradeFinished.result == 1).
        The outcome is worth checking against the inventory; in case of doubt — cancel()."""
        done = self._ev.wait(E.TradeFinished, timeout=timeout)
        await self.b._throttle_transaction()
        await self._c.send(T.trade_done(True))
        res = await done
        return res is not None and res.result == 1

    async def cancel(self) -> None:
        await self._c.send(T.trade_done(False))


class SkillActions(_Part):
    async def refresh(self) -> None:
        """Request my skill list (SkillsLoaded will come)."""
        await self._c.send(p.request_skill_list())

    async def open_learn_list(self, trainer_oid: int, timeout: float = 5):
        """Open the learn list at the trainer (the trainer's window is already open from the talk).
        SkillLearnList, SkillLearnDone, SystemMsg (refusal) or None."""
        await self.b._throttle_bypass()
        res = self._ev.wait((E.SkillLearnList, E.SkillLearnDone, E.SystemMsg), timeout=timeout)
        await self._c.send(p.bypass(f"npc_{trainer_oid}_SkillList"))
        return await res

    async def learn(self, skill_id: int, level: int, timeout: float = 5, stop_on_no_book: bool = False):
        """Learn a skill from the open list. The next SkillLearnList, SkillLearnDone,
        SystemMsg(SM_NO_SPELLBOOK) when stop_on_no_book, or None."""
        res = self._ev.wait((E.SkillLearnList, E.SkillLearnDone, E.SystemMsg),
                            lambda e: not isinstance(e, E.SystemMsg) or (stop_on_no_book and e.msg_id == SM_NO_SPELLBOOK),
                            timeout)
        await self._c.send(p.acquire_skill(skill_id, level))
        return await res


class WarehouseActions(_Part):
    """Warehouse. Refusal answers are SystemMsg with a code from sysmsg.WAREHOUSE_FAIL."""

    async def open(self, command: str, deposit: bool, timeout: float = 8):
        """Press a warehouse link (DepositC/P or WithdrawC/P): the warehouse list, a SystemMsg refusal or None."""
        kind = E.WarehouseDepositList if deposit else E.WarehouseWithdrawList
        await self.b._throttle_bypass()
        res = self._ev.wait((kind, E.SystemMsg),
                            lambda e: not isinstance(e, E.SystemMsg) or e.msg_id in WAREHOUSE_FAIL, timeout)
        await self._c.send(p.bypass(command))
        return await res

    async def deposit(self, items: list[tuple[int, int]], timeout: float = 6):
        """Deposit [(object_id, count)]. InventoryChanged/InventoryLoaded — accepted, SystemMsg — refusal, None — silence."""
        await self.b._throttle_transaction()
        res = self._ev.wait((E.InventoryChanged, E.InventoryLoaded, E.SystemMsg),
                            lambda e: not isinstance(e, E.SystemMsg) or e.msg_id in WAREHOUSE_FAIL, timeout)
        await self._c.send(W.deposit_items(items))
        return await res

    async def withdraw(self, items: list[tuple[int, int]], timeout: float = 6):
        await self.b._throttle_transaction()
        res = self._ev.wait((E.InventoryChanged, E.InventoryLoaded, E.SystemMsg),
                            lambda e: not isinstance(e, E.SystemMsg) or e.msg_id in WAREHOUSE_FAIL, timeout)
        await self._c.send(W.withdraw_items(items))
        return await res


class CraftActions(_Part):
    """Dwarven craft and crystallization (RecipeManager, Recipes.java, RequestCrystallizeItem of public Mobius)."""

    async def book(self, dwarven: bool = True, timeout: float = 5):
        """Open the recipe book: RecipeBook (recipes — recipe list ids) or None."""
        res = self._ev.wait(E.RecipeBook, lambda e: e.dwarven == dwarven, timeout)
        await self._c.send(p.recipe_book_open(dwarven))
        return await res

    async def register(self, item, timeout: float = 5):
        """Register a recipe from the bag (use the item): True — in the book, a string — refusal (sysmsg.RECIPE_FAIL), None — silence."""
        res = self._ev.wait(E.SystemMsg, lambda e: e.msg_id == SM_RECIPE_ADDED or e.msg_id in RECIPE_FAIL, timeout)
        await self._c.send(p.use_item(item if isinstance(item, int) else item.object_id))
        ev = await res
        return None if ev is None else (True if ev.msg_id == SM_RECIPE_ADDED else RECIPE_FAIL[ev.msg_id])

    async def make(self, recipe_id: int, timeout: float = 5):
        """Craft by a recipe from the book (a list id, someone else's — kick): True — made, False — unlucky roll,
        a string — refusal (sysmsg.CRAFT_FAIL: no_mp, no_materials, in_combat), None — silence."""
        await self.b._throttle_transaction()
        res = self._ev.wait((E.CraftResult, E.SystemMsg),
                            lambda e: not isinstance(e, E.SystemMsg) or e.msg_id in CRAFT_FAIL, timeout)
        await self._c.send(p.recipe_make_self(recipe_id))
        ev = await res
        if ev is None:
            return None
        return CRAFT_FAIL[ev.msg_id] if isinstance(ev, E.SystemMsg) else bool(ev.success)

    async def crystallize(self, item, count: int = 1, timeout: float = 5):
        """Break an item into crystals: the number of crystals (from "You have earned $s2 $s1" right after "crystallized"),
        a string — refusal (sysmsg.CRYSTALLIZE_FAIL), None — silence (shadow, temporary, no crystals — the server says nothing).
        The server unequips worn items itself — do not send equipped ones. The crystals themselves arrive in the inventory via InventoryUpdate in ~100 ms."""
        await self.b._throttle_transaction()
        res = self._ev.wait(E.SystemMsg, lambda e: e.msg_id == SM_ITEMS_EARNED or e.msg_id in CRYSTALLIZE_FAIL, timeout)
        await self._c.send(p.crystallize_item(item if isinstance(item, int) else item.object_id, count))
        ev = await res
        if ev is None:
            return None
        if ev.msg_id in CRYSTALLIZE_FAIL:
            return CRYSTALLIZE_FAIL[ev.msg_id]
        return int(ev.params[1]) if len(ev.params) > 1 and isinstance(ev.params[1], int) else 0


class RawActions(_Part):
    """Escape hatch: send ready bytes. Use only where the SDK has no command yet;
    a file with such a call is listed in the layer test's exclusion list."""

    async def send(self, data: bytes) -> None:
        await self._c.send(data)

    async def send_action(self, data: bytes) -> None:
        await self._c.send_action(data)
