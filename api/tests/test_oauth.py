"""OAuth for MCP clients such as ChatGPT: register, ask the person, exchange, refresh, disconnect."""

import base64
import hashlib
import secrets
import uuid
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from .conftest import needs_db
from .test_api import account

pytestmark = needs_db  # signs up accounts
BACK = "https://chat.example/callback"


@pytest.fixture
async def http(base):
    visitor = {"X-Twiggy-Proxy": "test-proxy", "X-Client-IP": uuid.uuid4().hex}
    async with httpx.AsyncClient(base_url=base, timeout=30, headers=visitor) as client:
        yield client


def pkce():
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


async def app_asks(http, challenge, redirect=BACK, **changed):
    client = (await http.post("/oauth/register", json={"redirect_uris": [BACK], "client_name": "ChatGPT"})).json()
    query = {"client_id": client["client_id"], "redirect_uri": redirect, "response_type": "code",
             "code_challenge": challenge, "code_challenge_method": "S256", "state": "xyz", **changed}
    return client["client_id"], await http.get("/oauth/authorize", params=query)


async def test_an_app_gets_access_only_after_the_person_says_yes(http, base):
    meta = (await http.get("/.well-known/oauth-authorization-server")).json()
    assert meta["code_challenge_methods_supported"] == ["S256"] and meta["issuer"] == base
    assert (await http.get("/.well-known/oauth-protected-resource")).json()["resource"] == f"{base}/mcp"
    no = await http.post("/mcp", json={})
    assert no.status_code == 401 and "resource_metadata=" in no.headers["www-authenticate"]

    verifier, challenge = pkce()
    client_id, sent = await app_asks(http, challenge)
    assert sent.status_code == 302 and "/connect?request=" in sent.headers["location"]
    ask = parse_qs(urlsplit(sent.headers["location"]).query)["request"][0]
    form = {"grant_type": "authorization_code", "client_id": client_id, "redirect_uri": BACK}

    # Nothing can be exchanged before the person has answered, and answering needs a login.
    assert (await http.post(f"/api/oauth/requests/{ask}/approve")).status_code == 401
    person = httpx.AsyncClient(base_url=f"{base}/api", timeout=30, headers=dict(http.headers))
    await account(person)
    assert (await person.get(f"/oauth/requests/{ask}")).json() == {"app": "ChatGPT", "goes_to": "chat.example"}
    went = (await person.post(f"/oauth/requests/{ask}/approve")).json()["redirect"]
    answer = parse_qs(urlsplit(went).query)
    assert went.startswith(BACK) and answer["state"] == ["xyz"]
    code = answer["code"][0]

    wrong = await http.post("/oauth/token", data={**form, "code": code, "code_verifier": "x" * 50})
    assert wrong.status_code == 400 and wrong.json()["error"] == "invalid_grant"
    got = (await http.post("/oauth/token", data={**form, "code": code, "code_verifier": verifier})).json()
    assert got["token_type"] == "Bearer" and got["expires_in"] == 3600
    again = await http.post("/oauth/token", data={**form, "code": code, "code_verifier": verifier})
    assert again.json()["error"] == "invalid_grant"  # a code works once

    as_app = {"Authorization": f"Bearer {got['access_token']}"}
    assert (await http.get("/api/cart", headers=as_app)).status_code == 200
    assert (await http.post("/mcp", json={}, headers=as_app)).status_code != 401
    # The app can order under the person's rules, but it can't change those rules.
    assert (await http.patch("/api/profile", json={"diet": "nonveg"}, headers=as_app)).status_code == 403

    fresh = (await http.post("/oauth/token", data={"grant_type": "refresh_token", "refresh_token": got["refresh_token"]})).json()
    assert fresh["access_token"] != got["access_token"]
    stale = await http.post("/oauth/token", data={"grant_type": "refresh_token", "refresh_token": got["refresh_token"]})
    assert stale.json()["error"] == "invalid_grant"  # refresh tokens rotate

    listed = (await person.get("/oauth/grants")).json()
    assert listed["mcp_url"] == f"{base}/mcp"
    apps = listed["apps"]
    assert [a["app"] for a in apps] == ["ChatGPT"]
    assert (await person.delete(f"/oauth/grants/{apps[0]['id']}")).status_code == 204
    for token in (got["access_token"], fresh["access_token"]):
        assert (await http.get("/api/cart", headers={"Authorization": f"Bearer {token}"})).status_code == 401
    gone = await http.post("/oauth/token", data={"grant_type": "refresh_token", "refresh_token": fresh["refresh_token"]})
    assert gone.json()["error"] == "invalid_grant"
    await person.aclose()


