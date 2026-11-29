"""World model as seen by one character: the character itself and the objects it can see.

Updated only from server packets (apply). Positions of moving objects are
interpolated by speed between packets.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

from .protocol.game import packets as p


@dataclass
class Movement:
    src: tuple[int, int, int]
    dst: tuple[int, int, int]
    t0: float
    speed: float  # units per second

    def pos(self, now: float) -> tuple[int, int, int]:
        dx, dy, dz = (self.dst[i] - self.src[i] for i in range(3))
        dist = math.hypot(dx, dy)
        if dist < 1 or self.speed <= 0:
            return self.dst
        k = min(1.0, self.speed * (now - self.t0) / dist)
        return (round(self.src[0] + dx * k), round(self.src[1] + dy * k), round(self.src[2] + dz * k))

    def done(self, now: float) -> bool:
        dist = math.hypot(self.dst[0] - self.src[0], self.dst[1] - self.src[1])
        return self.speed <= 0 or self.speed * (now - self.t0) >= dist


@dataclass
class WorldObject:
    object_id: int
    kind: str  # npc | player | item
    name: str = ""
    npc_id: int = 0
    item_id: int = 0
    x: int = 0
    y: int = 0
    z: int = 0
    attackable: bool = False
    dead: bool = False
    run_spd: int = 0
    walk_spd: int = 0
    running: bool = True
    move_mult: float = 1.0
    hp: int | None = None
    max_hp: int | None = None
    move: Movement | None = None

    @property
    def speed(self) -> float:
        return (self.run_spd if self.running else self.walk_spd) * self.move_mult

    def pos(self, now: float | None = None) -> tuple[int, int, int]:
        if self.move is not None:
            return self.move.pos(time.monotonic() if now is None else now)
        return (self.x, self.y, self.z)

    def set_pos(self, x: int, y: int, z: int) -> None:
        self.x, self.y, self.z = x, y, z
        self.move = None


@dataclass
class Me(WorldObject):
    level: int = 0
    exp: int = 0
    sp: int = 0
    mp: int = 0
    max_mp: int = 0
    cp: int = 0
    max_cp: int = 0
    class_id: int = 0
    target_id: int | None = None
    in_combat: bool = False
    sitting: bool = False
    clan_id: int = 0
    ally_id: int = 0
    clan_leader: bool = False  # flag 0x40 in UserInfo.relation
    clan_privs: int = 0
    karma: int = 0  # >0 — PK; 9999999 — cursed weapon holder
    pk_kills: int = 0  # UserInfo; for a cursed weapon holder — player kills (each shaves 3 min off the sentence)
    # Combat stats from UserInfo (0 — not received yet; bot logic reads them via getattr with a default).
    p_atk: int = 0
    atk_spd: int = 0
    p_def: int = 0
    evasion: int = 0
    accuracy: int = 0
    crit: int = 0
    m_atk: int = 0
    m_atk_spd: int = 0  # casting speed
    m_def: int = 0
    cur_load: int = 0
    max_load: int = 0
    paperdoll: dict = field(default_factory=dict)  # slot (PAPERDOLL_SLOTS) -> (object id, item id)


@dataclass
class Html:
    npc_oid: int
    text: str
    t: float


@dataclass
class Clan:
    """Own clan: from PledgeShowMemberListAll / PledgeShowInfoUpdate / PledgeShowMemberList*."""
    clan_id: int
    name: str = ""
    leader_name: str = ""
    level: int = 0
    reputation: int = 0
    ally_id: int = 0
    ally_name: str = ""
    members: dict[str, p.ClanMemberInfo] = field(default_factory=dict)  # name -> member (main clan)

    def has(self, name: str) -> bool:
        low = name.lower()
        return any(n.lower() == low for n in self.members)

    def online(self) -> int:
        return sum(1 for m in self.members.values() if m.online)


@dataclass
class World:
    me: Me | None = None
    objects: dict[int, WorldObject] = field(default_factory=dict)
    inventory: dict[int, p.ItemInfo] = field(default_factory=dict)  # objectId -> item
    skills: dict[int, tuple[int, bool]] = field(default_factory=dict)  # skillId -> (level, passive)
    buffs: dict[int, tuple[int, float]] = field(default_factory=dict)  # skillId -> (level, monotonic end time)
    auto_shots: set[int] = field(default_factory=set)
    quests: dict[int, int] = field(default_factory=dict)  # questId -> cond
    html: Html | None = None
    tutorial_html: Html | None = None
    weight_penalty: int = 0
    death_penalty: int = 0
    grade_penalty: bool = False  # grade penalty (weapon or armor above expertise) from EtcStatusUpdate
    charges: int = 0
    party_leader: int | None = None  # leader objectId; None — not in a party
    party: dict[int, p.PartyMember] = field(default_factory=dict)  # without self
    party_pos: dict[int, tuple[int, int, int]] = field(default_factory=dict)
    # PartySpelled: member objectId -> {skillId: (level, monotonic end time)}; like buffs, but about other members
    party_buffs: dict[int, dict[int, tuple[int, float]]] = field(default_factory=dict)
    # monotonic time of last packet about a member: party window (All/Add/Update), buffs, position
    party_t: dict[int, dict[str, float]] = field(default_factory=dict)
    clan: Clan | None = None
    clan_names: dict[int, str] = field(default_factory=dict)  # clanId -> name (PledgeInfo)

    # --- inventory ----------------------------------------------------------------

    def items(self, item_id: int) -> list[p.ItemInfo]:
        return [i for i in self.inventory.values() if i.item_id == item_id]

    def count(self, item_id: int) -> int:
        return sum(i.count for i in self.inventory.values() if i.item_id == item_id)

    @property
    def adena(self) -> int:
        return self.count(57)

    def equipped(self) -> list[p.ItemInfo]:
        return [i for i in self.inventory.values() if i.equipped]

    def has_buff(self, skill_id: int, min_left: float = 0) -> bool:
        b = self.buffs.get(skill_id)
        return b is not None and (b[1] - time.monotonic() > min_left)

    # --- party -----------------------------------------------------------------------

    def _party_stamp(self, oid: int, what: str, now: float) -> None:
        self.party_t.setdefault(oid, {})[what] = now

    def _party_forget(self, oid: int) -> None:
        self.party_pos.pop(oid, None)
        self.party_buffs.pop(oid, None)
        self.party_t.pop(oid, None)

    def party_members(self, include_me: bool = True, now: float | None = None) -> dict[int, dict]:
        """Party member state from the packets the server sends to every member, including members out of sight.
        Read-only: returns fresh dicts, does not modify the world.

            {object_id: {"name", "hp", "mhp", "mp", "mmp", "cp", "mcp", "lv", "cls", "buffs", "pos", "t", "me", "vis",
                         "dead"}}

        hp/mhp, mp/mmp, cp/mcp, lv, cls — PartySmallWindowAll/Add/Update (the server sends Update when a member's
        HP/MP/CP changes noticeably); buffs — {skill_id: (level, seconds left)} from PartySpelled (without toggle
        buffs; indefinite ones are about 10**7 s; expired ones are not included); pos — object position if the
        member is visible (vis=True, more precise), otherwise from PartyMemberPosition (the server sends it to the
        whole party every 12 s), None — not received yet; t — monotonic time of the last packet about the member;
        dead — HP 0 in the party window or death of a visible object.
        Self (me=True) — from UserInfo/StatusUpdate and AbnormalStatusUpdate (with toggles), t — now;
        include_me=False — without self. Not in a party — empty or just self (a one-member cell)."""
        now = time.monotonic() if now is None else now
        out: dict[int, dict] = {}
        me = self.me
        if include_me and me is not None:
            out[me.object_id] = {
                "name": me.name, "hp": me.hp or 0, "mhp": me.max_hp or 0, "mp": me.mp, "mmp": me.max_mp, "cp": me.cp,
                "mcp": me.max_cp, "lv": me.level, "cls": me.class_id,
                "buffs": {sid: (lvl, end - now) for sid, (lvl, end) in self.buffs.items() if end > now},
                "pos": me.pos(now), "t": now, "me": True, "vis": True, "dead": bool(me.dead)}
        if self.party_leader is None:
            return out
        for oid, m in self.party.items():
            o = self.objects.get(oid)
            vis = o is not None and o.kind == "player"
            stamps = self.party_t.get(oid) or {}
            buffs = self.party_buffs.get(oid) or {}
            out[oid] = {
                "name": m.name, "hp": m.hp, "mhp": m.max_hp, "mp": m.mp, "mmp": m.max_mp,
                "cp": getattr(m, "cp", 0), "mcp": getattr(m, "max_cp", 0), "lv": m.level, "cls": m.class_id,
                "buffs": {sid: (lvl, end - now) for sid, (lvl, end) in buffs.items() if end > now},
                "pos": o.pos(now) if vis else self.party_pos.get(oid), "t": max(stamps.values(), default=0.0),
                "me": False, "vis": vis, "dead": (m.max_hp > 0 and m.hp <= 0) or (vis and o.dead)}
        return out

    def get(self, object_id: int) -> WorldObject | None:
        if self.me is not None and object_id == self.me.object_id:
            return self.me
        return self.objects.get(object_id)

    def distance(self, obj: WorldObject) -> float:
        if self.me is None:
            return math.inf
        a, b = self.me.pos(), obj.pos()
        return math.hypot(a[0] - b[0], a[1] - b[1])

    @property
    def clan_leader(self) -> bool:
        """Whether I am my clan's leader (from UserInfo or from the leader name in the clan list)."""
        me, c = self.me, self.clan
        if me is None or c is None:
            return False
        return me.clan_leader or (bool(c.leader_name) and c.leader_name.lower() == (me.name or "").lower())

    def _clan_for(self, clan_id: int) -> Clan:
        if self.clan is None or self.clan.clan_id != clan_id:
            self.clan = Clan(clan_id)
        return self.clan

    def npcs(self, *, attackable: bool | None = None, alive: bool = True) -> list[WorldObject]:
        out = []
        for o in self.objects.values():
            if o.kind != "npc":
                continue
            if attackable is not None and o.attackable != attackable:
                continue
            if alive and o.dead:
                continue
            out.append(o)
        return out

    def apply(self, pkt) -> None:
        now = time.monotonic()
        match pkt:
            case p.UserInfo():
                if self.me is None or self.me.object_id != pkt.object_id:
                    self.me = Me(object_id=pkt.object_id, kind="player")
                me = self.me
                me.name, me.level, me.exp, me.sp = pkt.name, pkt.level, pkt.exp, pkt.sp
                me.hp, me.max_hp, me.mp, me.max_mp = pkt.hp, pkt.max_hp, pkt.mp, pkt.max_mp
                me.cp, me.max_cp, me.class_id = pkt.cp, pkt.max_cp, pkt.class_id
                me.run_spd, me.walk_spd, me.move_mult = pkt.run_spd, pkt.walk_spd, pkt.move_mult
                me.clan_id, me.ally_id, me.clan_privs = pkt.clan_id, pkt.ally_id, pkt.clan_privs
                me.clan_leader = pkt.clan_leader
                me.karma, me.pk_kills = pkt.karma, pkt.pk_kills
                me.p_atk, me.atk_spd, me.p_def, me.evasion, me.accuracy, me.crit = (
                    pkt.p_atk, pkt.atk_spd, pkt.p_def, pkt.evasion, pkt.accuracy, pkt.crit)
                me.m_atk, me.m_atk_spd, me.m_def = pkt.m_atk, pkt.m_atk_spd, pkt.m_def
                me.cur_load, me.max_load = pkt.cur_load, pkt.max_load
                me.paperdoll = pkt.paperdoll
                if pkt.clan_id == 0:
                    self.clan = None
                elif self.clan is not None and self.clan.clan_id != pkt.clan_id:
                    self.clan = Clan(pkt.clan_id)
                if me.move is None or me.move.done(now):
                    me.set_pos(pkt.x, pkt.y, pkt.z)
            case p.NpcInfo():
                o = self.objects.get(pkt.object_id) or WorldObject(object_id=pkt.object_id, kind="npc")
                o.name, o.npc_id, o.attackable, o.dead = pkt.name, pkt.npc_id, pkt.attackable, pkt.dead
                o.run_spd, o.walk_spd, o.running, o.move_mult = pkt.run_spd, pkt.walk_spd, pkt.running, pkt.move_mult
                o.set_pos(pkt.x, pkt.y, pkt.z)
                self.objects[pkt.object_id] = o
            case p.CharInfo():
                o = self.objects.get(pkt.object_id) or WorldObject(object_id=pkt.object_id, kind="player")
                o.name = pkt.name
                o.set_pos(pkt.x, pkt.y, pkt.z)
                self.objects[pkt.object_id] = o
            case p.SpawnItem() | p.DropItem():
                self.objects[pkt.object_id] = WorldObject(object_id=pkt.object_id, kind="item", item_id=pkt.item_id,
                                                          x=pkt.x, y=pkt.y, z=pkt.z)
            case p.GetItem():
                self.objects.pop(pkt.object_id, None)
            case p.DeleteObject():
                self.objects.pop(pkt.object_id, None)
                if self.me is not None and self.me.target_id == pkt.object_id:
                    self.me.target_id = None
            case p.MoveToLocation():
                o = self.get(pkt.object_id)
                if o is not None:
                    o.x, o.y, o.z = pkt.src
                    o.move = Movement(pkt.src, pkt.dst, now, o.speed)
            case p.MoveToPawn():
                o = self.get(pkt.object_id)
                if o is not None:
                    o.x, o.y, o.z = pkt.pos
                    o.move = Movement(pkt.pos, pkt.target_pos, now, o.speed)
            case p.StopMove() | p.ValidateLocation():
                o = self.get(pkt.object_id)
                if o is not None:
                    o.set_pos(pkt.x, pkt.y, pkt.z)
            case p.TeleportToLocation():
                o = self.get(pkt.object_id)
                if o is not None:
                    o.set_pos(pkt.x, pkt.y, pkt.z)
            case p.ChangeMoveType():
                o = self.get(pkt.object_id)
                if o is not None:
                    o.running = pkt.running
            case p.StatusUpdate():
                o = self.get(pkt.object_id)
                if o is not None:
                    a = pkt.attrs
                    if "hp" in a:
                        o.hp = a["hp"]
                    if "max_hp" in a:
                        o.max_hp = a["max_hp"]
                    if isinstance(o, Me):
                        for k in ("level", "exp", "sp", "mp", "max_mp", "cp", "max_cp"):
                            if k in a:
                                setattr(o, k, a[k])
            case p.Die():
                o = self.get(pkt.object_id)
                if o is not None:
                    o.dead = True
                    o.move = None
            case p.Revive():
                o = self.get(pkt.object_id)
                if o is not None:
                    o.dead = False
                    if isinstance(o, Me):
                        o.sitting = False
            case p.MyTargetSelected():
                if self.me is not None:
                    self.me.target_id = pkt.object_id
            case p.TargetUnselected():
                if self.me is not None and pkt.object_id == self.me.object_id:
                    self.me.target_id = None
            case p.AutoAttackStart():
                if self.me is not None and pkt.object_id == self.me.object_id:
                    self.me.in_combat = True
            case p.AutoAttackStop():
                if self.me is not None and pkt.object_id == self.me.object_id:
                    self.me.in_combat = False
            case p.ItemList():
                self.inventory = {i.object_id: i for i in pkt.items}
            case p.InventoryUpdate():
                for change, item in pkt.changes:
                    if change == p.ITEM_REMOVED:
                        self.inventory.pop(item.object_id, None)
                    else:
                        self.inventory[item.object_id] = item
            case p.SkillList():
                self.skills = dict(pkt.skills)
            case p.AbnormalStatusUpdate():
                self.buffs = {sid: (lvl, now + (secs if secs >= 0 else 10**7))
                              for sid, (lvl, secs) in pkt.effects.items()}
            case p.ExAutoSoulShot():
                (self.auto_shots.add if pkt.enabled else self.auto_shots.discard)(pkt.item_id)
            case p.QuestList():
                self.quests = dict(pkt.quests)
            case p.NpcHtmlMessage():
                self.html = Html(pkt.npc_oid, pkt.html, now)
            case p.TutorialShowHtml():
                self.tutorial_html = Html(0, pkt.html, now)
            case p.TutorialCloseHtml():
                self.tutorial_html = None
            case p.EtcStatusUpdate():
                self.weight_penalty, self.death_penalty = pkt.weight_penalty, pkt.death_penalty
                self.grade_penalty, self.charges = pkt.grade_penalty, pkt.charges
            case p.PartySmallWindowAll():
                self.party_leader = pkt.leader_id
                self.party = {m.object_id: m for m in pkt.members}
                for oid in [o for o in set(self.party_pos) | set(self.party_buffs) | set(self.party_t) if o not in self.party]:
                    self._party_forget(oid)
                for m in pkt.members:
                    self._party_stamp(m.object_id, "win", now)
            case p.PartySmallWindowAdd():
                self.party_leader = pkt.leader_id
                self.party[pkt.member.object_id] = pkt.member
                self._party_stamp(pkt.member.object_id, "win", now)
            case p.PartySmallWindowUpdate():
                if pkt.member.object_id in self.party:
                    self.party[pkt.member.object_id] = pkt.member
                    self._party_stamp(pkt.member.object_id, "win", now)
            case p.PartySmallWindowDelete():
                self.party.pop(pkt.object_id, None)
                self._party_forget(pkt.object_id)
            case p.PartySmallWindowDeleteAll():
                self.party_leader = None
                self.party.clear()
                self.party_pos.clear()
                self.party_buffs.clear()
                self.party_t.clear()
            case p.PartyMemberPosition():
                self.party_pos.update(pkt.positions)
                for oid in pkt.positions:
                    if oid in self.party:
                        self._party_stamp(oid, "pos", now)
            case p.PartySpelled():
                if pkt.kind == 0 and pkt.object_id in self.party:  # about self — AbnormalStatusUpdate (toggles go there)
                    self.party_buffs[pkt.object_id] = {sid: (lvl, now + (secs if secs >= 0 else 10**7))
                                                       for sid, (lvl, secs) in pkt.effects.items()}
                    self._party_stamp(pkt.object_id, "buffs", now)
            case p.PledgeShowMemberListAll():
                if pkt.pledge_type == 0:  # main clan; sub-units — later
                    c = self._clan_for(pkt.clan_id)
                    c.name, c.leader_name, c.level, c.reputation = pkt.name, pkt.leader_name, pkt.level, pkt.reputation
                    c.ally_id, c.ally_name = pkt.ally_id, pkt.ally_name
                    c.members = {m.name: m for m in pkt.members}
                    self.clan_names[pkt.clan_id] = pkt.name
                    if self.me is not None:
                        self.me.clan_id = pkt.clan_id
            case p.PledgeShowInfoUpdate():
                c = self._clan_for(pkt.clan_id)
                c.level, c.reputation, c.ally_id, c.ally_name = pkt.level, pkt.reputation, pkt.ally_id, pkt.ally_name
            case p.PledgeShowMemberListAdd() | p.PledgeShowMemberListUpdate():
                if self.clan is not None and pkt.member.pledge_type == 0:
                    old = next((n for n in self.clan.members if n.lower() == pkt.member.name.lower()), None)
                    if old is not None and old != pkt.member.name:
                        self.clan.members.pop(old)
                    if isinstance(pkt, p.PledgeShowMemberListAdd) or old is not None:
                        self.clan.members[pkt.member.name] = pkt.member
            case p.PledgeShowMemberListDelete():
                if self.clan is not None:
                    for n in [n for n in self.clan.members if n.lower() == pkt.name.lower()]:
                        self.clan.members.pop(n)
            case p.PledgeShowMemberListDeleteAll():
                # Left the clan / kicked out — or broadcastClanStatus (MemberListAll follows).
                # Only UserInfo updates the character's clanId.
                self.clan = None
            case p.JoinPledge():
                if self.me is not None:
                    self.me.clan_id = pkt.clan_id
                self._clan_for(pkt.clan_id)
            case p.PledgeInfo():
                self.clan_names[pkt.clan_id] = pkt.name
            case p.PledgeStatusChanged():
                if self.me is not None and self.clan is not None and pkt.clan_id == self.clan.clan_id:
                    self.me.clan_leader = pkt.leader_id == self.me.object_id
            case p.ChangeWaitType():
                if self.me is not None and pkt.object_id == self.me.object_id:
                    self.me.sitting = pkt.wait_type == 0
