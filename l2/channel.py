"""Command channel for bot logic: body commands and event parsing (packets — l2/protocol/game/mpcc.py).

A separate SDK module rather than body.cc in l2/actions.py: logic code imports it on hot reload, and the new file is loaded from disk
into the already running process — no restart needed. Sending goes through body.raw (inside the SDK); the server's channel packets arrive as E.RawPacket.
"""

from __future__ import annotations

from .protocol.game import mpcc as M
from .protocol.game import packets as p


async def invite(body, name: str) -> None:
    """Invite the party of player `name` into the channel (the invitation goes to its leader). Server refusal — SystemMsg (no rights: clan level 5+ / 8871 / 391)."""
    await body.raw.send(M.ask_join(name))


async def answer(body, accept: bool) -> None:
    """Answer an invitation (event_kind(ev) == 'ask')."""
    await body.raw.send(M.answer_join(accept))


async def leave(body, leader: bool) -> None:
    """Leave the channel: the channel leader disbands it (/channeldelete), a party leader leaves with its own party (/channelleave)."""
    await body.raw.send(p.user_command(M.CMD_DELETE if leader else M.CMD_LEAVE))


def event_kind(ev) -> tuple[str, str] | None:
    """A channel E.RawPacket -> ('ask', channel leader's name) | ('open', '') | ('close', ''); anything else — None."""
    op = getattr(ev, "opcode", None)
    if op == M.OP_ASK:
        return "ask", M.asker(getattr(ev, "body", b""))
    if op == M.OP_OPEN:
        return "open", ""
    if op == M.OP_CLOSE:
        return "close", ""
    return None
