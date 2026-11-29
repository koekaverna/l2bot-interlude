"""Connection to the game server: from connecting to the world and beyond.

Until entering the world, packets are read one by one (handshake, character select).
After EnterWorld a background reader starts: it updates the world model,
answers housekeeping packets on its own and wakes waiters via wait_for.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from ...eventlog import NULL_LOG, EventLog
from ...events import Events
from ...world import World
from ..crypto.game import GameCrypt, full_key
from ..framing import make_frame, read_frame
from ..login.client import SessionKey
from . import packets as p
from .to_events import to_event


ACTION_INTERVAL = 0.25


class GameError(Exception):
    pass


class GameClient:
    def __init__(self, host: str, port: int, account: str, session_key: SessionKey,
                 log: EventLog = NULL_LOG) -> None:
        self.host, self.port = host, port
        self.account = account
        self.session_key = session_key
        self.log = log
        self.crypt = GameCrypt()
        self.world = World()
        self.events = Events(log)  # world events for logic (l2/events.py)
        self.chars: list[p.CharSlot] = []
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._read_task: asyncio.Task | None = None
        self._waiters: list[tuple[Callable[[Any], bool], asyncio.Future]] = []
        self._listeners: list[Callable[[Any], None]] = []
        self.closed = asyncio.Event()
        self._last_action = 0.0

    # --- transport ------------------------------------------------------------

    async def send(self, packet: bytes) -> None:
        self.log.packet("out", "game", packet)
        self._writer.write(make_frame(self.crypt.encrypt(packet)))
        await self._writer.drain()

    async def send_action(self, packet: bytes) -> None:
        """A player action (Action, AttackRequest, skill, ...).

        The Mobius flood protector (FloodProtectorPlayerActionInterval, by default 1 tick = 100 ms)
        silently drops a second action within the same tick. We keep the gap with margin.
        """
        loop = asyncio.get_running_loop()
        wait = self._last_action + ACTION_INTERVAL - loop.time()
        if wait > 0:
            await asyncio.sleep(wait)
        self._last_action = loop.time()
        await self.send(packet)

    async def _recv_raw(self):
        data = self.crypt.decrypt(await read_frame(self._reader))
        self.log.packet("in", "game", data)
        return p.parse_server_packet(data)

    async def _expect(self, *types, timeout: float = 15.0):
        """Until entering the world: read packets, skipping unrelated ones, until the expected one arrives."""
        async def loop():
            while True:
                pkt = await self._recv_raw()
                if isinstance(pkt, p.AuthLoginFail):
                    raise GameError(f"the game server refused entry: reason={pkt.reason}")
                if isinstance(pkt, p.CharCreateFail) and p.CharCreateFail not in types:
                    raise GameError(f"character not created: {pkt.reason_name}")
                if isinstance(pkt, types):
                    return pkt
        return await asyncio.wait_for(loop(), timeout)

    # --- entering the world ---------------------------------------------------

    async def connect(self) -> list[p.CharSlot]:
        self._reader, self._writer = await asyncio.wait_for(asyncio.open_connection(self.host, self.port), 15)
        self.log.event("game_connect", host=self.host, port=self.port)
        await self.send(p.protocol_version())
        key = await self._expect(p.KeyPacket)
        if not key.protocol_ok:
            raise GameError(f"the server did not accept protocol {p.PROTOCOL_VERSION}")
        if key.encryption:
            self.crypt.set_key(full_key(key.key))
        k = self.session_key
        await self.send(p.auth_login(self.account, k.login_ok1, k.login_ok2, k.play_ok1, k.play_ok2))
        info = await self._expect(p.CharSelectionInfo)
        self.chars = info.chars
        self.log.event("game_chars", chars=[{"slot": c.slot, "name": c.name, "level": c.level,
                                             "class_id": c.class_id} for c in self.chars])
        return self.chars

    async def create_character(self, name: str, race: int, female: bool, class_id: int) -> list[p.CharSlot]:
        await self.send(p.new_character())
        await self.send(p.character_create(name, race, female, class_id))
        # Mobius sends the updated CharSelectionInfo before CharCreateOk; we do not rely on the order.
        info = None
        while True:
            res = await self._expect(p.CharCreateOk, p.CharCreateFail, p.CharSelectionInfo)
            if isinstance(res, p.CharCreateFail):
                raise GameError(f"character not created {name!r}: {res.reason_name}")
            if isinstance(res, p.CharSelectionInfo):
                info = res
            else:
                break
        if info is None:
            info = await self._expect(p.CharSelectionInfo)
        self.chars = info.chars
        self.log.event("char_created", name=name, race=race, class_id=class_id)
        return self.chars

    async def enter_world(self, slot: int) -> p.CharSelected:
        await self.send(p.character_select(slot))
        selected = await self._expect(p.CharSelected)
        self.log.event("char_selected", name=selected.name, object_id=selected.object_id, level=selected.level,
                       pos=[selected.x, selected.y, selected.z])
        await self.send(p.enter_world())
        self._read_task = asyncio.create_task(self._read_loop())
        await self.wait_for(lambda x: isinstance(x, p.UserInfo), timeout=20)
        me = self.world.me
        self.log.event("enter_world", name=me.name, level=me.level, exp=me.exp, hp=me.hp, max_hp=me.max_hp,
                       pos=list(me.pos()))
        return selected

    # --- in the world ---------------------------------------------------------

    async def _read_loop(self) -> None:
        reason = "server_close"
        try:
            while True:
                pkt = await self._recv_raw()
                self.world.apply(pkt)
                await self._auto_reply(pkt)
                try:
                    ev = to_event(pkt)
                except Exception as e:  # noqa: BLE001 — a translation error must not tear the connection down
                    self.log.event("listener_error", error=repr(e), where="to_event", packet=type(pkt).__name__)
                    ev = None
                if ev is not None:
                    self.events.emit(ev)
                for fn in list(self._listeners):
                    try:
                        fn(pkt)
                    except Exception as e:  # a listener must not take the connection down
                        self.log.event("listener_error", error=repr(e))
                for pred, fut in list(self._waiters):
                    if not fut.done() and pred(pkt):
                        fut.set_result(pkt)
                if isinstance(pkt, (p.ServerClose, p.LeaveWorld)):
                    self.log.event("server_close", packet=type(pkt).__name__)
                    break
        except (asyncio.IncompleteReadError, ConnectionError, OSError) as e:
            self.log.event("disconnect", error=repr(e))
            reason = repr(e)
        finally:
            self.closed.set()
            self.events.close(reason)
            for _, fut in self._waiters:
                if not fut.done():
                    fut.set_exception(GameError("connection closed"))

    async def _auto_reply(self, pkt) -> None:
        if isinstance(pkt, p.NetPing):
            await self.send(p.net_ping_reply(pkt.ping_id))
        elif isinstance(pkt, p.TeleportToLocation) and self.world.me and pkt.object_id == self.world.me.object_id:
            # After a teleport (including a resurrection in town) the server waits for Appearing.
            await self.send(p.appearing())

    def on_packet(self, fn: Callable[[Any], None]) -> None:
        self._listeners.append(fn)

    def off_packet(self, fn: Callable[[Any], None]) -> None:
        if fn in self._listeners:
            self._listeners.remove(fn)

    async def wait_for(self, pred: Callable[[Any], bool], timeout: float | None = None):
        if self.closed.is_set():
            raise GameError("connection closed")
        fut = asyncio.get_running_loop().create_future()
        item = (pred, fut)
        self._waiters.append(item)
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            self._waiters.remove(item)

    async def close(self) -> None:
        if self._writer is None:
            return
        if not self.closed.is_set():
            try:
                await self.send(p.logout())
                await asyncio.wait_for(self.closed.wait(), 3)
            except (asyncio.TimeoutError, ConnectionError, OSError):
                pass
        if self._read_task is not None:
            self._read_task.cancel()
        self._writer.close()
        try:
            await self._writer.wait_closed()
        except (ConnectionError, OSError):
            pass