async def test_codes_only_go_to_the_registered_address(http, base):
    _, challenge = pkce()
    _, elsewhere = await app_asks(http, challenge, redirect="https://evil.example/steal")
    assert elsewhere.status_code == 400  # shown an error, never redirected
    _, plain = await app_asks(http, challenge, code_challenge_method="plain")
    assert plain.status_code == 302 and "error=invalid_request" in plain.headers["location"]
    bad = await http.post("/oauth/register", json={"redirect_uris": ["http://chat.example/cb"]})
    assert bad.status_code == 400
    local = await http.post("/oauth/register", json={"redirect_uris": ["http://127.0.0.1:7777/cb"]})
    assert local.status_code == 201


async def test_saying_no_sends_the_app_away_empty_handed(http, base):
    _, challenge = pkce()
    _, sent = await app_asks(http, challenge)
    ask = parse_qs(urlsplit(sent.headers["location"]).query)["request"][0]
    async with httpx.AsyncClient(base_url=f"{base}/api", timeout=30, headers=dict(http.headers)) as person:
        await account(person)
        went = (await person.post(f"/oauth/requests/{ask}/deny")).json()["redirect"]
        assert "error=access_denied" in went and "code=" not in went
        assert (await person.post(f"/oauth/requests/{ask}/approve")).status_code == 410


async def test_a_standard_mcp_client_can_sign_in_and_call_tools(http, base):
    """The official SDK's OAuth client finds the sign-in from the 401 alone, as ChatGPT does."""
    import httpx2
    from mcp import Client
    from mcp.client.auth import OAuthClientProvider
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared.auth import AuthorizationCodeResult, OAuthClientMetadata

    class Memory:
        tokens = info = None

        async def get_tokens(self):
            return self.tokens

        async def set_tokens(self, tokens):
            self.tokens = tokens

        async def get_client_info(self):
            return self.info

        async def set_client_info(self, info):
            self.info = info

    answer = {}

    async def person_says_yes(url):
        sent = await http.get(url)
        ask = parse_qs(urlsplit(sent.headers["location"]).query)["request"][0]
        async with httpx.AsyncClient(base_url=f"{base}/api", timeout=30, headers=dict(http.headers)) as person:
            await account(person)
            went = (await person.post(f"/oauth/requests/{ask}/approve")).json()["redirect"]
        answer.update({k: v[0] for k, v in parse_qs(urlsplit(went).query).items()})

    async def callback():
        return AuthorizationCodeResult(code=answer["code"], state=answer.get("state"))

    auth = OAuthClientProvider(
        f"{base}/mcp",
        OAuthClientMetadata(client_name="A standard client", redirect_uris=[BACK],
                            grant_types=["authorization_code", "refresh_token"],
                            response_types=["code"], token_endpoint_auth_method="none"),
        Memory(), redirect_handler=person_says_yes, callback_handler=callback,
    )
    async with (
        httpx2.AsyncClient(auth=auth, timeout=30) as authed,
        Client(streamable_http_client(f"{base}/mcp", http_client=authed)) as mcp,
    ):
        tools = {t.name for t in (await mcp.list_tools()).tools}
        assert {"search_restaurants", "preview_order", "place_order"} <= tools
        found = await mcp.call_tool("search_restaurants", {"limit": 1})
        assert found.structured_content["ok"]
