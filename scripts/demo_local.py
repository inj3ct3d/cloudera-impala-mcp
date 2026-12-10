"""Local end-to-end demo without a cluster.

    uv run python scripts/demo_local.py

1) starts the gateway (mock Impala: alice=sales only, bob=sales+hr)
2) logs in as alice and bob (what end users do in the browser)
3) launches the stdio MCP server exactly like Agent Studio does and calls the same tools with each token
"""

import asyncio
import os
import re
import socket
import sys
import threading
import time

import httpx
import uvicorn
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

os.environ.setdefault("IMPALA_BACKEND", "mock")
os.environ.setdefault("GATEWAY_SHARED_SECRET", "demo-secret")
SECRET = os.environ["GATEWAY_SHARED_SECRET"]


def start_gateway() -> str:
    from impala_user_mcp.gateway import app

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    url = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            httpx.get(f"{url}/healthz")
            return url
        except httpx.HTTPError:
            time.sleep(0.1)
    raise RuntimeError("gateway did not start")


def browser_login(url: str, user: str, pw: str) -> str:
    r = httpx.post(f"{url}/login", data={"username": user, "password": pw})
    return re.search(r"(ius_[A-Za-z0-9_\-]+)", r.text).group(1)


async def run_mcp(url: str, calls: list[tuple[str, dict]]) -> list[str]:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "impala_user_mcp.mcp_server"],
        env={**os.environ, "GATEWAY_URL": url, "GATEWAY_SHARED_SECRET": SECRET},
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            print("MCP tools:", [t.name for t in tools.tools])
            out = []
            for name, args in calls:
                res = await session.call_tool(name, args)
                out.append(res.content[0].text)
            return out


def main() -> list[str]:
    url = start_gateway()
    print(f"gateway: {url}")
    alice = browser_login(url, "alice", "alice123")
    bob = browser_login(url, "bob", "bob123")
    q = "SELECT name, salary FROM hr.salaries"
    calls = [
        ("whoami", {"session_token": alice}),
        ("execute_query", {"session_token": alice, "query": q}),
        ("execute_query", {"session_token": bob, "query": q}),
        ("list_databases", {"session_token": alice}),
        ("execute_query", {"session_token": bob, "query": "DROP TABLE hr.salaries"}),
    ]
    results = asyncio.run(run_mcp(url, calls))
    labels = ["alice whoami", "alice  -> hr", "bob    -> hr", "alice dbs", "bob   DROP"]
    for label, r in zip(labels, results):
        print(f"\n[{label}] {r}")
    return results


if __name__ == "__main__":
    main()
