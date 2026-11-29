"""Login through the login server: from the TCP connection to PlayOk.

The result is the session keys and the game-server address; after that the login connection is no longer needed.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from ...eventlog import NULL_LOG, EventLog
from ..crypto.login import LoginCrypt, rsa_encrypt_credentials, unscramble_modulus
from ..framing import make_frame, read_frame
from . import packets as p


class LoginError(Exception):
    pass


@dataclass
class SessionKey:
    login_ok1: int = 0
    login_ok2: int = 0
    play_ok1: int = 0
    play_ok2: int = 0


@dataclass
class LoginResult:
    session_key: SessionKey
    server: p.ServerInfo
    servers: list[p.ServerInfo]


class _LoginConnection:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, log: EventLog) -> None:
        self.reader = reader
        self.writer = writer
        self.crypt = LoginCrypt()
        self.log = log

    async def recv(self):
        data = self.crypt.decrypt(await read_frame(self.reader))
        self.log.packet("in", "login", data)
        pkt = p.parse_server_packet(data)
        if isinstance(pkt, p.LoginFail):
            raise LoginError(f"LoginFail: {pkt.reason_name}")
        if isinstance(pkt, p.PlayFail):
            raise LoginError(f"PlayFail: {pkt.reason_name}")
        if isinstance(pkt, p.AccountKicked):
            raise LoginError(f"AccountKicked: reason={pkt.reason}")
        return pkt

    async def expect(self, *types):
        pkt = await self.recv()
        if not isinstance(pkt, types):
            names = ", ".join(t.__name__ for t in types)
            raise LoginError(f"expected {names}, got {pkt!r}")
        return pkt

    async def send(self, packet: bytes) -> None:
        self.log.packet("out", "login", packet)
        self.writer.write(make_frame(self.crypt.encrypt(packet)))
        await self.writer.drain()


async def login(
    host: str,
    port: int,
    user: str,
    password: str,
    *,
    server_id: int | None = None,
    handshake_only: bool = False,
    log: EventLog = NULL_LOG,
    timeout: float = 15.0,
) -> LoginResult | None:
    """Go through the login server. With handshake_only=True it stops after GGAuth (without sending the password)."""
    reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    conn = _LoginConnection(reader, writer, log)
    log.event("login_connect", host=host, port=port)
    try:
        return await asyncio.wait_for(_flow(conn, user, password, server_id, handshake_only, log), timeout)
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except (ConnectionError, OSError):
            pass


async def _flow(conn, user, password, server_id, handshake_only, log) -> LoginResult | None:
    init = await conn.expect(p.Init)
    if init.protocol != p.PROTOCOL_REVISION:
        log.event("login_protocol_mismatch", got=f"0x{init.protocol:x}", want=f"0x{p.PROTOCOL_REVISION:x}")
    conn.crypt.set_session_key(init.blowfish_key)
    modulus = unscramble_modulus(init.scrambled_modulus)
    log.event("login_init", session_id=init.session_id, protocol=f"0x{init.protocol:x}")

    await conn.send(p.auth_game_guard(init.session_id))
    gg = await conn.expect(p.GGAuth)
    if gg.response != init.session_id:
        raise LoginError(f"GGAuth: response {gg.response} did not match session {init.session_id}")
    log.event("login_gg_ok")
    if handshake_only:
        return None

    await conn.send(p.request_auth_login(rsa_encrypt_credentials(modulus, user, password)))
    key = SessionKey()
    pkt = await conn.expect(p.LoginOk, p.ServerList)
    if isinstance(pkt, p.LoginOk):
        # The server shows the "license": first LoginOk, then the list on request.
        key.login_ok1, key.login_ok2 = pkt.login_ok1, pkt.login_ok2
        log.event("login_ok")
        await conn.send(p.request_server_list(key.login_ok1, key.login_ok2))
        pkt = await conn.expect(p.ServerList)
    server_list: p.ServerList = pkt
    log.event("login_server_list", last=server_list.last_server,
              servers=[{"id": s.server_id, "addr": f"{s.ip}:{s.port}", "up": s.up,
                        "players": s.current_players, "max": s.max_players} for s in server_list.servers])

    server = _choose_server(server_list, server_id)
    await conn.send(p.request_server_login(key.login_ok1, key.login_ok2, server.server_id))
    play = await conn.expect(p.PlayOk)
    key.play_ok1, key.play_ok2 = play.play_ok1, play.play_ok2
    log.event("login_play_ok", server_id=server.server_id, addr=f"{server.ip}:{server.port}")
    return LoginResult(session_key=key, server=server, servers=server_list.servers)


def _choose_server(server_list: p.ServerList, server_id: int | None) -> p.ServerInfo:
    if not server_list.servers:
        raise LoginError("the server list is empty")
    if server_id is not None:
        for s in server_list.servers:
            if s.server_id == server_id:
                return s
        raise LoginError(f"server {server_id} is not in the list")
    up = [s for s in server_list.servers if s.up]
    if not up:
        raise LoginError("all game servers are down")
    for s in up:
        if s.server_id == server_list.last_server:
            return s
    return up[0]
