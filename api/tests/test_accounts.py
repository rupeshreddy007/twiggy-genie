import asyncio
import base64
import json
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from urllib.parse import parse_qs

import httpx
import pytest
from sqlalchemy import select, update

from app.db import Session
from app.models import AuthCode, User

from .conftest import GOOGLE_PORT, needs_db
from .mailbox import PASSWORD, emailed_code, letters, newest
from .test_api import account, http  # noqa: F401 - fixture

pytestmark = needs_db
RULES = {"city": "Pune", "diet": "jain", "allergens": ["peanuts"]}


def new_email(domain="example.com"):
    return f"{uuid.uuid4().hex}@{domain}"


async def start(http, email, password=PASSWORD):  # noqa: F811
    reply = await http.post("/auth/signup", json={"email": email, "password": password, **RULES})
    assert reply.status_code == 202, reply.text
    return reply.json()["challenge"]


async def user_named(email):
    async with Session() as db:
        return await db.scalar(select(User).where(User.email == email))


async def test_no_account_until_the_code_is_entered(http):  # noqa: F811
    email = new_email()
    challenge = await start(http, email)
    assert await user_named(email) is None
    login = {"email": email, "password": PASSWORD}
    assert (await http.post("/auth/login", json=login)).status_code == 401
    code = await emailed_code(email)
    done = await http.post("/auth/verify", json={"challenge": challenge, "code": code})
    assert done.status_code == 201 and done.json()["profile"]["allergens"] == ["peanut"]
    again = await http.post("/auth/verify", json={"challenge": challenge, "code": code})
    assert again.status_code == 400  # single use
    assert (await http.post("/auth/login", json=login)).status_code == 200
    stored = (await user_named(email)).password_hash
    assert stored.startswith("$argon2id$") and PASSWORD not in stored


async def test_a_code_dies_after_five_wrong_tries(http):  # noqa: F811
    email = new_email()
    challenge = await start(http, email)
    code = await emailed_code(email)
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"
    for _ in range(5):
        r = await http.post("/auth/verify", json={"challenge": challenge, "code": wrong})
        assert r.status_code == 400
    r = await http.post("/auth/verify", json={"challenge": challenge, "code": code})
    assert r.status_code == 400 and await user_named(email) is None


async def test_an_expired_code_fails(http):  # noqa: F811
    email = new_email()
    challenge = await start(http, email)
    async with Session() as db:
        await db.execute(
            update(AuthCode).where(AuthCode.id == uuid.UUID(challenge))
            .values(expires_at=AuthCode.created_at)
        )
        await db.commit()
    body = {"challenge": challenge, "code": await emailed_code(email)}
    assert (await http.post("/auth/verify", json=body)).status_code == 400


async def test_a_strangers_signup_cannot_plant_a_password(http):  # noqa: F811
    """The attacker signs up first with the victim's email. The victim's code is their own."""
    email = new_email()
    attackers = await start(http, email, "attacker password")
    await emailed_code(email, 1)
    victims = await start(http, email)
    code = await emailed_code(email, 2)
    r = await http.post("/auth/verify", json={"challenge": attackers, "code": code})
    assert r.status_code == 400
    r = await http.post("/auth/verify", json={"challenge": victims, "code": code})
    assert r.status_code == 201
    r = await http.post("/auth/login", json={"email": email, "password": "attacker password"})
    assert r.status_code == 401


async def test_replies_do_not_reveal_who_has_an_account(http):  # noqa: F811
    email, _ = await account(http)
    taken = await http.post("/auth/signup", json={"email": email, "password": PASSWORD, **RULES})
    assert taken.status_code == 202 and set(taken.json()) == {"challenge"}
    assert "already have" in await newest(email, 2)
    nobody = new_email()
    unknown = await http.post("/auth/forgot", json={"email": nobody})
    known = await http.post("/auth/forgot", json={"email": email})
    assert unknown.status_code == known.status_code == 202
    assert set(unknown.json()) == set(known.json()) == {"challenge"}
    await newest(email, 3)
    assert not letters(nobody)


