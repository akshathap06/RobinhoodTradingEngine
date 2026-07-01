"""Robinhood Agentic Trading MCP client.

Wraps the official remote MCP server (https://agent.robinhood.com/mcp/trading)
using the MCP Python SDK over streamable HTTP with OAuth.

Safety model (do not weaken):
  * Reads (accounts/portfolio/quotes) are always allowed.
  * `review_equity_order` (broker dry-run) is always allowed.
  * `place_equity_order` requires ENABLE_LIVE_TRADING=true AND a passed Risk
    Guard check (enforced by the API layer, not here).

Auth: the first connection needs an interactive OAuth approval in the
Robinhood app/browser. Run `python -m app.execution.login` once; tokens are
cached under backend/data/ and reused.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from ..config import REPO_ROOT, get_settings

_TOKEN_DIR = REPO_ROOT / "backend" / "data"
_TOKEN_FILE = _TOKEN_DIR / "rh_oauth.json"
_CLIENT_FILE = _TOKEN_DIR / "rh_client.json"

REDIRECT_PORT = 49152
REDIRECT_URI = f"http://localhost:{REDIRECT_PORT}/callback"


# --------------------------------------------------------------------------- #
# Token storage                                                                #
# --------------------------------------------------------------------------- #
class FileTokenStorage:
    """Persists OAuth tokens + dynamic client registration to disk."""

    def __init__(self):
        _TOKEN_DIR.mkdir(parents=True, exist_ok=True)

    async def get_tokens(self):
        from mcp.shared.auth import OAuthToken
        if _TOKEN_FILE.exists():
            try:
                return OAuthToken.model_validate_json(_TOKEN_FILE.read_text())
            except Exception:
                return None
        return None

    async def set_tokens(self, tokens) -> None:
        _TOKEN_FILE.write_text(tokens.model_dump_json())

    async def get_client_info(self):
        from mcp.shared.auth import OAuthClientInformationFull
        if _CLIENT_FILE.exists():
            try:
                return OAuthClientInformationFull.model_validate_json(_CLIENT_FILE.read_text())
            except Exception:
                return None
        return None

    async def set_client_info(self, client_info) -> None:
        _CLIENT_FILE.write_text(client_info.model_dump_json())


def is_authenticated() -> bool:
    return _TOKEN_FILE.exists()


# --------------------------------------------------------------------------- #
# OAuth helpers (interactive, used by the login command)                       #
# --------------------------------------------------------------------------- #
async def _redirect_handler(authorization_url: str) -> None:
    # Intentionally do NOT auto-open a browser: a single, explicit URL avoids
    # stale-tab / state-mismatch issues from overlapping flows.
    print(f"\nOpen this URL to authorize Robinhood access:\n{authorization_url}\n", flush=True)


async def _callback_handler() -> tuple[str, Optional[str]]:
    """Run a one-shot localhost server to capture the OAuth redirect."""
    import asyncio
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from urllib.parse import parse_qs, urlparse

    captured: dict[str, Optional[str]] = {"code": None, "state": None}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = parse_qs(urlparse(self.path).query)
            captured["code"] = (q.get("code") or [None])[0]
            captured["state"] = (q.get("state") or [None])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<h2>Robinhood authorization received. "
                             b"You can close this tab.</h2>")

        def log_message(self, *args):  # silence
            return

    def serve():
        srv = HTTPServer(("localhost", REDIRECT_PORT), Handler)
        srv.handle_request()
        srv.server_close()

    await asyncio.get_event_loop().run_in_executor(None, serve)
    if not captured["code"]:
        raise RuntimeError("No authorization code received from Robinhood callback.")
    return captured["code"], captured["state"]


def _build_auth():
    from mcp.client.auth import OAuthClientProvider
    from mcp.shared.auth import OAuthClientMetadata

    s = get_settings()
    metadata = OAuthClientMetadata(
        client_name="Robinhood Trading Engine",
        redirect_uris=[REDIRECT_URI],
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        token_endpoint_auth_method="client_secret_post",
    )
    return OAuthClientProvider(
        server_url=s.robinhood_mcp_url,
        client_metadata=metadata,
        storage=FileTokenStorage(),
        redirect_handler=_redirect_handler,
        callback_handler=_callback_handler,
    )


# --------------------------------------------------------------------------- #
# Core client                                                                  #
# --------------------------------------------------------------------------- #
async def _call(tool: str, args: dict[str, Any] | None = None) -> Any:
    """Open a session, call one tool, return its structured/text result."""
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    s = get_settings()
    auth = _build_auth()
    # terminate_on_close=False: Robinhood's MCP rejects the session-termination
    # DELETE with HTTP 400, which otherwise bubbles up as a TaskGroup error.
    async with streamablehttp_client(
        s.robinhood_mcp_url, auth=auth, terminate_on_close=False
    ) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool, args or {})
            return _unwrap(result)


def _unwrap(result) -> Any:
    """Prefer structured content; fall back to concatenated text blocks."""
    structured = getattr(result, "structuredContent", None)
    if structured:
        return structured
    out = []
    for block in getattr(result, "content", []) or []:
        text = getattr(block, "text", None)
        if text:
            try:
                out.append(json.loads(text))
            except Exception:
                out.append(text)
    if len(out) == 1:
        return out[0]
    return out or None


async def list_tools() -> list[str]:
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    s = get_settings()
    auth = _build_auth()
    async with streamablehttp_client(
        s.robinhood_mcp_url, auth=auth, terminate_on_close=False
    ) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            return [t.name for t in tools.tools]


# --- Account resolution ---------------------------------------------------- #
def _extract_accounts(raw: Any) -> list[dict]:
    """Normalize the get_accounts payload into a list of account dicts."""
    if isinstance(raw, dict):
        data = raw.get("data", raw)
        if isinstance(data, dict) and isinstance(data.get("accounts"), list):
            return data["accounts"]
        if isinstance(raw.get("accounts"), list):
            return raw["accounts"]
    if isinstance(raw, list):
        return raw
    return []


async def resolve_accounts() -> dict[str, Any]:
    """Return {all, primary, agentic} account dicts.

    The Agentic account is where orders are allowed; the primary account holds
    the user's main self-directed portfolio (read-only for agents).
    """
    raw = await get_accounts()
    accounts = _extract_accounts(raw)
    agentic = next((a for a in accounts if a.get("agentic_allowed")), None)
    if agentic is None:
        agentic = next(
            (a for a in accounts if "agen" in str(a.get("nickname", "")).lower()), None
        )
    primary = next((a for a in accounts if a.get("is_default")),
                   accounts[0] if accounts else None)
    return {"all": accounts, "primary": primary, "agentic": agentic}


def _acct_no(account: dict | None) -> str | None:
    if not account:
        return None
    return account.get("account_number") or account.get("rhs_account_number")


# --- Read tools (always safe) --------------------------------------------- #
async def get_accounts():
    return await _call("get_accounts")


async def get_portfolio(account_number: str):
    return await _call("get_portfolio", {"account_number": account_number})


async def get_equity_positions(account_number: str):
    return await _call("get_equity_positions", {"account_number": account_number})


async def get_equity_quotes(symbols: list[str]):
    return await _call("get_equity_quotes", {"symbols": symbols})


async def get_equity_orders(account_number: str):
    return await _call("get_equity_orders", {"account_number": account_number})


async def get_realized_pnl(account_number: str, span: str = "all"):
    return await _call("get_realized_pnl", {"account_number": account_number, "span": span})


async def get_watchlists():
    return await _call("get_watchlists")


def extract_symbols(obj: Any, acc: set[str] | None = None) -> set[str]:
    """Recursively pull any 'symbol' string values from a nested payload."""
    if acc is None:
        acc = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "symbol" and isinstance(v, str) and 1 <= len(v) <= 6 and v.isalpha():
                acc.add(v.upper())
            else:
                extract_symbols(v, acc)
    elif isinstance(obj, list):
        for item in obj:
            extract_symbols(item, acc)
    return acc


# --- Order tools ----------------------------------------------------------- #
def _order_args(account_number: str, symbol: str, side: str, quantity: float,
                order_type: str, limit_price: float | None,
                stop_price: float | None) -> dict[str, Any]:
    # Robinhood rejects quantities with >8 decimal places. Round to 6dp and
    # strip trailing zeros so e.g. 0.28893621939339903 -> "0.288936".
    qty_str = f"{round(float(quantity), 6):.6f}".rstrip("0").rstrip(".")
    args: dict[str, Any] = {
        "account_number": account_number,
        "symbol": symbol.upper(),
        "side": side,
        "type": order_type,
        "quantity": qty_str,
    }
    if limit_price is not None:
        args["limit_price"] = str(limit_price)
    if stop_price is not None:
        args["stop_price"] = str(stop_price)
    return args


async def review_order(account_number: str, symbol: str, side: str, quantity: float,
                       order_type: str = "market", limit_price: float | None = None,
                       stop_price: float | None = None):
    return await _call(
        "review_equity_order",
        _order_args(account_number, symbol, side, quantity, order_type, limit_price, stop_price),
    )


async def place_order(account_number: str, symbol: str, side: str, quantity: float,
                      order_type: str = "market", limit_price: float | None = None,
                      stop_price: float | None = None):
    """Place a real order. Caller MUST have passed Risk Guard + live-trading flag."""
    import uuid
    args = _order_args(account_number, symbol, side, quantity, order_type, limit_price, stop_price)
    args["ref_id"] = str(uuid.uuid4())  # idempotency key
    return await _call("place_equity_order", args)


async def cancel_order(order_id: str):
    return await _call("cancel_equity_order", {"order_id": order_id})
