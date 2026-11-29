"""Interlude login-server packets.

Source: loginserver/network/serverpackets/*.java and clientpackets/*.java in Mobius,
client packet numbers: loginserver/network/LoginClientPackets.java.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..buffer import PacketReader, PacketWriter

PROTOCOL_REVISION = 0xC621

LOGIN_FAIL_REASONS = {
    0x00: "NO_MESSAGE",
    0x01: "SYSTEM_ERROR_LOGIN_LATER",
    0x02: "USER_OR_PASS_WRONG",
    0x04: "ACCESS_FAILED_TRY_AGAIN_LATER",
    0x05: "ACCOUNT_INFO_INCORRECT_CONTACT_SUPPORT",
    0x06: "NOT_AUTHED",
    0x07: "ACCOUNT_IN_USE",
    0x0C: "UNDER_18_YEARS_KR",
    0x0F: "SERVER_OVERLOADED",
    0x10: "SERVER_MAINTENANCE",
    0x11: "TEMP_PASS_EXPIRED",
    0x12: "GAME_TIME_EXPIRED",
    0x13: "NO_TIME_LEFT",
    0x14: "SYSTEM_ERROR",
    0x15: "ACCESS_FAILED",
    0x16: "RESTRICTED_IP",
    0x23: "DUAL_BOX",
    0x24: "INACTIVE",
}


# --- server -> client -------------------------------------------------------


@dataclass
class Init:
    OPCODE = 0x00
    session_id: int
    protocol: int
    scrambled_modulus: bytes
    gg_data: bytes
    blowfish_key: bytes

    @classmethod
    def parse(cls, r: PacketReader) -> Init:
        return cls(
            session_id=r.i32(),
            protocol=r.i32(),
            scrambled_modulus=r.bytes(128),
            gg_data=r.bytes(16),
            blowfish_key=r.bytes(16),
        )


@dataclass
class LoginFail:
    OPCODE = 0x01
    reason: int

    @classmethod
    def parse(cls, r: PacketReader) -> LoginFail:
        return cls(reason=r.u8())

    @property
    def reason_name(self) -> str:
        return LOGIN_FAIL_REASONS.get(self.reason, f"0x{self.reason:02x}")


@dataclass
class AccountKicked:
    OPCODE = 0x02
    reason: int

    @classmethod
    def parse(cls, r: PacketReader) -> AccountKicked:
        return cls(reason=r.i32())


@dataclass
class LoginOk:
    OPCODE = 0x03
    login_ok1: int
    login_ok2: int

    @classmethod
    def parse(cls, r: PacketReader) -> LoginOk:
        return cls(login_ok1=r.i32(), login_ok2=r.i32())


@dataclass
class ServerInfo:
    server_id: int
    ip: str
    port: int
    age_limit: int
    pvp: bool
    current_players: int
    max_players: int
    up: bool
    server_type: int
    brackets: bool


@dataclass
class ServerList:
    OPCODE = 0x04
    last_server: int
    servers: list[ServerInfo] = field(default_factory=list)

    @classmethod
    def parse(cls, r: PacketReader) -> ServerList:
        count = r.u8()
        last = r.u8()
        servers = []
        for _ in range(count):
            servers.append(
                ServerInfo(
                    server_id=r.u8(),
                    ip=".".join(str(b) for b in r.bytes(4)),
                    port=r.i32(),
                    age_limit=r.u8(),
                    pvp=bool(r.u8()),
                    current_players=r.u16(),
                    max_players=r.u16(),
                    up=bool(r.u8()),
                    server_type=r.i32(),
                    brackets=bool(r.u8()),
                )
            )
        return cls(last_server=last, servers=servers)


@dataclass
class PlayFail:
    OPCODE = 0x06
    reason: int

    @classmethod
    def parse(cls, r: PacketReader) -> PlayFail:
        return cls(reason=r.u8())

    @property
    def reason_name(self) -> str:
        return LOGIN_FAIL_REASONS.get(self.reason, f"0x{self.reason:02x}")


@dataclass
class PlayOk:
    OPCODE = 0x07
    play_ok1: int
    play_ok2: int

    @classmethod
    def parse(cls, r: PacketReader) -> PlayOk:
        return cls(play_ok1=r.i32(), play_ok2=r.i32())


@dataclass
class GGAuth:
    OPCODE = 0x0B
    response: int

    @classmethod
    def parse(cls, r: PacketReader) -> GGAuth:
        return cls(response=r.i32())


SERVER_PACKETS = {p.OPCODE: p for p in (Init, LoginFail, AccountKicked, LoginOk, ServerList, PlayFail, PlayOk, GGAuth)}


@dataclass
class Unknown:
    opcode: int
    body: bytes


def parse_server_packet(data: bytes):
    r = PacketReader(data, 1)
    cls = SERVER_PACKETS.get(data[0])
    if cls is None:
        return Unknown(opcode=data[0], body=data[1:])
    return cls.parse(r)


# --- client -> server -------------------------------------------------------


def request_auth_login(rsa_block: bytes) -> bytes:
    # 0x00. The server treats anything with >= 256 bytes after the opcode as the new format,
    # so we send exactly one 128-byte block.
    return PacketWriter().u8(0x00).bytes(rsa_block).getvalue()


def request_server_login(login_ok1: int, login_ok2: int, server_id: int) -> bytes:
    return PacketWriter().u8(0x02).i32(login_ok1).i32(login_ok2).u8(server_id).getvalue()


def request_server_list(login_ok1: int, login_ok2: int) -> bytes:
    return PacketWriter().u8(0x05).i32(login_ok1).i32(login_ok2).getvalue()


def auth_game_guard(session_id: int) -> bytes:
    # 0x07: session id from Init + 4 GameGuard data words (the server does not check them).
    return PacketWriter().u8(0x07).i32(session_id).i32(0).i32(0).i32(0).i32(0).getvalue()
