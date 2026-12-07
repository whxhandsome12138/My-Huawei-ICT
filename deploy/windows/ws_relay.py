"""转发本机 WebSocket -> DashScope realtime，给 Nexent 后端用。

后端（guest）到 dashscope 的 wss 出站不通，但 HTTPS 通，所以把模型 base_url
指向本机这个转发，由本机（能连 dashscope）转出去。
"""
import asyncio, os, sys, json
import websockets
from websockets.asyncio.server import serve
from websockets.asyncio.client import connect

UPSTREAM = os.environ.get("RELAY_UPSTREAM", "wss://dashscope.aliyuncs.com")
PORT = int(os.environ.get("RELAY_PORT", "9710"))
LOG = os.environ.get("RELAY_LOG", r"F:\deepseek-harness\华为ICT\_ws_relay.log")


def log(msg):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(msg + "\n")


async def handler(client):
    path = client.request.path
    log(f"[in] path={path}")
    auth = ""
    try:
        auth = client.request.headers.get("authorization", "") or ""
    except Exception:
        pass
    url = UPSTREAM + path
    headers = {"Authorization": auth} if auth else {}
    try:
        async with connect(url, additional_headers=headers, open_timeout=15) as up:
            log(f"[up] connected {url[:80]}")

            async def c2u():
                async for msg in client:
                    await up.send(msg)

            async def u2c():
                async for msg in up:
                    await client.send(msg)

            await asyncio.gather(c2u(), u2c())
    except Exception as e:
        log(f"[err] {type(e).__name__}: {e}")
        try:
            await client.close(code=1011, reason=str(e)[:60])
        except Exception:
            pass


async def main():
    log(f"[start] relay {PORT} -> {UPSTREAM}")
    async with serve(handler, "0.0.0.0", PORT, ping_interval=None) as srv:
        await srv.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
