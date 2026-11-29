"""Bot body: async primitives over the protocol and the world model.

Bot logic says "go there", "hit this", "talk to that" and never touches packets.
Every primitive returns a result and writes an event to the log; world failures
(did not arrive, target gone) are a result, not an exception.

Commands by topic live in body parts (l2/actions.py): body.chat, body.party, body.clan, body.trade, body.craft,
body.skills, body.warehouse; the escape hatch to raw bytes is body.raw. World events are body.events.

Send without waiting (for reflexes and the combat core that keeps its own pace):
  wait=False      — send and do not wait for server confirmation;
  throttle=False  — do not wait for the flood-protector gap (ACTION_INTERVAL), but record the action time
                    so neighbouring code with throttle=True keeps its gap away from it.
"""

from __future__ import annotations

import asyncio
import math
import random
import time
from dataclasses import dataclass

from . import actions as A
from . import events as E
from .protocol.game import packets as p
from .protocol.game.client import GameClient
from .sysmsg import SM_CAST_FAIL, SM_NO_SPELLBOOK, SM_PICKUP_FAIL
from .world import WorldObject


def _oid(target) -> int:
    return target if isinstance(target, int) else target.object_id


def dist2d(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


@dataclass
class MoveResult:
    ok: bool
    pos: tuple[int, int, int]
    left: float
    reason: str = ""


class Body:
    def __init__(self, client: GameClient) -> None:
        self.c = client
        self.log = client.log
        self.chat = A.ChatActions(self)
        self.party = A.PartyActions(self)
        self.clan = A.ClanActions(self)
        self.trade = A.TradeActions(self)
        self.skills = A.SkillActions(self)
        self.warehouse = A.WarehouseActions(self)
        self.craft = A.CraftActions(self)
        self.raw = A.RawActions(self)

    @property
    def events(self):
        return self.c.events

    # --- sending actions --------------------------------------------------------

    async def _act(self, packet: bytes, throttle: bool) -> None:
        """Player action: with the flood-protector gap, or at once (but with the time recorded)."""
        if throttle:
            await self.c.send_action(packet)
            return
        await self.c.send(packet)
        try:
            self.c._last_action = asyncio.get_running_loop().time()
        except AttributeError:
            pass

    async def move(self, x: int, y: int, z: int, *, src=None, throttle: bool = True) -> None:
        """Click at a point without waiting for arrival (see move_to)."""
        dst = (int(x), int(y), int(z))
        await self._act(p.move_to_location(dst, src if src is not None else self.me.pos()), throttle)

    async def click(self, target, *, throttle: bool = True) -> None:
        """Click on an object (WorldObject or object_id): target selection, talk, pickup — without waiting."""
        await self._act(p.action(_oid(target), self.me.pos()), throttle)

    async def attack(self, target, *, throttle: bool = True) -> None:
        """Attack an object without waiting (see start_attack)."""
        await self._act(p.attack_request(_oid(target), self.me.pos()), throttle)

    async def respawn(self, point: int = 0) -> None:
        """Revive after death: 0 — town, 1 — clan hall, 2 — castle, 3 — flag, 4 — in place (festival)."""
        await self.c.send(p.request_restart_point(point))

    async def dlg_answer(self, msg_id: int, answer: bool = True, requester_id: int = 0) -> None:
        """Answer the server's yes/no dialog (ConfirmDlg): 1510 — accept resurrection."""
        await self.c.send(p.dlg_answer(msg_id, int(bool(answer)), requester_id))

    async def user_command(self, command_id: int) -> None:
        """User command (BypassUserCmd): 52 — /unstuck, 0 — /loc."""
        await self.c.send(p.user_command(command_id))

    async def refresh_quests(self, wait: bool = True, timeout: float = 3) -> dict | None:
        """Request the quest list. wait — wait for it and return {quest_id: cond} (None — no answer)."""
        if not wait:
            await self.c.send(p.request_quest_list())
            return None
        res = self.events.wait(E.QuestsLoaded, timeout=timeout)
        await self.c.send(p.request_quest_list())
        got = await res
        return None if got is None else dict(got.quests)

    @property
    def me(self):
        return self.c.world.me

    @property
    def world(self):
        return self.c.world

    # --- movement ------------------------------------------------------------

    async def move_to(self, x: int, y: int, z: int, *, tolerance: float = 80, timeout: float | None = None,
                      retries: int = 3) -> MoveResult:
        """Walk to a point. The server does the pathfinding itself (PathFinding=2 by default in Mobius),
        sending MoveToLocation segment by segment. A stall is no movement for longer than the stall interval."""
        dst = (int(x), int(y), int(z))
        for attempt in range(retries + 1):
            start = self.me.pos()
            await self.c.send_action(p.move_to_location(dst, start))
            res = await self._follow(dst, tolerance, timeout)
            if res.ok:
                return res
            self.log.event("move_stuck", dst=list(dst), pos=list(res.pos), left=round(res.left),
                           attempt=attempt, reason=res.reason)
            if self.me.dead:
                return res
            if attempt < retries:
                # Sidestep: often pulls out of a geodata corner.
                ang = random.uniform(0, 2 * math.pi)
                px, py, pz = self.me.pos()
                side = (int(px + 250 * math.cos(ang)), int(py + 250 * math.sin(ang)), pz)
                await self.c.send_action(p.move_to_location(side, (px, py, pz)))
                await self._follow(side, 60, 4)
        return res

    async def _follow(self, dst, tolerance, timeout) -> MoveResult:
        me = self.me
        speed = max(me.speed, 50.0)
        budget = timeout if timeout is not None else dist2d(me.pos(), dst) / speed * 1.8 + 6
        t_end = time.monotonic() + budget
        last_pos, last_change = me.pos(), time.monotonic()
        while True:
            await asyncio.sleep(0.25)
            if me.dead:
                return MoveResult(False, me.pos(), dist2d(me.pos(), dst), "dead")
            pos = me.pos()
            left = dist2d(pos, dst)
            if left <= tolerance:
                return MoveResult(True, pos, left)
            now = time.monotonic()
            if dist2d(pos, last_pos) > 5:
                last_pos, last_change = pos, now
            moving = me.move is not None and not me.move.done(now)
            if not moving and now - last_change > 1.5:
                return MoveResult(False, pos, left, "stopped")
            if now > t_end:
                return MoveResult(False, pos, left, "timeout")

    async def walk_path(self, points: list[tuple[int, int, int]], tolerance: float = 120) -> MoveResult:
        res = MoveResult(True, self.me.pos(), 0)
        for pt in points:
            res = await self.move_to(*pt, tolerance=tolerance)
            if not res.ok:
                return res
        return res

    # --- combat -------------------------------------------------------------

    async def select(self, obj: WorldObject, timeout: float = 4) -> bool:
        oid = obj.object_id
        if self.me.target_id == oid:
            return True
        await self.c.send_action(p.action(oid, self.me.pos()))
        try:
            await self.c.wait_for(lambda x: isinstance(x, p.MyTargetSelected) and x.object_id == oid, timeout)
            return True
        except asyncio.TimeoutError:
            return False

    async def start_attack(self, obj: WorldObject, retries: int = 3) -> bool:
        """Select the target and start auto-attack; True once the server took it (run to target, hit, combat)."""
        me, oid = self.me, obj.object_id
        if not await self.select(obj):
            return False

        def started(x):
            return ((isinstance(x, (p.MoveToPawn, p.AutoAttackStart)) and x.object_id == me.object_id)
                    or (isinstance(x, p.Attack) and x.attacker_id == me.object_id)
                    or (isinstance(x, (p.Die, p.DeleteObject)) and x.object_id == oid))

        for attempt in range(retries):
            waiter = asyncio.ensure_future(self.c.wait_for(started, timeout=2))
            await self.c.send_action(p.attack_request(oid, me.pos()))
            try:
                await waiter
                return True
            except asyncio.TimeoutError:
                self.log.event("attack_retry", target=oid, attempt=attempt + 1)
        return False

    async def cancel_target(self) -> None:
        await self.c.send(p.request_target_cancel())

    # --- rest ------------------------------------------------------------

    async def sit(self, wait: bool = True) -> None:
        """Sit. wait=False — send at once, without checking the state and without waiting for the animation."""
        if not wait:
            await self.c.send(p.sit_stand(False))
            return
        if not self.me.sitting:
            await self.c.send(p.sit_stand(False))
            await self._wait_sitting(True)

    async def stand(self, wait: bool = True) -> None:
        """Stand. wait=False — send at once, without checking the state and without waiting for the animation."""
        if not wait:
            await self.c.send(p.sit_stand(True))
            return
        if self.me.sitting:
            await self.c.send(p.sit_stand(True))
            await self._wait_sitting(False)

    async def _wait_sitting(self, want: bool) -> None:
        try:
            await self.c.wait_for(lambda x: isinstance(x, p.ChangeWaitType) and x.object_id == self.me.object_id
                                  and (x.wait_type == 0) == want, timeout=4)
        except asyncio.TimeoutError:
            pass
        await asyncio.sleep(2.6)  # animation: the server ignores another sit/stand within these 2.5 s

    # --- NPCs and dialogs ------------------------------------------------------------

    async def talk(self, npc: WorldObject, timeout: float = 24, attempts: int = 3) -> str | None:
        """Open the NPC window; return the HTML (the server has already substituted %objectId%).

        For one click the server may send several windows in a row (the usual one plus a scripted
        one, e.g. the tutorial) — we wait out a short pause and return the last."""
        await self.stand()
        oid = npc.object_id
        if not await self.select(npc, timeout=8):  # with loop lag 4 s is not enough: the target packet is already queued
            self.log.event("talk_select_fail", npc=oid, npc_id=npc.npc_id, dist=round(self.world.distance(npc)))
            return None
        for attempt in range(attempts):
            waiter = asyncio.ensure_future(self.c.wait_for(
                lambda x: isinstance(x, p.NpcHtmlMessage) and x.npc_oid == oid, timeout=timeout / attempts))
            await self.c.send_action(p.action(oid, self.me.pos()))
            try:
                first = await waiter
            except asyncio.TimeoutError:
                self.log.event("talk_retry", npc=oid, npc_id=npc.npc_id, attempt=attempt + 1,
                               dist=round(self.world.distance(npc)))
                continue
            await asyncio.sleep(0.5)
            h = self.world.html
            return h.text if h is not None and h.npc_oid == oid else first.html
        self.log.event("talk_fail", npc=oid, npc_id=npc.npc_id, dist=round(self.world.distance(npc)))
        return None

    async def bypass(self, command: str, *, expect_html: bool = True, timeout: float = 8) -> str | None:
        """Press a link from the last window. The command is exactly the text after 'bypass '/'bypass -h '."""
        await self._throttle_bypass()
        if not expect_html:
            await self.c.send(p.bypass(command))
            return None
        waiter = asyncio.ensure_future(self.c.wait_for(
            lambda x: isinstance(x, (p.NpcHtmlMessage, p.BuyList, p.SellList, p.AcquireSkillList)), timeout))
        await self.c.send(p.bypass(command))
        try:
            res = await waiter
        except asyncio.TimeoutError:
            self.log.event("bypass_no_reply", cmd=command)
            return None
        return res.html if isinstance(res, p.NpcHtmlMessage) else ""

    async def _throttle_bypass(self) -> None:
        loop = asyncio.get_running_loop()
        last = getattr(self.c, "_last_bypass", 0.0)
        wait = last + 0.35 - loop.time()
        if wait > 0:
            await asyncio.sleep(wait)
        self.c._last_bypass = loop.time()

    # --- items ---------------------------------------------------------------

    async def pickup(self, item: WorldObject, timeout: float = 10) -> bool:
        await self.stand()
        oid = item.object_id
        # A server refusal (someone else's loot, full inventory) is False at once, not a timeout wait.
        waiter = asyncio.ensure_future(self.c.wait_for(
            lambda x: (isinstance(x, p.GetItem) and x.object_id == oid)
            or (isinstance(x, p.DeleteObject) and x.object_id == oid)
            or (isinstance(x, p.SystemMessage) and x.msg_id in SM_PICKUP_FAIL), timeout))
        await self.c.send_action(p.action(oid, self.me.pos()))
        try:
            res = await waiter
            return isinstance(res, p.GetItem) and res.player_id == self.me.object_id
        except asyncio.TimeoutError:
            return False

    async def use_item(self, item) -> None:
        """Use an item (ItemInfo or object_id)."""
        await self.c.send(p.use_item(_oid(item)))

    async def auto_shots(self, item_id: int, enable: bool = True) -> None:
        await self.c.send(p.auto_soulshot(item_id, enable))

    async def open_shop(self, command: str, timeout: float = 8) -> E.ShopOpened | None:
        """Open a buy list (link from the NPC window): ShopOpened (list_id, items) or None."""
        await self._throttle_bypass()
        waiter = self.events.wait(E.ShopOpened, timeout=timeout)
        await self.c.send(p.bypass(command))
        return await waiter

    async def buy(self, list_id: int, items: list[tuple[int, int]]) -> bool:
        """Buy from the NPC currently targeted (≤250). A successful reply is a full ItemList."""
        await self._throttle_transaction()
        waiter = asyncio.ensure_future(self.c.wait_for(lambda x: isinstance(x, p.ItemList), 5))
        await self.c.send(p.buy_items(list_id, items))
        try:
            await waiter
            return True
        except asyncio.TimeoutError:
            return False

    async def sell(self, items: list[tuple[int, int, int]]) -> bool:
        """Sell (listId 0) — Mobius does not check the merchant or the distance."""
        if not items:
            return True
        await self._throttle_transaction()
        waiter = asyncio.ensure_future(self.c.wait_for(lambda x: isinstance(x, p.ItemList), 5))
        await self.c.send(p.sell_items(items))
        try:
            await waiter
            return True
        except asyncio.TimeoutError:
            return False

    async def drop(self, object_id: int, count: int, x: int, y: int, z: int) -> None:
        """Drop to the ground (RequestDropItem 0x12); we do not wait for confirmation — InventoryUpdate and DropItem will come."""
        await self._throttle_transaction()
        await self.c.send(p.drop_item(object_id, count, x, y, z))

    async def destroy(self, object_id: int, count: int) -> None:
        """Destroy an item (RequestDestroyItem 0x59); we do not wait for confirmation — InventoryUpdate will come."""
        await self._throttle_transaction()
        await self.c.send(p.destroy_item(object_id, count))

    async def _throttle_transaction(self) -> None:
        loop = asyncio.get_running_loop()
        last = getattr(self.c, "_last_trans", 0.0)
        wait = last + 1.15 - loop.time()
        if wait > 0:
            await asyncio.sleep(wait)
        self.c._last_trans = loop.time()

    # --- skills -------------------------------------------------------------------

    async def cast(self, skill_id: int, target: WorldObject | None = None, timeout: float = 8, *,
                   wait: bool = True, throttle: bool = False) -> bool:
        """Cast on the current target. True — the server started the cast (MagicSkillUse). If the target is far,
        the server first runs up to it, so we wait longer; "Cannot see target" (181) is a refusal.

        wait=False — just send (no target selection, no waiting), always True;
        throttle — keep the flood-protector gap (off by default: that is how the old code sent)."""
        if not wait:
            await self._act(p.magic_skill_use(skill_id), throttle)
            return True
        if target is not None and not await self.select(target):
            return False
        me_oid = self.me.object_id
        waiter = asyncio.ensure_future(self.c.wait_for(
            lambda x: (isinstance(x, p.MagicSkillUse) and x.caster_id == me_oid and x.skill_id == skill_id)
            or (isinstance(x, p.SystemMessage) and x.msg_id in SM_CAST_FAIL), timeout))  # not visible / no MP / wrong target
        await self.c.send(p.magic_skill_use(skill_id))
        try:
            return isinstance(await waiter, p.MagicSkillUse)
        except asyncio.TimeoutError:
            return False

    async def _skill_has(self, sid: int, lvl: int, wait: float = 1.0) -> bool:
        """Skill sid of level not below lvl has appeared in world.skills (SkillList arrives a bit later than the reply)."""
        end = asyncio.get_running_loop().time() + wait
        while True:
            if (self.world.skills.get(sid) or (0, False))[0] >= lvl:
                return True
            if asyncio.get_running_loop().time() >= end:
                return False
            await asyncio.sleep(0.05)

    async def learn_skills(self, trainer: WorldObject, allowed=None) -> list[tuple[int, int]]:
        """Learn from the trainer everything (or only allowed) that SP covers. Returns [(skillId, level)].
        The allowed list sets priority: skills earlier in the list are learned first."""
        learned: list[tuple[int, int]] = []
        self.last_refused: set[int] = set()  # skills refused by the server in this visit
        html = await self.talk(trainer)
        if html is None:
            return learned
        await self._throttle_bypass()
        waiter = asyncio.ensure_future(self.c.wait_for(
            lambda x: isinstance(x, (p.AcquireSkillList, p.AcquireSkillDone, p.SystemMessage)), 5))
        await self.c.send(p.bypass(f"npc_{trainer.object_id}_SkillList"))
        try:
            res = await waiter
        except asyncio.TimeoutError:
            return learned
        for _ in range(30):
            if not isinstance(res, p.AcquireSkillList):
                break
            affordable = [s for s in res.skills if s[2] <= self.me.sp and (allowed is None or s[0] in allowed)]
            if not affordable:
                break
            if isinstance(allowed, list):
                sid, lvl, sp = min(affordable, key=lambda s: (allowed.index(s[0]), s[2]))
            else:
                sid, lvl, sp = min(affordable, key=lambda s: s[2])
            waiter = asyncio.ensure_future(self.c.wait_for(
                lambda x: isinstance(x, (p.AcquireSkillList, p.AcquireSkillDone))
                or (isinstance(x, p.SystemMessage) and x.msg_id == SM_NO_SPELLBOOK), 5))  # no book/materials
            await self.c.send(p.acquire_skill(sid, lvl))
            try:
                res = await waiter
            except asyncio.TimeoutError:
                break
            if not await self._skill_has(sid, lvl):
                # The server did not learn it (no book): this used to log a false skill_learned and retry up to 30 times.
                why = "no_book" if isinstance(res, p.SystemMessage) else "unknown"
                self.log.event("skill_learn_refused", skill=sid, level=lvl, why=why)
                self.last_refused.add(sid)
                break
            learned.append((sid, lvl))
            self.log.event("skill_learned", skill=sid, level=lvl, sp=sp)
        return learned
