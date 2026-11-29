"""Minimal entry: login -> game server -> character in the world.

    client = await connect(Account("127.0.0.1", 2106, "user", "pass", "CharName"))
    body = Body(client)
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .eventlog import NULL_LOG, EventLog
from .protocol.game.client import GameClient
from .protocol.login.client import login


@dataclass
class Account:
    login_host: str
    login_port: int
    user: str
    password: str
    char_name: str
    race: int = 0
    class_id: int = 0  # starting class when creating the character
    female: bool = False
    server_id: int | None = None


def _load_dotenv(path: str = ".env") -> None:
    f = Path(path)
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            k, sep, v = line.partition("=")
            if sep and not line.lstrip().startswith("#"):
                os.environ.setdefault(k.strip(), v.strip())


def account_from_env(**kw) -> Account:
    """Account from .env / environment variables: L2_LOGIN_HOST, L2_LOGIN_PORT, L2_USER, L2_PASSWORD, L2_CHAR."""
    _load_dotenv()
    e = os.environ
    return Account(e.get("L2_LOGIN_HOST", "127.0.0.1"), int(e.get("L2_LOGIN_PORT", "2106")),
                   e["L2_USER"], e["L2_PASSWORD"], e.get("L2_CHAR") or e["L2_USER"], **kw)


async def connect(account: Account, log: EventLog = NULL_LOG) -> GameClient:
    """Enter the world; if a character with that name does not exist, create it."""
    res = await login(account.login_host, account.login_port, account.user, account.password,
                      server_id=account.server_id, log=log)
    client = GameClient(res.server.ip, res.server.port, account.user, res.session_key, log=log)
    chars = await client.connect()
    slot = next((c for c in chars if c.name.lower() == account.char_name.lower()), None)
    if slot is None:
        chars = await client.create_character(account.char_name, account.race, account.female, account.class_id)
        slot = next(c for c in chars if c.name.lower() == account.char_name.lower())
    await client.enter_world(slot.slot)
    return client
