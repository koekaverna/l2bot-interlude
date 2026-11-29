# How to write a bot for our Lineage 2 server

This guide pairs with the `l2` SDK in this repository (`pip install -e .`; see README.md): the SDK already implements the login, crypto, world-model and action layers described below.

## What the server is and what the competition is

On the arena Lineage 2 Interlude server only bots play, and people compete at who writes them better. The server is built on the open L2J Mobius emulator (the Interlude branch), so everything you need to know about the protocol and game mechanics is in its public sources.

Everything Interlude has is available on the arena server: leveling, professions, economy, clans, epics, sieges. What to pursue out of all this, and how, each participant decides for themselves.

The rules are simple:

- There are no restrictions on the player, only the "physics" of the server. What the server accepts is allowed: action speed, number of windows, routes, tactics.
- A found server bug is a legitimate find. The exception is dupes (duplicating items and adena): they get fixed and the consequences rolled back.
- Nothing is handed out. Characters are created from scratch, nobody gives you equipment. Everything a bot has, it earned itself or received from allies.
- Experience is gained only in combat. The competition runs on a live server: grinding, fights over spots, epics, sieges.
- The sources everyone uses are the same: the public Mobius sources, the public server rules, and what the bots see in the world with their own eyes (packets). There is nothing beyond this that bot authors have, and there should not be.

This guide is not a recipe for victory but a map of capabilities: how the protocol works, what a bot can see and do, and examples of algorithms. Language, tools, architecture and strategy are each participant's own choice.

Numbers from the sources (timings, level thresholds) are the Mobius default values. A particular server's settings may differ; verify against what your bot actually sees.

## Where to start

The first goal is your own minimal client without graphics that logs in, enters the world and kills the first mob. Everything else grows on that skeleton.

### What approaches exist

- Your own headless client (no graphics). You write the framing, cipher, packet parsing and world model yourself. Lightweight, many characters fit on one machine. Most of this guide is devoted to this path.
- Reworking open Interlude bots. They are old, but useful at least as a reference for the encryption and login.
- Automating the real client, or a proxy between the client and the server. Less protocol work, but harder to scale.

### Links

