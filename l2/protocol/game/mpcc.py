"""Command channel (Command Channel, MPCC), Interlude per the public Mobius CT_0_Interlude.

A new module rather than a patch to packets.py: the channel's server packets are not registered here — they reach the logic as
E.RawPacket(opcode=0xFE00 | ex, body) (to_events._unknown), so the channel code can be hot-reloaded without a restart.

Client -> server (ExClientPackets.java, 0xD0 + u16):
  0x0D RequestExAskJoinMPCC    S player name: the invitation goes to its party leader
  0x0E RequestExAcceptJoinMPCC d 1 — accept, 0 — decline (answer to ExAskJoinMPCC)
  0x0F RequestExOustFromMPCC   S name of a party leader — oust that party
  BypassUserCmd 0xAA (packets.user_command): 93 /channeldelete (channel leader), 96 /channelleave (party leader)

Server -> client (ServerPackets.java, 0xFE + u16):
  0x25 ExOpenMPCC   (empty) — my party is in the channel
  0x26 ExCloseMPCC  (empty) — the channel is closed / the party left
  0x27 ExAskJoinMPCC S channel leader's name — invited into the channel (answer — accept_join)
  0x4A ExMPCCShowPartyMemberInfo — the channel's party roster (not parsed)

Who may invite (RequestExAskJoinMPCC.askJoinMPCC): a party leader who is also the leader of a level 5+ clan, or holding item 8871 Strategy Guide,
or a Baron+ with the skill 391 Clan Imperium; otherwise the sysmsg «COMMAND_CHANNELS_CAN_ONLY_BE_FORMED_BY_A_PARTY_LEADER...». Only the leader
of another party can be invited (or a player in a party — the invitation goes to its leader); the channel is created on the first acceptance (RequestExAcceptJoinMPCC).
Raid loot (Attackable.reduceCurrentHp, ItemManager.createItem): a channel with >= RaidLootRightsCCSize members (Player.ini, default 45),
the first to hit the raid boss, gains the rights: the drop owner is the channel leader for RaidLootRightsInterval (900 s); members of the channel
may pick it up (Player.isInLooterParty). DropProtection 15 s (party with the most damage, Npc.dropItem) also works inside the channel.
"""

from __future__ import annotations

from ..buffer import PacketReader, PacketWriter

OP_OPEN, OP_CLOSE, OP_ASK = 0xFE25, 0xFE26, 0xFE27
CMD_DELETE, CMD_LEAVE = 93, 96


def ask_join(name: str) -> bytes:
    return PacketWriter().u8(0xD0).u16(0x0D).str(name).getvalue()


def answer_join(accept: bool) -> bytes:
    return PacketWriter().u8(0xD0).u16(0x0E).i32(int(accept)).getvalue()


def oust(name: str) -> bytes:
    return PacketWriter().u8(0xD0).u16(0x0F).str(name).getvalue()


def asker(body: bytes) -> str:
    """Channel leader's name from ExAskJoinMPCC; '' if it can't be parsed."""
    try:
        return PacketReader(body).str()
    except (ValueError, IndexError):
        return ""
