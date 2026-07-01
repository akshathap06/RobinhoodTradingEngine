"""One-time interactive OAuth login for the Robinhood Trading MCP.

Usage (from the backend/ dir, with deps installed):
    python -m app.execution.login

Opens your browser to authorize the dedicated Agentic account, then caches
tokens under backend/data/ for the server to reuse.
"""
from __future__ import annotations

import asyncio

from . import robinhood_mcp


async def _main():
    print("Connecting to Robinhood Trading MCP and listing tools (forces auth)...")
    tools = await robinhood_mcp.list_tools()
    print("\nAuthenticated. Tools available to this Agentic account:")
    for t in tools:
        print(f"  - {t}")
    print("\nTokens cached. The web app can now read your account and (if "
          "ENABLE_LIVE_TRADING=true) place orders in the Agentic account.")


if __name__ == "__main__":
    asyncio.run(_main())