async def test_codes_per_email_are_limited(http):  # noqa: F811
    email = new_email()
    body = {"email": email}
    replies = await asyncio.gather(*(http.post("/auth/forgot", json=body) for _ in range(8)))
    assert sorted(r.status_code for r in replies) == [202] * 5 + [429] * 3


async def test_reset_replaces_the_password_and_ends_every_session(http):  # noqa: F811
    email, _ = await account(http)
    old = http.headers.pop("Authorization")
    challenge = (await http.post("/auth/forgot", json={"email": email})).json()["challenge"]
    body = {"challenge": challenge, "code": await emailed_code(email, 2), "password": "a brand new one"}
    done = await http.post("/auth/reset", json=body)
    assert done.status_code == 200
    assert (await http.get("/profile", headers={"Authorization": old})).status_code == 401
    fresh = {"Authorization": f"Bearer {done.json()['token']}"}
    assert (await http.get("/profile", headers=fresh)).status_code == 200
    for password, status in ((PASSWORD, 401), ("a brand new one", 200)):
        r = await http.post("/auth/login", json={"email": email, "password": password})
        assert r.status_code == status
    assert "just changed" in await newest(email, 3)


async def test_login_guesses_are_limited_per_account(http):  # noqa: F811
    email, _ = await account(http)
    for n in range(11):
        # A new address each time: the limit follows the account, not the visitor.
        r = await http.post(
            "/auth/login", json={"email": email, "password": "wrong"},
            headers={"X-Client-IP": f"10.0.0.{n}"},
        )
        assert r.status_code == (401 if n < 10 else 429)


async def test_one_visitor_is_limited_and_others_are_not(http):  # noqa: F811
    body = {"email": "nobody@example.com", "code": "x"}
    codes = [(await http.post("/auth/verify", json=body)).status_code for _ in range(21)]
    assert codes[:20] == [422] * 20 and codes[20] == 429
    other = await http.post("/auth/verify", json=body, headers={"X-Client-IP": "someone-else"})
    assert other.status_code == 422
    forged = {"X-Twiggy-Proxy": "guess", "X-Client-IP": "someone-new"}
    first = await http.post("/auth/verify", json=body, headers=forged)
    assert first.status_code in (422, 429)  # counted by its real address


@pytest.mark.parametrize("password", ["short", "password123", "1111111111"])
async def test_weak_passwords_are_refused(http, password):  # noqa: F811
    body = {"email": new_email(), "password": password, **RULES}
    assert (await http.post("/auth/signup", json=body)).status_code == 422


async def test_change_password_and_log_out_everywhere(http):  # noqa: F811
    email, _ = await account(http)
    other = (await http.post("/auth/login", json={"email": email, "password": PASSWORD})).json()
    elsewhere = {"Authorization": f"Bearer {other['token']}"}
    bad = {"current": "not it", "password": "a brand new one"}
    assert (await http.post("/auth/password", json=bad)).status_code == 400
    good = {"current": PASSWORD, "password": "a brand new one"}
    assert (await http.post("/auth/password", json=good)).status_code == 204
    assert (await http.get("/profile")).status_code == 200
    assert (await http.get("/profile", headers=elsewhere)).status_code == 401
    assert (await http.post("/auth/logout-everywhere")).status_code == 204
    assert (await http.get("/profile")).status_code == 401


async def test_closing_an_account_deletes_everything(http):  # noqa: F811
    email, _ = await account(http)
    found = (await http.get("/search")).json()["restaurants"][0]["matching_dishes"][0]
    await http.post("/cart/items", json={"dish_id": found["dish_id"]})
    preview = (await http.post("/orders/preview", json={})).json()
    order = {"confirmation_id": preview["confirmation_id"]}
    assert (await http.post("/orders", json=order)).status_code == 201
    assert (await http.post("/auth/close", json={"confirm": "no"})).status_code == 400
    assert (await http.post("/auth/close", json={"confirm": PASSWORD})).status_code == 204
    assert (await http.get("/profile")).status_code == 401 and await user_named(email) is None


