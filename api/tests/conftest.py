"""Tests talk to a real server over HTTP.

By default a server is started on a scratch database (TEST_DATABASE_URL). Set TWIGGY_URL to run
the same suite against a deployed server; tests that need database access are then skipped.
"""

import asyncio
import os
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import asynccontextmanager

LIVE = os.environ.get("TWIGGY_URL", "").rstrip("/")
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://twiggy@127.0.0.1:55432/twiggy_test"
)
os.environ["EVAL_TOKENS_PER_MINUTE"] = "100000"
os.environ["GEMINI_API_KEY"] = ""  # no test may reach the real model
MAIL = tempfile.mkdtemp(prefix="twiggy-mail-")
with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    GOOGLE_PORT = _s.getsockname()[1]
with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PAY_PORT = _s.getsockname()[1]
with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    WA_PORT = _s.getsockname()[1]
os.environ |= {
    "WHATSAPP_TOKEN": "wa-token", "WHATSAPP_PHONE_ID": "1555000", "WHATSAPP_APP_SECRET": "wa-secret",
    "WHATSAPP_VERIFY_TOKEN": "wa-verify", "WHATSAPP_URL": f"http://127.0.0.1:{WA_PORT}",
    "RAZORPAY_KEY_ID": "rzp_test_key", "RAZORPAY_KEY_SECRET": "pay-secret",
    "RAZORPAY_URL": f"http://127.0.0.1:{PAY_PORT}",
    "BREVO_API_KEY": "", "GEOCODER_URL": "", "DEV_MAIL_DIR": MAIL, "PROXY_SECRET": "test-proxy", "GOOGLE_CLIENT_ID": "test-client",
    "GOOGLE_CLIENT_SECRET": "test-secret",
    "GOOGLE_TOKEN_URL": f"http://127.0.0.1:{GOOGLE_PORT}/token",
}

import httpx
import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.db import Session

needs_db = pytest.mark.skipif(bool(LIVE), reason="needs direct database access")


@pytest.fixture(scope="session")
def base():
    if LIVE:
        yield LIVE
        return
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
    subprocess.run([sys.executable, "-m", "app.seed"], check=True, stdout=subprocess.DEVNULL)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port),
         "--log-level", "warning"]
    )
    url = f"http://127.0.0.1:{port}"
    for _ in range(150):
        try:
            if httpx.get(f"{url}/api/health").is_success:
                break
        except httpx.TransportError:
            time.sleep(0.1)
    else:
        server.kill()
        raise RuntimeError("the API did not start")
    yield url
    server.terminate()
    server.wait(10)


class Caller:
    """One user's MCP connection. Calls return the tool's structured envelope."""

    def __init__(self, client: Client, token: str, base: str):
        self.client, self.token, self.base = client, token, base

    async def __call__(self, tool: str, **args) -> dict:
        result = await self.client.call_tool(tool, args)
        body = result.structured_content
        assert body is not None, result.content
        assert result.is_error == (not body["ok"])
        return body

    async def refused(self, tool: str, code: str, **args) -> dict:
        body = await self(tool, **args)
        assert not body["ok"], f"{tool} should have been refused with {code}"
        assert body["error"]["code"] == code, body["error"]
        return body["error"]


@pytest.fixture
def user(base):
    @asynccontextmanager
    async def connect(diet="veg", allergens=(), city="Bengaluru", budget=None, mode="auto"):
        profile = {"diet": diet, "allergens": list(allergens), "city": city}
        if budget is not None:
            profile["budget"] = budget
        async with httpx.AsyncClient(timeout=60) as http:
            reply = await http.post(f"{base}/api/eval/token", json=profile)
        assert reply.status_code == 200, reply.text
        token = reply.json()["token"]
        async with (
            httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=60) as http,
            Client(streamable_http_client(f"{base}/mcp", http_client=http), mode=mode) as client,
        ):
            yield Caller(client, token, base)

    return connect


@pytest.fixture
def db():
    return Session


def gather(*calls):
    return asyncio.gather(*calls)
