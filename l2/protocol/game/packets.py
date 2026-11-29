"""Interlude game-server packets (protocol 746).

Source: gameserver/network/serverpackets/*.java, clientpackets/*.java,
numbers: ServerPackets.java and ClientPackets.java in Mobius.
Only what is needed now is parsed; the rest arrives as Unknown.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ...model import (ITEM_ADDED, ITEM_MODIFIED, ITEM_REMOVED, ClanMemberInfo, Hit, ItemInfo,  # noqa: F401
                      PartyMember, ShopItem)
from ..buffer import PacketReader, PacketWriter

PROTOCOL_VERSION = 746

SERVER_PACKETS: dict[int, type] = {}
SERVER_EX_PACKETS: dict[int, type] = {}  # 0xFE + u16


def server_packet(opcode: int, ex: int | None = None):
    def deco(cls):
        cls.OPCODE = opcode
        cls.EX = ex
        if ex is None:
            SERVER_PACKETS[opcode] = cls
        else:
            SERVER_EX_PACKETS[ex] = cls
        return cls

    return deco


@dataclass
class Unknown:
    opcode: int
    body: bytes


def parse_server_packet(data: bytes):
    if data[0] == 0xFE and len(data) >= 3:
        ex = data[1] | (data[2] << 8)
        cls = SERVER_EX_PACKETS.get(ex)
        if cls is None:
            return Unknown(opcode=0xFE00 | ex, body=data[3:])
        return cls.parse(PacketReader(data, 3))
    cls = SERVER_PACKETS.get(data[0])
    if cls is None:
        return Unknown(opcode=data[0], body=data[1:])
    return cls.parse(PacketReader(data, 1))


# --- entry ---------------------------------------------------------------------


@server_packet(0x00)
@dataclass
class KeyPacket:
    protocol_ok: bool
    key: bytes
    encryption: bool
    server_id: int

    @classmethod
    def parse(cls, r):
        ok = bool(r.u8())
        key = r.bytes(8)
        return cls(protocol_ok=ok, key=key, encryption=bool(r.i32()), server_id=r.i32())


@server_packet(0x14)
@dataclass
class AuthLoginFail:
    reason: int

    @classmethod
    def parse(cls, r):
        return cls(reason=r.i32())


@dataclass
class CharSlot:
    slot: int
    name: str
    object_id: int
    clan_id: int
    sex: int
    race: int
    base_class: int
    hp: float
    mp: float
    sp: int
    exp: int
    level: int
    karma: int
    max_hp: float
    max_mp: float
    delete_timer: int
    class_id: int
    last_active: bool


@server_packet(0x13)
@dataclass
class CharSelectionInfo:
    chars: list[CharSlot] = field(default_factory=list)

    @classmethod
    def parse(cls, r):
        chars = []
        for slot in range(r.i32()):
            name = r.str()
            object_id = r.i32()
            r.str()  # account
            r.i32()  # session
            clan_id = r.i32()
            r.i32()  # builder level
            sex, race, base_class = r.i32(), r.i32(), r.i32()
            r.bytes(16)  # server name and three zeros
            hp, mp = r.f64(), r.f64()
            sp = r.i32()
            exp = r.i64()
            level, karma = r.i32(), r.i32()
            r.bytes(9 * 4 + 17 * 4 * 2 + 3 * 4)  # zeros, paperdoll objectId/itemId, appearance
            max_hp, max_mp = r.f64(), r.f64()
            delete_timer, class_id = r.i32(), r.i32()
            last_active = bool(r.i32())
            r.u8()  # enchant
            r.i32()  # augmentation
            chars.append(CharSlot(slot, name, object_id, clan_id, sex, race, base_class, hp, mp, sp, exp,
                                  level, karma, max_hp, max_mp, delete_timer, class_id, last_active))
        return cls(chars=chars)


@server_packet(0x19)
@dataclass
class CharCreateOk:
    @classmethod
    def parse(cls, r):
        return cls()


CHAR_CREATE_FAIL_REASONS = {
    0: "CREATION_FAILED", 1: "TOO_MANY_CHARACTERS", 2: "NAME_ALREADY_EXISTS",
    3: "16_ENG_CHARS", 4: "INCORRECT_NAME", 5: "CREATE_NOT_ALLOWED", 6: "CHOOSE_ANOTHER_SVR",
}


@server_packet(0x1A)
@dataclass
class CharCreateFail:
    reason: int

    @classmethod
    def parse(cls, r):
        return cls(reason=r.i32())

    @property
    def reason_name(self) -> str:
        return CHAR_CREATE_FAIL_REASONS.get(self.reason, str(self.reason))


@server_packet(0x15)
@dataclass
class CharSelected:
    name: str
    object_id: int
    title: str
    sex: int
    race: int
    class_id: int
    x: int
    y: int
    z: int
    hp: float
    mp: float
    sp: int
    exp: int
    level: int

    @classmethod
    def parse(cls, r):
        name, object_id, title = r.str(), r.i32(), r.str()
        r.i32(); r.i32(); r.i32()  # session, clan, 0
        sex, race, class_id = r.i32(), r.i32(), r.i32()
        r.i32()
        x, y, z = r.i32(), r.i32(), r.i32()
        hp, mp = r.f64(), r.f64()
        sp, exp, level = r.i32(), r.i64(), r.i32()
        return cls(name, object_id, title, sex, race, class_id, x, y, z, hp, mp, sp, exp, level)


# --- character and objects ---------------------------------------------------


# The paperdoll slot order in UserInfo (Inventory.PAPERDOLL_*): 17 object ids in a row, then 17 item ids.
PAPERDOLL_SLOTS = ("under", "rear", "lear", "neck", "rfinger", "lfinger", "head", "rhand", "lhand",
                   "gloves", "chest", "legs", "feet", "cloak", "rhand2", "hair", "face")
JEWEL_SLOTS = ("neck", "rear", "lear", "rfinger", "lfinger")


@server_packet(0x04)
@dataclass
class UserInfo:
    x: int
    y: int
    z: int
    object_id: int
    name: str
    race: int
    sex: int
    base_class: int
    level: int
    exp: int
    max_hp: int
    hp: int
    max_mp: int
    mp: int
    sp: int
    p_atk: int
    atk_spd: int
    run_spd: int
    walk_spd: int
    move_mult: float
    title: str
    class_id: int
    max_cp: int
    cp: int
    clan_id: int = 0
    ally_id: int = 0
    relation: int = 0  # 0x40 — clan leader (UserInfo._relation)
    clan_privs: int = 0  # ClanPrivileges mask
    karma: int = 0  # 9999999 on the cursed-weapon owner (CursedWeapon.activate)
    # Combat stats and load (UserInfo.writeImpl; all fields come with safe defaults).
    p_def: int = 0
    evasion: int = 0
    accuracy: int = 0
    crit: int = 0
    m_atk: int = 0
    m_atk_spd: int = 0  # cast speed
    m_def: int = 0
    cur_load: int = 0
    max_load: int = 0
    paperdoll_oid: tuple = ()  # the 17 PAPERDOLL_SLOTS: object id of what's equipped (0 — empty)
    paperdoll_item: tuple = ()  # the 17 slots: item id of what's equipped (0 — empty)
    pk_kills: int = 0  # on the cursed-weapon owner — its player kills (CursedWeapon.increaseKills: setPkKills(_nbKills))

    @property
    def paperdoll(self) -> dict:
        """slot -> (object id, item id) for occupied slots only."""
        return {n: (o, i) for n, o, i in zip(PAPERDOLL_SLOTS, self.paperdoll_oid, self.paperdoll_item) if o}

    @property
    def clan_leader(self) -> bool:
        return bool(self.relation & 0x40)

    @classmethod
    def parse(cls, r):
        x, y, z = r.i32(), r.i32(), r.i32()
        r.i32()  # vehicle
        object_id, name = r.i32(), r.str()
        race, sex, base_class, level = r.i32(), r.i32(), r.i32(), r.i32()
        exp = r.i64()
        r.bytes(6 * 4)  # STR DEX CON INT WIT MEN
        max_hp, hp, max_mp, mp, sp = r.i32(), r.i32(), r.i32(), r.i32(), r.i32()
        cur_load, max_load = r.i32(), r.i32()
        r.i32()  # 20 without a weapon / 40 with one
        pd_oid = tuple(r.i32() for _ in range(17))
        pd_item = tuple(r.i32() for _ in range(17))
        r.bytes(30 * 2 + 2 * 4)  # C6: 30 shorts + 2 augmentations
        p_atk, atk_spd = r.i32(), r.i32()
        p_def, evasion, accuracy, crit, m_atk, m_atk_spd = (r.i32() for _ in range(6))
        r.i32()  # pAtkSpd a second time
        m_def = r.i32()
        _pvp_flag, karma = r.i32(), r.i32()
        run_spd, walk_spd = r.i32(), r.i32()
        r.bytes(6 * 4)
        move_mult = r.f64()
        r.bytes(3 * 8 + 3 * 4 + 4)  # attack multiplier, collision, appearance, builder
        title = r.str()
        clan_id, _crest, ally_id, _ally_crest, relation = r.i32(), r.i32(), r.i32(), r.i32(), r.i32()
        r.bytes(3)  # mount/store/craft
        pk_kills, _pvp_kills = r.i32(), r.i32()
        r.bytes(r.u16() * 2)  # cubes
        r.bytes(1 + 4 + 1)  # party room, abnormal, water
        clan_privs = r.i32()
        r.bytes(2 + 2 + 4 + 2)  # recommendations, mount, inventory limit
        class_id = r.i32()
        r.i32()
        max_cp, cp = r.i32(), r.i32()
        return cls(x, y, z, object_id, name, race, sex, base_class, level, exp, max_hp, hp, max_mp, mp, sp,
                   p_atk, atk_spd, run_spd, walk_spd, move_mult, title, class_id, max_cp, cp,
                   clan_id, ally_id, relation, clan_privs, karma,
                   p_def, evasion, accuracy, crit, m_atk, m_atk_spd, m_def, cur_load, max_load, pd_oid, pd_item, pk_kills)


@server_packet(0x03)
@dataclass
class CharInfo:
    x: int
    y: int
    z: int
    object_id: int
    name: str

    @classmethod
    def parse(cls, r):
        x, y, z = r.i32(), r.i32(), r.i32()
        r.i32()
        return cls(x, y, z, r.i32(), r.str())


@server_packet(0x16)
@dataclass
class NpcInfo:
    object_id: int
    npc_id: int
    attackable: bool
    x: int
    y: int
    z: int
    heading: int
    run_spd: int
    walk_spd: int
    move_mult: float
    collision_radius: float
    running: bool
    in_combat: bool
    dead: bool
    name: str
    title: str

    @classmethod
    def parse(cls, r):
        object_id = r.i32()
        npc_id = r.i32() - 1000000
        attackable = bool(r.i32())
        x, y, z, heading = r.i32(), r.i32(), r.i32(), r.i32()
        r.bytes(3 * 4)  # 0, mAtkSpd, pAtkSpd
        run_spd, walk_spd = r.i32(), r.i32()
        r.bytes(6 * 4)
        move_mult = r.f64()
        r.f64()
        radius = r.f64()
        r.f64()
        r.bytes(3 * 4 + 1)  # weapon, chest, shield, "name above head"
        running, in_combat, dead = bool(r.u8()), bool(r.u8()), bool(r.u8())
        r.u8()
        name, title = r.str(), r.str()
        return cls(object_id, npc_id, attackable, x, y, z, heading, run_spd, walk_spd, move_mult, radius,
                   running, in_combat, dead, name, title)


@server_packet(0x12)
@dataclass
class DeleteObject:
    object_id: int

    @classmethod
    def parse(cls, r):
        return cls(object_id=r.i32())


@server_packet(0x01)
@dataclass
class MoveToLocation:
    object_id: int
    dst: tuple[int, int, int]
    src: tuple[int, int, int]

    @classmethod
    def parse(cls, r):
        oid = r.i32()
        dst = (r.i32(), r.i32(), r.i32())
        return cls(oid, dst, (r.i32(), r.i32(), r.i32()))


@server_packet(0x60)
@dataclass
class MoveToPawn:
    object_id: int
    target_id: int
    distance: int
    pos: tuple[int, int, int]
    target_pos: tuple[int, int, int]

    @classmethod
    def parse(cls, r):
        oid, tid, dist = r.i32(), r.i32(), r.i32()
        pos = (r.i32(), r.i32(), r.i32())
        return cls(oid, tid, dist, pos, (r.i32(), r.i32(), r.i32()))


@server_packet(0x47)
@dataclass
class StopMove:
    object_id: int
    x: int
    y: int
    z: int
    heading: int

    @classmethod
    def parse(cls, r):
        return cls(r.i32(), r.i32(), r.i32(), r.i32(), r.i32())


@server_packet(0x61)
@dataclass
class ValidateLocation:
    object_id: int
    x: int
    y: int
    z: int
    heading: int

    @classmethod
    def parse(cls, r):
        return cls(r.i32(), r.i32(), r.i32(), r.i32(), r.i32())


@server_packet(0x28)
@dataclass
class TeleportToLocation:
    object_id: int
    x: int
    y: int
    z: int

    @classmethod
    def parse(cls, r):
        return cls(r.i32(), r.i32(), r.i32(), r.i32())


STATUS_ATTRS = {0x01: "level", 0x02: "exp", 0x09: "hp", 0x0A: "max_hp", 0x0B: "mp", 0x0C: "max_mp",
                0x0D: "sp", 0x21: "cp", 0x22: "max_cp"}


@server_packet(0x0E)
@dataclass
class StatusUpdate:
    object_id: int
    attrs: dict[str, int]

    @classmethod
    def parse(cls, r):
        oid = r.i32()
        attrs = {}
        for _ in range(r.i32()):
            key, value = r.i32(), r.i32()
            attrs[STATUS_ATTRS.get(key, f"0x{key:02x}")] = value
        return cls(oid, attrs)


@server_packet(0x06)
@dataclass
class Die:
    object_id: int
    can_teleport: bool
    sweepable: bool

    @classmethod
    def parse(cls, r):
        oid, can_tp = r.i32(), bool(r.i32())
        r.bytes(3 * 4)
        return cls(oid, can_tp, bool(r.i32()))


@server_packet(0x07)
@dataclass
class Revive:
    object_id: int

    @classmethod
    def parse(cls, r):
        return cls(r.i32())


@server_packet(0x05)
@dataclass
class Attack:
    attacker_id: int
    hits: list[Hit]

    @classmethod
    def parse(cls, r):
        attacker = r.i32()
        hits = [Hit(r.i32(), r.i32(), r.u8())]
        r.bytes(12)
        for _ in range(r.u16()):
            hits.append(Hit(r.i32(), r.i32(), r.u8()))
        return cls(attacker, hits)


@server_packet(0xA6)
@dataclass
class MyTargetSelected:
    object_id: int
    color: int

    @classmethod
    def parse(cls, r):
        return cls(r.i32(), r.u16())


@server_packet(0x29)
@dataclass
class TargetSelected:
    object_id: int
    target_id: int

    @classmethod
    def parse(cls, r):
        return cls(r.i32(), r.i32())


@server_packet(0x2A)
@dataclass
class TargetUnselected:
    object_id: int

    @classmethod
    def parse(cls, r):
        return cls(r.i32())


@server_packet(0x2B)
@dataclass
class AutoAttackStart:
    object_id: int

    @classmethod
    def parse(cls, r):
        return cls(r.i32())


@server_packet(0x2C)
@dataclass
class AutoAttackStop:
    object_id: int

    @classmethod
    def parse(cls, r):
        return cls(r.i32())


@server_packet(0x25)
@dataclass
class ActionFailed:
    @classmethod
    def parse(cls, r):
        return cls()


@server_packet(0x2E)
@dataclass
class ChangeMoveType:
    object_id: int
    running: bool

    @classmethod
    def parse(cls, r):
        return cls(r.i32(), bool(r.i32()))


# --- items on the ground ------------------------------------------------------


@server_packet(0x0B)
@dataclass
class SpawnItem:
    object_id: int
    item_id: int
    x: int
    y: int
    z: int
    count: int

    @classmethod
    def parse(cls, r):
        oid, item_id, x, y, z = r.i32(), r.i32(), r.i32(), r.i32(), r.i32()
        r.i32()
        return cls(oid, item_id, x, y, z, r.i32())


@server_packet(0x0C)
@dataclass
class DropItem:
    dropper_id: int
    object_id: int
    item_id: int
    x: int
    y: int
    z: int
    count: int

    @classmethod
    def parse(cls, r):
        dropper, oid, item_id, x, y, z = r.i32(), r.i32(), r.i32(), r.i32(), r.i32(), r.i32()
        r.i32()
        return cls(dropper, oid, item_id, x, y, z, r.i32())


@server_packet(0x0D)
@dataclass
class GetItem:
    player_id: int
    object_id: int

    @classmethod
    def parse(cls, r):
        return cls(r.i32(), r.i32())


# --- messages and housekeeping --------------------------------------------------

from ...sysmsg import SM_EARNED_EXP, SM_EARNED_EXP_SP  # noqa: E402,F401


@server_packet(0x64)
@dataclass
class SystemMessage:
    msg_id: int
    params: list

    @classmethod
    def parse(cls, r):
        msg_id = r.i32()
        params = []
        for _ in range(r.i32()):
            t = r.i32()
            if t in (0, 12):
                params.append(r.str())
            elif t == 6:
                params.append(r.i64())
            elif t == 4:
                params.append((r.i32(), r.i32()))
            elif t == 7:
                params.append((r.i32(), r.i32(), r.i32()))
            else:
                params.append(r.i32())
        return cls(msg_id, params)


@server_packet(0x4A)
@dataclass
class CreatureSay:
    object_id: int
    chat_type: int
    sender: str
    text: str

    @classmethod
    def parse(cls, r):
        oid, chat_type = r.i32(), r.i32()
        try:
            sender = r.str()
            text = r.str()
        except ValueError:
            sender, text = "", ""
        return cls(oid, chat_type, sender, text)


@server_packet(0xD3)
@dataclass
class NetPing:
    ping_id: int

    @classmethod
    def parse(cls, r):
        return cls(r.i32())


@server_packet(0x26)
@dataclass
class ServerClose:
    @classmethod
    def parse(cls, r):
        return cls()


@server_packet(0x7E)
@dataclass
class LeaveWorld:
    @classmethod
    def parse(cls, r):
        return cls()


# --- client -> server -------------------------------------------------------


def protocol_version(version: int = PROTOCOL_VERSION) -> bytes:
    return PacketWriter().u8(0x00).i32(version).getvalue()


def auth_login(account: str, login_ok1: int, login_ok2: int, play_ok1: int, play_ok2: int) -> bytes:
    # Key order as in AuthLogin.readImpl: playKey2, playKey1, loginKey1, loginKey2.
    return (PacketWriter().u8(0x08).str(account).i32(play_ok2).i32(play_ok1)
            .i32(login_ok1).i32(login_ok2).getvalue())


def new_character() -> bytes:
    return bytes([0x0E])


def character_create(name: str, race: int, female: bool, class_id: int,
                     hair_style: int = 0, hair_color: int = 0, face: int = 0) -> bytes:
    w = PacketWriter().u8(0x0B).str(name).i32(race).i32(int(female)).i32(class_id)
    for _ in range(6):
        w.i32(0)  # stats: the server takes them from the class template
    return w.i32(hair_style).i32(hair_color).i32(face).getvalue()


def character_select(slot: int) -> bytes:
    return PacketWriter().u8(0x0D).i32(slot).u16(0).i32(0).i32(0).i32(0).getvalue()


def enter_world() -> bytes:
    # The server reads 104 bytes (unknown arrays + tracert) without checking the contents.
    return bytes([0x03]) + bytes(104)


def move_to_location(dst: tuple[int, int, int], src: tuple[int, int, int], mouse: bool = True) -> bytes:
    return (PacketWriter().u8(0x01).i32(dst[0]).i32(dst[1]).i32(dst[2])
            .i32(src[0]).i32(src[1]).i32(src[2]).i32(int(mouse)).getvalue())


def action(object_id: int, origin: tuple[int, int, int], shift: bool = False) -> bytes:
    return (PacketWriter().u8(0x04).i32(object_id).i32(origin[0]).i32(origin[1]).i32(origin[2])
            .u8(int(shift)).getvalue())


def attack_request(object_id: int, origin: tuple[int, int, int], shift: bool = False) -> bytes:
    return (PacketWriter().u8(0x0A).i32(object_id).i32(origin[0]).i32(origin[1]).i32(origin[2])
            .u8(int(shift)).getvalue())


def appearing() -> bytes:
    return bytes([0x30])


def request_target_cancel() -> bytes:
    return PacketWriter().u8(0x37).u16(0).getvalue()


def say(text: str, chat_type: int = 0, target: str | None = None) -> bytes:
    w = PacketWriter().u8(0x38).str(text).i32(chat_type)
    if target is not None:
        w.str(target)
    return w.getvalue()


def validate_position(x: int, y: int, z: int, heading: int = 0) -> bytes:
    return PacketWriter().u8(0x48).i32(x).i32(y).i32(z).i32(heading).i32(0).getvalue()


def request_restart_point(point: int = 0) -> bytes:
    # 0 — to town.
    return PacketWriter().u8(0x6D).i32(point).getvalue()


def dlg_answer(msg_id: int, answer: int, requester_id: int = 0) -> bytes:
    """DlgAnswer 0xC5: answer to ConfirmDlg (1 — yes). 1510 — "$s1 is trying to resurrect you" (Player.reviveAnswer)."""
    return PacketWriter().u8(0xC5).i32(msg_id).i32(answer).i32(requester_id).getvalue()


def net_ping_reply(ping_id: int) -> bytes:
    return PacketWriter().u8(0xA8).i32(ping_id).i32(0).i32(0).getvalue()


def logout() -> bytes:
    return bytes([0x09])


# =============================================================================
# Inventory, dialogs, shops, skills, tutorial (see the Mobius sources)
# =============================================================================


def _read_item_info(r) -> ItemInfo:
    type1 = r.u16()
    oid, item_id, count = r.i32(), r.i32(), r.i32()
    type2 = r.u16()
    r.u16()
    equipped = bool(r.u16())
    body_part = r.i32()
    enchant = r.u16()
    r.u16()
    r.i32()  # augmentation
    r.i32()  # mana
    return ItemInfo(oid, item_id, count, type1, type2, equipped, body_part, enchant)


@server_packet(0x1B)
@dataclass
class ItemList:
    show_window: bool
    items: list[ItemInfo]

    @classmethod
    def parse(cls, r):
        show = bool(r.u16())
        return cls(show, [_read_item_info(r) for _ in range(r.u16())])


@server_packet(0x27)
@dataclass
class InventoryUpdate:
    changes: list[tuple[int, ItemInfo]]

    @classmethod
    def parse(cls, r):
        out = []
        for _ in range(r.u16()):
            change = r.u16()
            out.append((change, _read_item_info(r)))
        return cls(out)


@server_packet(0x58)
@dataclass
class SkillList:
    skills: dict[int, tuple[int, bool]]  # id -> (level, passive)

    @classmethod
    def parse(cls, r):
        out = {}
        for _ in range(r.i32()):
            passive, level, sid = bool(r.i32()), r.i32(), r.i32()
            r.u8()
            out[sid] = (level, passive)
        return cls(out)


@server_packet(0xFE, ex=0x12)
@dataclass
class ExAutoSoulShot:
    item_id: int
    enabled: bool

    @classmethod
    def parse(cls, r):
        return cls(r.i32(), bool(r.i32()))


@server_packet(0x0F)
@dataclass
class NpcHtmlMessage:
    npc_oid: int
    html: str
    item_id: int

    @classmethod
    def parse(cls, r):
        return cls(r.i32(), r.str(), r.i32())


@server_packet(0x11)
@dataclass
class BuyList:
    adena: int
    list_id: int
    items: list[ShopItem]

    @classmethod
    def parse(cls, r):
        adena, list_id = r.i32(), r.i32()
        r.u16()  # count may not match the number of entries (sold-out limit)
        items = []
        while r.remaining >= 32:
            r.u16()
            r.i32()
            item_id, stock = r.i32(), r.i32()
            type2 = r.u16()
            r.u16()
            body_part = r.i32()
            r.bytes(6)
            items.append(ShopItem(item_id, r.i32(), stock, type2, body_part))
        return cls(adena, list_id, items)


@server_packet(0x10)
@dataclass
class SellList:
    adena: int
    list_id: int
    items: list[tuple[int, int, int, int]]  # (objectId, itemId, count, price)

    @classmethod
    def parse(cls, r):
        adena, list_id = r.i32(), r.i32()
        items = []
        for _ in range(r.u16()):
            r.u16()
            oid, item_id, count = r.i32(), r.i32(), r.i32()
            r.bytes(2 + 2 + 4 + 2 + 2 + 2)
            items.append((oid, item_id, count, r.i32()))
        return cls(adena, list_id, items)


@server_packet(0xA0)
@dataclass
class TutorialShowHtml:
    html: str

    @classmethod
    def parse(cls, r):
        return cls(r.str())


@server_packet(0xA1)
@dataclass
class TutorialShowQuestionMark:
    mark_id: int

    @classmethod
    def parse(cls, r):
        return cls(r.i32())


@server_packet(0xA2)
@dataclass
class TutorialEnableClientEvent:
    event_id: int

    @classmethod
    def parse(cls, r):
        return cls(r.i32())


@server_packet(0xA3)
@dataclass
class TutorialCloseHtml:
    @classmethod
    def parse(cls, r):
        return cls()


@server_packet(0x80)
@dataclass
class QuestList:
    quests: dict[int, int]  # questId -> cond (or flags)

    @classmethod
    def parse(cls, r):
        out = {}
        for _ in range(r.u16()):
            qid = r.i32()
            out[qid] = r.i32()
        return cls(out)


@server_packet(0x98)
@dataclass
class PlaySound:
    sound: str

    @classmethod
    def parse(cls, r):
        r.i32()
        return cls(r.str())


@server_packet(0x48)
@dataclass
class MagicSkillUse:
    caster_id: int
    target_id: int
    skill_id: int
    level: int
    hit_time: int
    reuse: int

    @classmethod
    def parse(cls, r):
        return cls(r.i32(), r.i32(), r.i32(), r.i32(), r.i32(), r.i32())


@server_packet(0x7F)
@dataclass
class AbnormalStatusUpdate:
    effects: dict[int, tuple[int, int]]  # skillId -> (level, seconds left)

    @classmethod
    def parse(cls, r):
        out = {}
        for _ in range(r.u16()):
            sid, lvl, secs = r.i32(), r.u16(), r.i32()
            out[sid] = (lvl, secs)
        return cls(out)


@server_packet(0xF3)
@dataclass
class EtcStatusUpdate:
    """Mobius EtcStatusUpdate.writeImpl: charges, weightPenalty, chat blocked, danger zone,
    grade penalty (one field: 1 if the weapon OR armor penalty > 0), charm of courage, Death Penalty level."""
    weight_penalty: int
    death_penalty: int
    charges: int = 0
    chat_blocked: bool = False
    danger_zone: bool = False
    grade_penalty: bool = False
    charm_of_courage: bool = False

    @classmethod
    def parse(cls, r):
        charges = r.i32()
        weight = r.i32()
        chat, danger, grade, charm = (bool(r.i32()) for _ in range(4))
        return cls(weight, r.i32(), charges, chat, danger, grade, charm)


@server_packet(0x2D)
@dataclass
class SocialAction:
    object_id: int
    action_id: int  # 15 = level up

    @classmethod
    def parse(cls, r):
        return cls(r.i32(), r.i32())


@server_packet(0x2F)
@dataclass
class ChangeWaitType:
    object_id: int
    wait_type: int  # 0 sitting, 1 standing

    @classmethod
    def parse(cls, r):
        return cls(r.i32(), r.i32())


@server_packet(0xED)
@dataclass
class ConfirmDlg:
    msg_id: int
    body: bytes

    @classmethod
    def parse(cls, r):
        return cls(r.i32(), r.bytes(r.remaining))


@server_packet(0x8A)
@dataclass
class AcquireSkillList:
    skill_type: int
    skills: list[tuple[int, int, int]]  # (skillId, nextLevel, spCost)

    @classmethod
    def parse(cls, r):
        st = r.i32()
        out = []
        for _ in range(r.i32()):
            sid, lvl = r.i32(), r.i32()
            r.i32()
            sp = r.i32()
            r.i32()
            out.append((sid, lvl, sp))
        return cls(st, out)


@server_packet(0x8E)
@dataclass
class AcquireSkillDone:
    @classmethod
    def parse(cls, r):
        return cls()


# --- craft (RecipeManager): the id in the book and in RequestRecipeItemMakeSelf is the id of the recipe LIST (Recipes.xml item id),
# not the id of the recipe item; a foreign id is punished by the server with DEFAULT_PUNISH (kick) — craft only what the book sent.


@server_packet(0xD6)
@dataclass
class RecipeBookItemList:
    """RecipeBookItemList.java: d 0 — the dwarven book / 1 — common, d maxMp, d n, n × (d recipe list id, d number)."""
    dwarven: bool
    max_mp: int
    recipes: list[int]

    @classmethod
    def parse(cls, r):
        dwarven, max_mp = r.i32() == 0, r.i32()
        out = []
        for _ in range(r.i32()):
            out.append(r.i32())
            r.i32()
        return cls(dwarven, max_mp, out)


@server_packet(0xD7)
@dataclass
class RecipeItemMakeInfo:
    """RecipeItemMakeInfo.java (craft result): d recipe list id, d 0 dwarven / 1 common, d MP, d maxMP, d 1 success / 0 failure."""
    recipe_id: int
    mp: int
    max_mp: int
    success: bool

    @classmethod
    def parse(cls, r):
        rid = r.i32()
        r.i32()
        return cls(rid, r.i32(), r.i32(), bool(r.i32()))


# --- client -> server (continued) -------------------------------------------


def use_item(object_id: int) -> bytes:
    return PacketWriter().u8(0x14).i32(object_id).i32(0).getvalue()


def bypass(command: str) -> bytes:
    if not command:
        raise ValueError("the server treats an empty bypass as leaving the game")
    return PacketWriter().u8(0x21).str(command).getvalue()


def link_html(path: str) -> bytes:
    return PacketWriter().u8(0x20).str(path).getvalue()


def buy_items(list_id: int, items: list[tuple[int, int]]) -> bytes:
    w = PacketWriter().u8(0x1F).i32(list_id).i32(len(items))
    for item_id, qty in items:
        w.i32(item_id).i32(qty)
    return w.getvalue()


def sell_items(items: list[tuple[int, int, int]], list_id: int = 0) -> bytes:
    w = PacketWriter().u8(0x1E).i32(list_id).i32(len(items))
    for oid, item_id, qty in items:
        w.i32(oid).i32(item_id).i32(qty)
    return w.getvalue()


def drop_item(object_id: int, count: int, x: int, y: int, z: int) -> bytes:
    """RequestDropItem 0x12: d objectId, d count, d x, d y, d z (a point within 150 in 2D and 50 in z of the player)."""
    return PacketWriter().u8(0x12).i32(object_id).i32(count).i32(x).i32(y).i32(z).getvalue()


def destroy_item(object_id: int, count: int) -> bytes:
    return PacketWriter().u8(0x59).i32(object_id).i32(count).getvalue()


def auto_soulshot(item_id: int, enable: bool) -> bytes:
    return PacketWriter().u8(0xD0).u16(0x0005).i32(item_id).i32(int(enable)).getvalue()


def recipe_book_open(dwarven: bool = True) -> bytes:
    """RequestRecipeBookOpen 0xAC: d 0 — the dwarven book, otherwise common."""
    return PacketWriter().u8(0xAC).i32(0 if dwarven else 1).getvalue()


def recipe_make_self(recipe_id: int) -> bytes:
    """RequestRecipeItemMakeSelf 0xAF: d recipe list id (from RecipeBookItemList)."""
    return PacketWriter().u8(0xAF).i32(recipe_id).getvalue()


def crystallize_item(object_id: int, count: int = 1) -> bytes:
    """RequestCrystallizeItem 0x72: d objectId, d count (count < 1 — DEFAULT_PUNISH ban)."""
    if count < 1:
        raise ValueError("count < 1: the server punishes it")
    return PacketWriter().u8(0x72).i32(object_id).i32(count).getvalue()


def magic_skill_use(skill_id: int, ctrl: bool = False, shift: bool = False) -> bytes:
    return PacketWriter().u8(0x2F).i32(skill_id).i32(int(ctrl)).u8(int(shift)).getvalue()


def action_use(action_id: int, ctrl: bool = False, shift: bool = False) -> bytes:
    return PacketWriter().u8(0x45).i32(action_id).i32(int(ctrl)).u8(int(shift)).getvalue()


def sit_stand(stand: bool) -> bytes:
    """ChangeWaitType2: 1 — stand up, otherwise sit down."""
    return PacketWriter().u8(0x1D).i32(int(stand)).getvalue()


def request_quest_list() -> bytes:
    return bytes([0x63])


def request_skill_list() -> bytes:
    return bytes([0x3F])


def acquire_skill(skill_id: int, level: int, skill_type: int = 0) -> bytes:
    return PacketWriter().u8(0x6C).i32(skill_id).i32(level).i32(skill_type).getvalue()


def tutorial_link(cmd: str) -> bytes:
    return PacketWriter().u8(0x7B).str(cmd).getvalue()


def tutorial_question_mark(mark_id: int) -> bytes:
    return PacketWriter().u8(0x7D).i32(mark_id).getvalue()


def tutorial_client_event(event_id: int) -> bytes:
    return PacketWriter().u8(0x7E).i32(event_id).getvalue()


def dlg_answer(msg_id: int, answer: bool, requester_id: int = 0) -> bytes:
    return PacketWriter().u8(0xC5).i32(msg_id).i32(int(answer)).i32(requester_id).getvalue()


def social_action(action_id: int) -> bytes:
    """RequestSocialAction 0x1B: character emotion (2 — greeting, 3 — victory, ...)."""
    return PacketWriter().u8(0x1B).i32(action_id).getvalue()


def user_command(command_id: int) -> bytes:
    """BypassUserCmd 0xAA: 52 = /unstuck, 0 = /loc, etc."""
    return PacketWriter().u8(0xAA).i32(command_id).getvalue()


# =============================================================================
# Party (Mobius: RequestJoinParty, AskJoinParty, PartySmallWindow*, PartyMemberPosition)
# =============================================================================


def _read_member(r) -> PartyMember:
    """A party member in PartySmallWindowAll/Add/Update: objectId, name, CP, max CP, HP, max HP, MP, max MP, level,
    class (all i32, the name is a UTF-16 string)."""
    oid, name = r.i32(), r.str()
    cp, max_cp = r.i32(), r.i32()
    hp, max_hp, mp, max_mp = r.i32(), r.i32(), r.i32(), r.i32()
    level, class_id = r.i32(), r.i32()
    return PartyMember(oid, name, hp, max_hp, mp, max_mp, level, class_id, cp, max_cp)


@server_packet(0x39)
@dataclass
class AskJoinParty:
    requestor: str
    distribution: int

    @classmethod
    def parse(cls, r):
        return cls(r.str(), r.i32())


@server_packet(0x3A)
@dataclass
class JoinParty:
    response: int  # 1 — accepted

    @classmethod
    def parse(cls, r):
        return cls(r.i32())


@server_packet(0x4E)
@dataclass
class PartySmallWindowAll:
    leader_id: int
    distribution: int
    members: list[PartyMember]  # the recipient itself is not included

    @classmethod
    def parse(cls, r):
        leader, dist = r.i32(), r.i32()
        members = []
        for _ in range(r.i32()):
            members.append(_read_member(r))
            r.i32(); r.i32()  # 0, race
        return cls(leader, dist, members)


@server_packet(0x4F)
@dataclass
class PartySmallWindowAdd:
    leader_id: int
    distribution: int
    member: PartyMember

    @classmethod
    def parse(cls, r):
        leader, dist = r.i32(), r.i32()
        return cls(leader, dist, _read_member(r))  # two i32 follow it (0, 0) — not needed


@server_packet(0x51)
@dataclass
class PartySmallWindowDelete:
    object_id: int
    name: str

    @classmethod
    def parse(cls, r):
        return cls(r.i32(), r.str())


@server_packet(0x50)
@dataclass
class PartySmallWindowDeleteAll:
    @classmethod
    def parse(cls, r):
        return cls()


@server_packet(0x52)
@dataclass
class PartySmallWindowUpdate:
    member: PartyMember

    @classmethod
    def parse(cls, r):
        return cls(_read_member(r))


@server_packet(0xA7)
@dataclass
class PartyMemberPosition:
    positions: dict[int, tuple[int, int, int]]

    @classmethod
    def parse(cls, r):
        out = {}
        for _ in range(r.i32()):
            oid = r.i32()
            out[oid] = (r.i32(), r.i32(), r.i32())
        return cls(out)


PARTY_SPELLED_MAX = 64  # a character never has more icons than that; guards against garbage in the count


@server_packet(0xEE)
@dataclass
class PartySpelled:
    """Effects of a party member (Mobius PartySpelled.writeImpl): kind (0 — player, 1 — pet, 2 — servant), objectId, number of effects,
    then per effect: skillId i32, level i16, seconds left i32 (negative for indefinite ones). The server sends it to the whole
    party on every change of a member's effects and to all members when a new one joins (Party.addPartyMember ->
    updateEffectIcons); the player's toggles are not included here (EffectList.addIcon), debuffs are. A packet about a pet/servant
    reaches only its owner."""
    kind: int
    object_id: int
    effects: dict[int, tuple[int, int]]  # skillId -> (level, seconds left)

    @classmethod
    def parse(cls, r):
        kind, oid, n = r.i32(), r.i32(), r.i32()
        out = {}
        try:
            for _ in range(max(0, min(n, PARTY_SPELLED_MAX))):
                sid, lvl, secs = r.i32(), r.u16(), r.i32()
                out[sid] = (lvl, secs)
        except ValueError:  # truncated tail (PacketReader): keep what was read (a parse error tears the connection down)
            pass
        return cls(kind, oid, out)


def request_join_party(name: str, distribution: int = 0) -> bytes:
    """0 — FINDERS_KEEPERS (whoever picks it up keeps the loot)."""
    return PacketWriter().u8(0x29).str(name).i32(distribution).getvalue()


def answer_join_party(accept: bool) -> bytes:
    return PacketWriter().u8(0x2A).i32(int(accept)).getvalue()


def leave_party() -> bytes:
    return bytes([0x2B])


def oust_party_member(name: str) -> bytes:
    return PacketWriter().u8(0x2C).str(name).getvalue()


def change_party_leader(name: str) -> bytes:
    """RequestChangePartyLeader (Ex 0xD0:0x04, Mobius ExClientPackets): the party leader hands leadership to a member by name."""
    return PacketWriter().u8(0xD0).u16(0x0004).str(name).getvalue()


# =============================================================================
# Clan (Mobius: RequestJoinPledge, AskJoinPledge, JoinPledge, PledgeShow*, PledgeInfo)
# =============================================================================

from ...sysmsg import (SM_CLAN_CREATE_FAIL, SM_CLAN_CREATED, SM_CLAN_ENTERED,  # noqa: E402,F401
                       SM_CLAN_INVITE_FAIL, SM_CLAN_MEMBER_JOINED)


@server_packet(0x32)
@dataclass
class AskJoinPledge:
    requestor_id: int
    pledge_name: str
    pledge_type: int = 0
    sub_pledge_name: str | None = None

    @classmethod
    def parse(cls, r):
        # d requestorObjId; [S subPledge — when the type has a sub-pledge]; [d pledgeType — when it is not 0];
        # S pledgeName. For the main clan (pledgeType 0) exactly d + S arrives.
        oid = r.i32()
        first = r.str()
        if r.remaining < 2:
            return cls(oid, first)
        save = r.pos
        if r.remaining >= 6:
            try:  # [S sub][d type][S name]
                ptype = r.i32()
                name = r.str()
                if r.remaining == 0:
                    return cls(oid, name, ptype, first)
            except ValueError:
                pass
            r.pos = save
        return cls(oid, r.str(), 0, first)  # [S sub][S name] with pledgeType 0


@server_packet(0x33)
@dataclass
class JoinPledge:
    clan_id: int

    @classmethod
    def parse(cls, r):
        return cls(r.i32())


@server_packet(0x53)
@dataclass
class PledgeShowMemberListAll:
    clan_id: int
    pledge_type: int
    name: str
    leader_name: str
    level: int
    reputation: int
    ally_id: int
    ally_name: str
    members: list[ClanMemberInfo]

    @classmethod
    def parse(cls, r):
        r.i32()  # mainOrSubpledge
        clan_id, ptype = r.i32(), r.i32()
        name, leader = r.str(), r.str()
        r.i32()  # crest
        level = r.i32()
        r.i32(); r.i32(); r.i32()  # castle, hideout, rank
        rep = r.i32()
        r.i32(); r.i32()
        ally_id, ally_name = r.i32(), r.str()
        r.i32(); r.i32()  # ally crest, at war
        members = []
        for _ in range(r.i32()):
            m_name, m_level, m_class = r.str(), r.i32(), r.i32()
            r.i32(); r.i32()  # sex, race
            oid = r.i32()
            r.i32()  # sponsor
            members.append(ClanMemberInfo(m_name, m_level, m_class, oid, ptype))
        return cls(clan_id, ptype, name, leader, level, rep, ally_id, ally_name, members)


@server_packet(0x54)
@dataclass
class PledgeShowMemberListUpdate:
    member: ClanMemberInfo

    @classmethod
    def parse(cls, r):
        name, level, class_id = r.str(), r.i32(), r.i32()
        r.i32(); r.i32()  # sex, race
        oid, ptype = r.i32(), r.i32()
        return cls(ClanMemberInfo(name, level, class_id, oid, ptype))


@server_packet(0x55)
@dataclass
class PledgeShowMemberListAdd:
    member: ClanMemberInfo

    @classmethod
    def parse(cls, r):
        name, level, class_id = r.str(), r.i32(), r.i32()
        r.i32(); r.i32()  # 0, 1
        oid, ptype = r.i32(), r.i32()
        return cls(ClanMemberInfo(name, level, class_id, oid, ptype))


@server_packet(0x56)
@dataclass
class PledgeShowMemberListDelete:
    name: str

    @classmethod
    def parse(cls, r):
        return cls(r.str())


@server_packet(0x82)
@dataclass
class PledgeShowMemberListDeleteAll:
    @classmethod
    def parse(cls, r):
        return cls()


@server_packet(0x83)
@dataclass
class PledgeInfo:
    clan_id: int
    name: str
    ally_name: str

    @classmethod
    def parse(cls, r):
        return cls(r.i32(), r.str(), r.str())


@server_packet(0x88)
@dataclass
class PledgeShowInfoUpdate:
    clan_id: int
    level: int
    reputation: int
    ally_id: int
    ally_name: str

    @classmethod
    def parse(cls, r):
        clan_id = r.i32()
        r.i32()  # crest
        level = r.i32()
        r.i32(); r.i32(); r.i32()  # castle, hideout, rank
        rep = r.i32()
        r.i32(); r.i32()
        ally_id, ally_name = r.i32(), r.str()
        return cls(clan_id, level, rep, ally_id, ally_name)


@server_packet(0xCD)
@dataclass
class PledgeStatusChanged:
    leader_id: int
    clan_id: int
    ally_id: int

    @classmethod
    def parse(cls, r):
        leader, clan_id = r.i32(), r.i32()
        r.i32()  # crest
        return cls(leader, clan_id, r.i32())


def request_join_pledge(target_oid: int, pledge_type: int = 0) -> bytes:
    """RequestJoinPledge 0x24: the target is looked up by objectId (World.getPlayer) — no targeting, no distance check."""
    return PacketWriter().u8(0x24).i32(target_oid).i32(pledge_type).getvalue()


def answer_join_pledge(accept: bool) -> bytes:
    return PacketWriter().u8(0x25).i32(int(accept)).getvalue()


def withdraw_pledge() -> bytes:
    return bytes([0x26])


def request_pledge_member_list() -> bytes:
    return bytes([0x3C])


def request_pledge_info(clan_id: int) -> bytes:
    return PacketWriter().u8(0x66).i32(clan_id).getvalue()
