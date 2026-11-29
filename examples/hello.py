"""Log in, wait for the world to appear, say something in chat, log out.  python examples/hello.py  (settings from .env)"""

import asyncio

from l2 import Body, account_from_env, connect


async def main() -> None:
    client = await connect(account_from_env())
    me = client.world.me
    print(f"{me.name} lv{me.level} at {me.pos()}")
    await Body(client).chat.say("hello from l2")
    await asyncio.sleep(2)
    await client.close()


if __name__ == "__main__":
    asyncio.run(main())