async def test_assistants_cannot_touch_the_account(http):  # noqa: F811
    await account(http)
    token = (await http.post("/tokens")).json()["token"]
    mcp = {"Authorization": f"Bearer {token}"}
    for path, body in (
        ("password", {"current": PASSWORD, "password": "a brand new one"}),
        ("close", {"confirm": PASSWORD}), ("logout-everywhere", {}),
    ):
        assert (await http.post(f"/auth/{path}", json=body, headers=mcp)).status_code == 403


# ---------------------------------------------------------------- Google


@pytest.fixture(scope="module")
def google():
    """Stands in for Google's token endpoint. The code is the claims it should hand back."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()).items()}
            seen.append(form)
            token = f"x.{base64.urlsafe_b64encode(form['code'].encode()).decode().rstrip('=')}.x"
            self.send_response(200 if form["code"] != "bad" else 400)
            self.end_headers()
            self.wfile.write(json.dumps({"id_token": token}).encode())

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", GOOGLE_PORT), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    yield seen
    server.shutdown()


def signin(email, sub=None, **changed):
    claims = {
        "iss": "https://accounts.google.com", "aud": "test-client", "exp": time.time() + 600,
        "nonce": "n", "email": email, "email_verified": True, "sub": uuid.uuid4().hex if sub is None else sub,
        **changed,
    }
    return {"code": json.dumps(claims), "verifier": "v", "nonce": "n", "redirect_uri": "http://x/cb"}


async def test_google_new_person_sets_food_rules_first(http, google):  # noqa: F811
    email, sub = new_email("gmail.com"), uuid.uuid4().hex
    reply = await http.post("/auth/google", json=signin(email, sub))
    assert set(reply.json()) == {"challenge"} and await user_named(email) is None
    assert google[-1]["client_secret"] == "test-secret" and google[-1]["code_verifier"] == "v"
    body = {**reply.json(), **RULES}
    done = await http.post("/auth/google/finish", json=body)
    assert done.status_code == 201
    profile = done.json()["profile"]
    assert profile["diet"] == "jain" and profile["has_google"] and not profile["has_password"]
    assert (await http.post("/auth/google/finish", json=body)).status_code == 400
    # The same Google account is recognised even if its email changes.
    back = await http.post("/auth/google", json=signin(new_email("gmail.com"), sub))
    assert back.json()["profile"]["email"] == email
    http.headers["Authorization"] = f"Bearer {back.json()['token']}"
    assert (await http.post("/auth/close", json={"confirm": email})).status_code == 204


async def test_google_joins_an_existing_gmail_account_only(http, google):  # noqa: F811
    email, _ = await account(http)
    r = await http.post("/auth/google", json=signin(email))
    assert r.status_code == 409  # Google doesn't run example.com
    r = await http.post("/auth/google", json=signin(email, hd="example.com"))
    assert r.json()["profile"]["email"] == email and r.json()["profile"]["has_password"]
    r = await http.post("/auth/google", json=signin(email, hd="example.com"))
    assert r.status_code == 409  # a second Google account can't take it over


@pytest.mark.parametrize("wrong", [
    {"aud": "someone-else"}, {"iss": "https://evil.example"}, {"exp": 1}, {"nonce": "other"},
    {"email_verified": False}, {"sub": ""},
])
async def test_google_claims_are_checked(http, google, wrong):  # noqa: F811
    r = await http.post("/auth/google", json=signin(new_email("gmail.com"), **wrong))
    assert r.status_code == 400


async def test_google_refusal_and_cross_use(http, google):  # noqa: F811
    bad = {**signin("a@gmail.com"), "code": "bad"}
    assert (await http.post("/auth/google", json=bad)).status_code == 400
    # A sign-up challenge can't be finished through the route that needs no code.
    challenge = await start(http, new_email())
    r = await http.post("/auth/google/finish", json={"challenge": challenge, **RULES})
    assert r.status_code == 400


async def test_sign_in_options_never_include_the_secret(base):
    async with httpx.AsyncClient() as c:
        body = (await c.get(f"{base}/api/auth/options")).json()
    assert body == {"google_client_id": "test-client"}
