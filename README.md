# l2

Headless client for Lineage 2 Interlude (L2J Mobius) on Python/asyncio: no graphics, made for writing your own bots.

## What's inside

| Module | What it does |
|---|---|
| `l2.protocol` | Packets in both directions, RSA/Blowfish for login, XOR in game. The spec is the Mobius sources |
| `l2.bot` | `Account`, `connect()` — login, character select/creation, entering the world |
| `l2.world` | World model: you, objects, NPCs, items, party — updated by packets on its own |
| `l2.events` | Event bus: `client.events.on / wait` — your logic never sees packets |
| `l2.body` | Commands: movement, target, attack, skills, chat, party, clan, trade, warehouse, craft |
| `l2.geo` | Geodata reader (pathfinding / passability) |

The package is named `l2`. Quick start:

```
pip install -e .[dev]
python examples/hello.py HOST USER PASS CHARNAME
pytest
```

Run the examples with the package installed, or with `PYTHONPATH=.`:

```
PYTHONPATH=. python examples/hello.py HOST USER PASS CHARNAME
```

```python
client = await connect(Account("host", 2106, "user", "pass", "Char"))
body = Body(client)
client.events.on(E.Died, lambda ev: ...)
```

The protocol layer is separate from behaviour: write your logic on top of `Body` and events.
The protocol is Interlude (same revision as in `l2/protocol/game/packets.py`); a move to High Five changes only that layer.

## Guide

[docs/GUIDE.md](docs/GUIDE.md) is a step-by-step guide to the protocol, the world model and bot design for the arena server.