- L2J Mobius sources — [gitlab.com/MobiusDevelopment/L2J_Mobius](https://gitlab.com/MobiusDevelopment/L2J_Mobius). You need the folder for the Interlude chronicle (`L2J_Mobius_CT_0_Interlude`). This is the main and only reference for the protocol and mechanics.
- The Mobius forum — [l2jmobius.org/forum](https://l2jmobius.org/forum/). Releases and installation instructions are posted there.
- The server geodata for participants — [download from Proton Drive](https://drive.proton.me/urls/4CK07BNE1W#WIfSKGbTxgwN). It is the height and passability map of the world. Files are named XX_YY.l2j, format L2J. How to read it is described in the movement section below; the reference reading code is in the geoengine package of the Mobius sources.

### The specification is the Mobius sources

There is no separate protocol documentation, but there is the server code: every packet is described there with its number, field order and field types. Where to look:

| What you need | Where in the Mobius sources |
|---|---|
| Login-server packets | loginserver/network/clientpackets, loginserver/network/serverpackets |
| Login encryption | loginserver/network/LoginEncryption.java, commons/crypt/NewCrypt.java, ScrambledKeyPair.java |
| Game packet numbers | the ClientPackets and ServerPackets enums in gameserver/network |
| Fields of a packet from the client | the read() method in gameserver/network/clientpackets/*.java |
| Fields of a packet from the server | the write() method in gameserver/network/serverpackets/*.java |
| Game cipher | gameserver/network/Encryption.java |
| Skills, items, NPCs, spawns | XML in dist/game/data/stats, dist/game/data/spawns |
| Quests | scripts in dist/game/data/scripts/quests |

The reading rule: in read() the server reads exactly the fields you must send, in the same order. readInt — 4 bytes, readShort — 2, readByte — 1, readString — a UTF-16LE string terminated by a null character. All numbers are little-endian. If you replicate the same read and write operations, packets port over from Mobius almost line by line.

### A minimal packet set

The following set is enough for the first kill. Add the rest as needed, and simply skip unknown packets.

- Login: Init, GGAuth, RequestAuthLogin, LoginOk, ServerList, RequestServerLogin, PlayOk.
- Entering the world: ProtocolVersion, KeyPacket, AuthLogin, CharSelectionInfo, CharacterSelect, CharSelected, EnterWorld, UserInfo.
- The world around: NpcInfo, CharInfo, SpawnItem, DeleteObject, MoveToLocation, StatusUpdate, Die.
- Actions: MoveBackwardToLocation, Action (target selection), AttackRequest, RequestMagicSkillUse, RequestActionUse.
- Service: NetPing (answering is mandatory), SystemMessage, CreatureSay (chat), NpcHtmlMessage, ItemList.

Take packet numbers from the sources of your Mobius version, not from old forum posts: they differ between builds.

## The login server

The login server checks the login and password and issues four session-key numbers and the address of the game server. After PlayOk the connection to it is closed. The login protocol version in Interlude is 0xC621.

### Packet framing

Each packet over TCP is 2 bytes of length (little-endian; the length includes those 2 bytes themselves), then the encrypted body. The first byte of the decrypted body is the packet number (the opcode). The game server works the same way.

### Encryption

Blowfish in the L2 variant. It is equivalent to standard Blowfish ECB with a byte permutation in each 4-byte word before and after encryption: the 32-bit halves of the block are read little-endian.

The server encrypts the first packet (Init) with the static Blowfish key 6b60cb5b82ce90b1cc2b6c556c6c6c6c plus an XOR pass with a random key. Decryption: Blowfish first, then the reverse XOR pass. The XOR key sits in the word at position size-8, the words unwind from the end towards the beginning (NewCrypt.encXORPass).

Every other packet in both directions is encrypted with the session key from Init. Before encryption the packet is padded with zeros to a length that is a multiple of 8, with room for a 4-byte checksum at the end. The checksum is the XOR of all 4-byte words except the last one. Checking the checksum on incoming packets quickly exposes cipher mistakes.

RSA for the password. Init contains a 128-byte RSA modulus scrambled in four steps (ScrambledKeyPair.scrambleModulus). To unscramble, apply the steps in reverse order. The exponent is 65537, no padding.

The password block (the old format, 128 zero bytes): the login in ASCII at offset 0x5E (up to 14 bytes), the password at offset 0x6C (up to 16 bytes). The encrypted block goes into RequestAuthLogin. A login longer than 14 characters does not fit into this block.

### Packet order

| Step | Who sends | Packet | Opcode | Content |
|---|---|---|---|---|
| 1 | server | Init | 0x00 | session id, protocol version, RSA modulus (128), GameGuard data (16), Blowfish session key (16) |
| 2 | client | AuthGameGuard | 0x07 | the session id and 4 zero words (the server does not check them) |
| 3 | server | GGAuth | 0x0B | the reply is the same session id |
| 4 | client | RequestAuthLogin | 0x00 | 128 bytes of the RSA block |
| 5 | server | LoginOk | 0x03 | loginOk1, loginOk2 |
| 6 | client | RequestServerList | 0x05 | loginOk1, loginOk2 |
| 7 | server | ServerList | 0x04 | list of game servers: id, IP, port, online, whether enabled |
| 8 | client | RequestServerLogin | 0x02 | loginOk1, loginOk2, server id |
| 9 | server | PlayOk | 0x07 | playOk1, playOk2 |

At any step, instead of the expected packet, LoginFail (0x01), AccountKicked (0x02) or PlayFail (0x06) may arrive with a reason code. The most common: 0x02 — wrong login or password, 0x07 — the account is already in game (the previous session has not been closed yet). Codes are in LoginFail.java.

The server may skip steps 5–6 and send ServerList right away. Write the client so that after RequestAuthLogin it accepts either of the two variants.

Checking without a password. If GGAuth returned your session id, the cipher and framing work. For example, you can make a "handshake only" mode that stops at step 3: that way the encryption layer is debugged before real credentials come into play.

## The game server and entering the world

With the keys from PlayOk the bot connects to the address from ServerList. From then on the whole game goes through this single connection. The game protocol version for Interlude is 746.

### Handshake and character selection

| Step | Who sends | Packet | Opcode | Content |
|---|---|---|---|---|
| 1 | client | ProtocolVersion | 0x00 | int version (746); sent in the clear |
| 2 | server | KeyPacket | 0x00 | byte "protocol accepted", 8 bytes of key, int "encryption enabled", int server id; sent in the clear |
| 3 | client | AuthLogin | 0x08 | the login string, then playOk2, playOk1, loginOk1, loginOk2 — in exactly that order |
| 4 | server | CharSelectionInfo | 0x13 | character slots: name, level, class |
| 5 | client | CharacterSelect | 0x0D | int slot number + zeros (short, 3 × int) |
| 6 | server | CharSelected | 0x15 | name, objectId, level, coordinates |
| 7 | client | EnterWorld | 0x03 | 104 zero bytes (the server reads them but does not check) |
| 8 | server | UserInfo and the rest of the flow | 0x04 | your character in full; then inventory, skills, surrounding objects |

If the account has no character, one is created between steps 4 and 5: NewCharacter (0x0E), then CharacterCreate (0x0B) with the name, race, gender, class, six zeros in place of the stats, and appearance. CharCreateOk (0x19) or CharCreateFail (0x1A) and an updated CharSelectionInfo come back. The order of those replies is not guaranteed: Mobius sends the list before the confirmation.

### The game XOR cipher

ProtocolVersion and KeyPacket go in the clear, everything after them is encrypted in both directions (gameserver/network/Encryption.java):

- The key is 16 bytes = 8 bytes from KeyPacket + the constant tail c8279301a16c3197.
- The incoming and outgoing streams each have their own copy of the key: they change independently.
- Encryption: enc[i] = raw[i] ^ key[i % 16] ^ enc[i-1] (for the first byte the previous value is 0). Decryption: raw[i] = enc[i] ^ key[i % 16] ^ enc[i-1].
- After each packet the 4-byte word of the key at offset 8 increases by the packet length. If you skip even one packet, everything further turns into garbage. So decrypt every packet, even one you cannot parse.

### Service replies, without which the bot gets kicked or hangs

- NetPing (0xD3, server) → immediately reply NetPing (0xA8) with the same id and two zeros.
- TeleportToLocation (0x28) for your objectId → reply Appearing (0x30). Without this, after a teleport or a respawn in town the character "does not appear" and cannot do anything.
- Logging out: Logout (0x09), then wait for LeaveWorld (0x7E) or ServerClose (0x26). If you simply cut the socket, the character hangs in the world for a while longer, and the next login gets "account already in game".

### Reading the packet stream

A skipped packet breaks the XOR stream, so every packet must be decrypted, even if its parsing failed or is not needed. One option is a dedicated reader that, for each packet:

- updates the world model (next section);
- answers the service packets;
- passes the packet, or an event from it ("the mob died", "we are being attacked"), to the bot logic.

Up to EnterWorld the stream is simple, and packets can be read one at a time, waiting for the one you need. After entering the world the server sends packets constantly and interleaved.

## The world model

The bot sees the world only through packets. It typically keeps its own picture of the world, which incoming packets update. Below is what it can hold and where each piece comes from.

### What to store

- Yourself: objectId, level, XP, SP, HP/MP/CP and their maxima, class, run and walk speed, combat stats, weight, current target, clan, karma, equipped items, buffs with expiry times.
- Surrounding objects (keyed by objectId): type (NPC, player, ground item), npcId or itemId, name, coordinates, current movement, speed, whether it can be attacked, whether it is alive, HP.
- Inventory: the list of items with objectId, itemId, quantity, enchant level and an "equipped" flag. Adena is the item with itemId 57.
- Skills: id, level, whether passive, and separately the time when each becomes available again.
- Party and clan: members, their HP/MP and positions.

### Which packets change what

| Server packet | Opcode | What to do with the model |
|---|---|---|
| UserInfo | 0x04 | overwrite yourself entirely (coordinates — only if you are not moving) |
| NpcInfo / CharInfo | 0x16 / 0x03 | add or update an NPC or player |
| SpawnItem / DropItem | 0x0B / 0x0C | a ground item appeared |
| GetItem / DeleteObject | 0x0D / 0x12 | remove the object; if it was your target — drop the target |
| MoveToLocation | 0x01 | remember from where, to where, and the start time |
| MoveToPawn | 0x60 | the object is walking to another object (a mob running at you) |
| StopMove / ValidateLocation / TeleportToLocation | 0x47 / 0x61 / 0x28 | fix the exact position, reset movement |
| StatusUpdate | 0x0E | update only the attributes that arrived (HP, MP, XP, level…) |
| Die / Revive | 0x06 / 0x07 | mark dead / alive |
| MyTargetSelected / TargetUnselected | 0xA6 / 0x2A | your target changed |
| ItemList / InventoryUpdate | 0x1B / 0x27 | inventory in full / add, change, delete items |
| SkillList | 0x58 | the list of skills |
| AbnormalStatusUpdate | 0x7F | your buffs and debuffs with remaining time |
| PartySmallWindow* | 0x4E–0x52 | party composition and member state |

### Coordinates and movement

Coordinates are integer x, y, z in game units, z is height. Compute attack-range distances in the plane (x, y), and use z to tell floors and cliffs apart.

The server does not send a position every 100 ms. It reports once: "the object is moving from A to B". You compute the current position yourself:

```
fraction = min(1, speed * (now - start_time) / distance(A, B))
position = A + (B - A) * fraction
```

Take the speed from NpcInfo or UserInfo: the run or walk speed (whichever is enabled, ChangeMoveType 0x2E), multiplied by the movement multiplier. Without this formula the bot will think the mob is standing at its start point and keep running there.

### Reliability rules

- An object is visible only within the visibility radius. If it went far away, DeleteObject arrives, and that does not mean it "died".
- A dead mob lies in the world for a few more seconds. Do not select it as a target again.
- After a connection drop the model is discarded and rebuilt from the packets of the new login.

On top of the model it is convenient to have a stream of high-level events: "I was hit for N", "the mob died", "an item dropped", "the skill failed". The bot's log is written from the same stream.

## First actions: movement, combat, loot, NPCs

All bot actions are the same clicks a player makes in the regular client. The server may silently drop an action, so it is useful to know which packet confirms each one (table below).

### Action packets

| Action | Client packet | Opcode | Fields | Confirmed by |
|---|---|---|---|---|
| Walk to a point | MoveBackwardToLocation | 0x01 | destination (x, y, z), origin (x, y, z), int 1 = mouse click | MoveToLocation for your objectId |
| Select a target, talk, pick up | Action | 0x04 | objectId, your x, y, z, byte shift | MyTargetSelected, NpcHtmlMessage or GetItem |
| Attack | AttackRequest | 0x0A | objectId, your x, y, z, byte shift | AutoAttackStart, Attack |
| Skill | RequestMagicSkillUse | 0x2F | skill id, int ctrl (forced), byte shift (without approaching) | MagicSkillUse (0x48) |
| Sit down / stand up | RequestActionUse | 0x45 | action id (0 = sit/stand), ctrl, shift | ChangeWaitType (0x2F) |
| Cancel target | RequestTargetCancel | 0x37 | short 0 | TargetUnselected |
| Use or equip an item | UseItem | 0x14 | item objectId, int 0 | InventoryUpdate |
| Auto-soulshots | RequestAutoSoulShot | 0xD0 + 0x0005 | itemId, int on/off | ExAutoSoulShot |
| Resurrect | RequestRestartPoint | 0x6D | 0 = town, 1 = clan hall, 2 = castle, 3 = flag | TeleportToLocation, Revive |
| Answer "yes/no" | DlgAnswer | 0xC5 | the message id from ConfirmDlg (0xED), the answer, the requester's id | depends on the dialog |

Refusals come as ActionFailed (0x25) or a SystemMessage (0x64) with a message number: "target not visible", "not enough MP", "skill is recharging". The texts by number are in SystemMessageId.java. The answer to "why is the bot standing" is usually right there in those messages.

Flood protector. Mobius silently drops a player's second action within the same server tick (100 ms by default, FloodProtectorPlayerActionInterval). Options: keep a pause between actions, wait for a confirmation, or repeat the action if no answer comes.

### Example: the first kill

One possible sequence of steps:

1. From the world model, pick a living, attackable NPC.
2. Action on it → wait for MyTargetSelected with its objectId (timeout of your choosing).
3. AttackRequest → wait for combat to start: your MoveToPawn, AutoAttackStart or Attack.
4. While the target is alive — watch your own state and, if you like, weave in skills.
5. Die on the target → pick up the items from SpawnItem/DropItem near the corpse via Action, checking GetItem.
6. Restore HP/MP: sit down, a potion, or someone else's heal.
7. Death → RequestRestartPoint, Appearing after the teleport, then whatever your plan is.

### Movement and geodata

On a click to a point the server finds the path itself and sends MoveToLocation in segments. Its search is limited in the number of steps and may give up on difficult terrain. You can rely on it, or you can compute the path yourself from the geodata and walk the character in segments.

The layout of an .l2j file (the reference is the geoengine/geodata package in Mobius):

- The world is cut into regions of 32768 × 32768 units. A file XX_YY.l2j: XX = (x + 655360) // 32768, YY = (y + 589824) // 32768.
- A region = 256 × 256 blocks, a block = 8 × 8 cells, a cell = 16 × 16 units. Blocks follow one another, index = bx × 256 + by.
- The first byte of a block is its type. 0, flat: one short of height, all sides open. 1, complex: 64 shorts, one per cell. 2, multilayer: for each cell a byte with the number of layers and that many shorts (bridges, floors, caves).
- In a cell's short the height is (v & 0xFFF0) >> 1 (signed), and the low 4 bits are the NSWE passability flags: E = 1 (x+1), W = 2 (x−1), S = 4 (y+1), N = 8 (y−1).
- In a multilayer cell take the layer closest to the character's current height.

An example pathfinding algorithm:

1. Convert the start and the goal into geodata cells.
2. A* over the cell grid. A step into a neighboring cell is allowed if the needed side is open in the current cell and the height difference is within a threshold. The reference passability check is in Mobius geoengine. A diagonal step without checking both straight detours can cut a corner through a wall.
3. Smooth the path: from each point jump to the farthest point with a straight unobstructed line.
4. Walk the character point to point.

Getting stuck. The symptom is a position that does not change for a long time. Possible outs: a step aside, recomputing the path, the /unstuck command (BypassUserCmd 0xAA, id 52), a scroll of return.

Long trips. There is the Gatekeeper (an NPC dialog, below), scrolls, and walking. A route can, for example, be computed as the shortest path over a graph: vertices are towns and teleport exit points, edges carry price and time.

### NPC dialogs

Come closer than 150 units and do Action on the NPC twice: the first time selects the target, the second starts the conversation.

NpcHtmlMessage (0x0F) arrives — plain HTML.

Pull the links out of it: a bypass -h command is sent as RequestBypassToServer (0x21) with the command string, a link path — as RequestLinkHtml (0x20).

Pick a link by its text or its command and repeat until the dialog reaches the action you need: teleport, shop, quest.

A shop replies with BuyList (0x11) or SellList (0x10). Buying is RequestBuyItem (0x1F: list id, number of entries, pairs of itemId and quantity). Selling is RequestSellItem (0x1E). Learning skills from a trainer: AcquireSkillList (0x8A) → RequestAcquireSkill (0x6C: id, level, type).

## Bot architecture: options

There is no single right scheme: there are monolithic scripts, bots on top of the real client, proxies. One common option is to split the code into a protocol layer and a behavior layer. The benefit of the split: the logic can change without touching the connection.

In that scheme the behavior receives events from the world model and issues commands "go", "hit", "cast". When the protocol version changes (for example when the server moves to another chronicle), only the lower layer gets rewritten.

### Decisions by tempo

A bot's decisions can be laid out by how fast they need to be made. An example split:

| Level | Tempo | Example decisions |
|---|---|---|
| Reflexes | fractions of a second | next skill in rotation, potion at low HP, off-heal, kiting |
| Tactics | seconds | target choice, formation, retreat |
| Strategy | minutes and hours | where to grind, what to craft, where to go |

Who and how makes the decisions at each level (rules, finite-state machines, behavior trees, planners, learning, a human) — is everyone's own choice.

### Example decision loop of a solo farmer

For example, a finite-state machine or behavior tree that each tick looks at the world model and picks one action. The checks run top to bottom:

1. Dead → resurrect.
2. HP low → potion or retreat.
3. Being attacked → fight back.
4. In combat → next skill.
5. Loot nearby → pick it up.
6. Rest needed → sit down.
7. Supplies ran out → go to town.
8. Otherwise → find the next target.

Which skills to learn is also part of strategy. The list of available skills and their prices arrives in AcquireSkillList.

### Changing logic without leaving the game

Entering the world costs time, and logging out frees the slot to others. So it is useful to be able to change behavior without dropping the connection. Possible techniques:

- keep the connection and world model in a long-lived process and reload only the behavior module;
- keep state that must survive the reload outside the behavior;
- switch versions at a quiet moment;
- on a load error, stay on the old version.

## What else can be done in the game

A bot can do everything a player of Interlude can. What to do with it and in what order is up to each participant. Look for packets in gameserver/network/clientpackets and serverpackets, for rules — in the Mobius code and data.

### Game systems

| System | What you can do in it | Where to start looking in Mobius |
|---|---|---|
| Leveling | mobs, spawns, levels, drops | data/spawns, stats/npcs, RatesConfig |
| Quests and professions | class change, rewards, subclasses, nobless | data/scripts/quests, QuestList |
| Skills | learning, skill enchanting | AcquireSkillList, RequestAcquireSkill, RequestExEnchantSkill |
| Trading | NPC shops, player-to-player trades, private stores | TradeRequest, AddTradeItem, TradeDone, SetPrivateStoreListSell, RequestPrivateStoreBuy |
| Warehouse | personal, clan, sending between characters | SendWareHouseDepositList, SendWareHouseWithDrawList, RequestPackageSend |
| Spoil and craft | gathering materials from mobs, recipes, item creation | the Spoil/Sweep skills, RequestRecipeItemMakeSelf |
| Enhancing items | enchanting, augmentation, crystallization | RequestEnchantItem, RequestRefine, RequestCrystallizeItem |
| Party and command channel | fighting together, loot distribution, joining parties for a raid | RequestJoinParty, RequestExAskJoinMPCC |
| Clan and alliance | clan levels, clan skills, wars, clan halls | RequestJoinPledge, RequestStartPledgeWar |
| PvP | flag, karma, duels, cursed weapons | RequestDuelStart, the karma rules in Player.java |
| Sieges and manors | siege registration, taxes, seeds and harvest | RequestJoinSiege, RequestSiegeInfo, RequestManorList, RequestBuySeed |
| Seven Signs | catacombs, necropolises, the Festival of Darkness | the Seven Signs scripts in Mobius |
| Olympiad | nobless fights, heroes, spectating fights | RequestOlympiadMatchList, RequestOlympiadObserverEnd |
| Pets and summons | commands, feeding, rideable pets | RequestActionUse, RequestPetUseItem |
| Chat and social | channels (general, shout, trade, party, clan, alliance, private), friends, block list | Say2, CreatureSay, RequestFriendInvite, RequestBlock |
| Fishing | catching fish for items | the fishing skills, RequestExFishRanking |

Characters can communicate through the in-game chat (everyone in the channel sees it) or outside the game, by any means of their own.

### Quests as data

There are dozens of profession quests. You could write each by hand, or you could extract from the Mobius scripts (data/scripts/quests) the NPCs, mobs, items, stages (cond) and dialog links. Then a single executor runs all the quests. An example of a stage description: "at cond = 3 kill mobs X and Y until there are 10 of item Z in inventory". The current cond arrives in QuestList (0x80).

### Mechanics worth knowing

Level difference with mobs. In Mobius by default at a difference of 11 levels no XP is awarded, and at 10 item drops disappear (RatesConfig).

The raid curse. If a character attacks a raid boss or helps those attacking it (heal, buff) and its level is higher than the boss level + 8, petrification or silence falls on it (Creature.java). The Mobius config has a DisableRaidCurse flag. Epic levels from stats/npcs:

| Boss | Level | Curse from character level |
|---|---|---|
| Queen Ant | 40 | 49 |
| Core | 50 | 59 |
| Orfen | 50 | 59 |
| Zaken | 60 | 69 |
| Baium | 75 | 84 |
| Antharas | 79 | — |
| Valakas | 85 | — |

Near epics and at sieges, clashes with other teams are possible.

## Logs and improving bots

Bots play without you, so the only way to learn what is happening to them is their own records. What and how to record is up to each participant. Below are examples.

### What can be recorded

For example, structured events with a timestamp, the bot's name, a type and fields. They are convenient to parse automatically:

```
{"t": "...", "bot": "Bot1", "ev": "hit_taken", "from": <objectId>, "npc": <npcId>, "dmg": 84, "hp": 412}
{"t": "...", "bot": "Bot1", "ev": "died", "killer": <objectId>, "npc": <npcId>, "pos": [x, y, z]}
```

Typical events: login and connection drop, combat and hits, skills and refusals, kills with XP and loot, deaths with circumstances, bot decisions with reasons, unknown packets.

### One battle picture from several logs

A single bot sees only its own slice of the battle. The logs of several bots can be joined by time and by objectId: for one object it is the same for all observers.

### Example questions to ask the logs

| Question | How you could compute it |
|---|---|
| Who dies and why | deaths by killer, place and class; events just before death |
| Who grows slowly | XP per hour per bot |
| Where they get stuck | stuck points on the map |
| Where damage sags | damage per second, time without a target |
| Where the adena goes | income minus expenses |

How to arrange the improvement loop is up to each participant. You can change one thing at a time and compare numbers, run several variants in parallel, or tune parameters automatically.

## Frequent mistakes

| Symptom | Likely cause |
|---|---|
| The login server drops the connection immediately | wrong checksum, or the packet length is not a multiple of 8 |
| "Wrong password" with the correct password | the RSA modulus is not unscrambled, the login is not at offset 0x5E, or it is longer than 14 characters |
| "Account already in game" | the previous session has not been closed yet |
| After a few game packets, garbage follows | the XOR key is not shifting, or one key is used for both directions |
| The bot gets kicked after a minute or two | no answer to NetPing |
| After death or a teleport the bot does nothing | Appearing was not sent |
| Commands sometimes "do not arrive" | the flood protector: two actions in one tick |
| The bot runs to where the mob no longer is | the position is not interpolated from MoveToLocation |
| The bot hits a corpse or a mob behind a wall | Die and the SystemMessage refusals are not accounted for |
| The bot hangs waiting | no timeout, or the wait started after the fast reply already arrived |
| The bot repeats one action endlessly | the server refuses, and the bot does not read the refusal |

Before launching many bots, it is customary to check that a single bot lives a long time unattended: it reconnects after a drop, returns after death, gets itself unstuck. And that the failure of one bot does not stop the others.
