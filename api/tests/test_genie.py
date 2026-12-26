"""Genie's code-level promises, checked with a scripted model that misbehaves on purpose."""

import uuid
from contextlib import asynccontextmanager

import httpx
import pytest
from sqlalchemy import select

from app.auth import find_token
from app.db import Session
from app.genie import Genie, Mood, is_no, is_yes, question_for
from app.llm import Reply, ToolUse
from app.models import ChatSession, Order
from app.persona import persona

from .conftest import needs_db

pytestmark = needs_db
READ = {"kind": "order_food", "allergens": [], "refers_back": False, "wants_usual": False}


class Script:
    """Plays back model steps: a dict is the reading, a list is tool calls, a string is speech."""

    def __init__(self, *steps):
        self.steps, self.seen, self.tools = list(steps), [], set()

    def user(self, text):
        return ("user", text)

    def model(self, text):
        return ("model", text)

    def results(self, results):
        return ("results", [(c.name, body) for c, body in results])

    async def step(self, system, history, tools, force=None):
        self.seen.append((system, list(history)))
        step = self.steps.pop(0) if self.steps else "Okay."
        if force:
            yield Reply(calls=[ToolUse(force, {**READ, **step})])
            return
        self.tools |= {t["name"] for t in tools}
        if isinstance(step, str):
            yield step
            yield Reply(text=step, raw="raw")
        else:
            yield Reply(calls=[ToolUse(n, a) for n, a in step], raw="raw")


@pytest.fixture
def talk(base):
    @asynccontextmanager
    async def open_chat(diet="veg", allergens=(), city="Bengaluru", budget=None):
        async with httpx.AsyncClient() as http:
            profile = {"diet": diet, "allergens": list(allergens), "city": city, "budget": budget}
            token = (await http.post(f"{base}/api/eval/token", json=profile)).json()["token"]
        async with Session() as db:
            user, _ = await find_token(db, token)
        chat = ChatSession(id=uuid.uuid4(), user_id=user.id, state="idle", messages=[])

        async def say(message, *steps, via="text"):
            llm = Script(*steps)
            events = [e async for e in Genie(llm, f"{base}/mcp").turn(user, token, chat, message, via)]
            say.llm, say.text = llm, "".join(e["text"] for e in events if e["type"] == "text")
            say.types = [e["type"] for e in events]
            say.events = events
            return events

        async def orders():
            async with Session() as db:
                return (await db.scalars(select(Order).where(Order.user_id == user.id))).all()

        say.chat, say.orders, say.user = chat, orders, user
        yield say

    return open_chat


ORDER = ({"dish": "dosa"}, [("add_to_cart", {"dish_id": "D0001"})], [("preview_order", {})])


@pytest.mark.parametrize("text", ["yes", "Yes!", "Haan ji", "ha kar do", "go ahead.", "हाँ"])
def test_yes(text):
    assert is_yes(text)


@pytest.mark.parametrize(
    "text",
    ["yes but make it two", "haan, par do kar do", "yes?? no", "yes?", "not yes", "", "yesterday's order"],
)
def test_not_yes(text):
    assert not is_yes(text)


def test_no():
    assert is_no("Nahi") and is_no("don't") and not is_no("no onions")


def test_ask_or_act():
    assert question_for(READ, False, False) == "vague"
    assert question_for({**READ, "refers_back": True}, False, False) == "dangling"
    assert question_for({**READ, "refers_back": True}, True, False) is None
    assert question_for({**READ, "style": "light"}, False, False) is None
    assert question_for({**READ, "wants_usual": True}, False, False) is None
    assert question_for(READ, False, True) is None  # never two questions in a row


async def test_order_needs_a_separate_yes(talk):
    async with talk() as say:
        await say("a dosa please", *ORDER)
        assert "preview" in say.types and say.chat.state == "awaiting_yes"
        assert await say.orders() == []
        assert "cnf_" not in str(say.events) and "cnf_" not in str(say.llm.seen)
        assert "place_order" not in say.llm.tools
        await say("yes")
        assert len(await say.orders()) == 1 and "order" in say.types


async def test_model_cannot_place_an_order(talk):
    async with talk() as say:
        await say("a dosa", {"dish": "dosa"}, [("add_to_cart", {"dish_id": "D0001"})],
                  [("place_order", {"confirmation_id": "cnf_x"})], "Placed!")
        assert await say.orders() == [] and say.chat.state == "awaiting_yes"


async def test_yes_with_a_change_is_not_a_yes(talk):
    async with talk() as say:
        await say("a dosa", *ORDER)
        await say("yes but make it two", {"kind": "change_cart", "refers_back": True},
                  [("add_to_cart", {"dish_id": "D0001", "quantity": 2, "mode": "set"})],
                  [("preview_order", {})])
        assert await say.orders() == []
        card = next(e for e in say.events if e["type"] == "preview")
        assert card["preview"]["total"] == 686


async def test_no_keeps_the_cart_and_orders_nothing(talk):
    async with talk() as say:
        await say("a dosa", *ORDER)
        await say("nahi")
        assert say.chat.state == "idle" and await say.orders() == []


async def test_big_order_needs_a_second_yes_and_voice_is_not_enough(talk):
    async with talk() as say:
        await say("ten dosas", {"dish": "dosa"}, [("add_to_cart", {"dish_id": "D0001", "quantity": 10})],
                  [("preview_order", {})])
        await say("yes", via="voice")
        assert "second" in say.types and "3,430" in say.text and await say.orders() == []
        await say("yes", via="voice")
        assert await say.orders() == [] and say.chat.state == "awaiting_second_yes"
        await say("", via="button")
        assert len(await say.orders()) == 1


async def test_preview_happens_even_if_the_model_forgets(talk):
    async with talk() as say:
        await say("a dosa", {"dish": "dosa"}, [("add_to_cart", {"dish_id": "D0001"})], "Added it.")
        assert "preview" in say.types


async def test_what_they_asked_for_is_applied_and_checked_by_code(talk):
    async with talk() as say:
        # The model searches with no limits and tries to add a spicy dosa as a "light" dish.
        await say("a light lunch, fast", {"style": "light", "max_minutes": 30},
                  [("search_restaurants", {})], [("add_to_cart", {"dish_id": "D0001"})],
                  "Nothing light yet. Shall I look again?")
        search = next(e for e in say.events if e.get("tool") == "search_restaurants" and "args" in e)
        assert search["args"]["style"] == "light" and search["args"]["max_eta_min"] == 30
        assert "preview" not in say.types and "cart" not in say.types


async def test_stated_limit_is_applied_even_if_the_model_forgets(talk):
    async with talk() as say:
        await say("dosa under 300", {"dish": "dosa", "max_total": 300},
                  [("add_to_cart", {"dish_id": "D0001"})], [("preview_order", {})],
                  "That is over your limit.")
        assert "preview" not in say.types and say.chat.state == "idle"
        assert any(e.get("code") == "BUDGET_EXCEEDED" for e in say.events)


async def test_stated_limit_survives_a_question(talk):
    async with talk() as say:
        await say("dosa under 300", {"dish": "dosa", "max_total": 300}, "Plain or masala?")
        await say("masala", {"dish": "masala dosa"}, [("add_to_cart", {"dish_id": "D0001"})],
                  [("preview_order", {})], "That is over your limit.")
        assert any(e.get("code") == "BUDGET_EXCEEDED" for e in say.events)


async def test_stated_allergy_is_applied_even_if_the_model_forgets(talk):
    async with talk() as say:
        await say("rava upma, no nuts", {"dish": "rava upma", "allergens": ["nuts"]},
                  [("add_to_cart", {"dish_id": "D0003"})], "It has nuts, sorry.")
        assert any(e.get("code") == "ALLERGEN_CONFLICT" for e in say.events)


async def test_asks_once_then_acts(talk):
    async with talk() as say:
        await say("something nice", {})
        assert say.text.endswith("?") and "tool_start" not in say.types
        await say("anything", {}, [("search_restaurants", {})], "How about a dosa?")
        assert "dishes" in say.types


async def test_usual_comes_from_past_orders(talk):
    async with talk() as say:
        await say("a dosa", *ORDER)
        await say("yes")
        await say("my usual", {"wants_usual": True}, "Your dosa again?")
        assert "Mysore Masala Dosa (D0001) from Chaat Hub 1" in say.llm.seen[-1][0]


async def test_expired_confirmation_shows_a_fresh_preview(talk):
    async with talk() as say:
        await say("a dosa", *ORDER)
        say.chat.pending_confirmation_id = "cnf_gone"
        await say("yes")
        assert "preview" in say.types and say.chat.state == "awaiting_yes"
        assert await say.orders() == []


async def test_hinglish(talk):
    async with talk() as say:
        say.user.language = "hinglish"
        await say("ek dosa", *ORDER)
        assert "Yeh raha" in say.text and "Hinglish" in say.llm.seen[0][0]


async def test_runaway_model_is_stopped(talk):
    async with talk() as say:
        await say("dosa", {"dish": "dosa"}, *[[("search_restaurants", {})]] * 30)
        assert sum(t == "tool_start" for t in say.types) <= 8 and say.text


async def test_endless_searching_still_ends_in_an_answer(talk):
    async with talk() as say:
        searches = [[("search_restaurants", {"query": f"zzz{n}"})] for n in range(5)]
        await say("dessert please", {"dish": "dessert"}, *searches, "No desserts nearby, sorry.")
        assert say.text == "No desserts nearby, sorry."
        assert say.types.count("tool_result") == 5
        # Then "you pick" is an answer, not a vague request.
        await say("you pick", {}, "How about a dosa?")
        assert say.text == "How about a dosa?"


async def test_parallel_searches_cannot_pass_the_limit(talk):
    async with talk() as say:
        await say("x", {"dish": "x"}, [("search_restaurants", {"query": f"zzz{n}"}) for n in range(7)],
                  "Nothing found.")
        assert say.types.count("tool_result") == 5 and say.text == "Nothing found."


async def test_the_same_search_is_not_run_twice(talk):
    async with talk() as say:
        await say("x", {"dish": "x"}, *[[("search_restaurants", {"query": "zzz"})]] * 3, "Nothing.")
        assert say.types.count("tool_result") == 1 and say.text == "Nothing."


async def test_add_and_preview_in_one_step(talk):
    async with talk() as say:
        both = [("add_to_cart", {"dish_id": "D0001"}), ("preview_order", {})]
        await say("dosa", {"dish": "dosa"}, both)
        assert "preview" in say.types and say.chat.state == "awaiting_yes"


async def test_no_preview_of_the_old_cart_when_adding_fails(talk):
    async with talk() as say:
        await say("dosa", *ORDER)
        both = [("add_to_cart", {"dish_id": "D9999999"}), ("preview_order", {})]
        await say("add a lassi too", {"dish": "lassi"}, both, "I couldn't find a lassi.")
        assert "preview" not in say.types and say.chat.state == "idle"


async def test_moods_are_shown_and_never_spoken(talk):
    async with talk() as say:
        await say("hi", {"kind": "small_talk"}, "[playful] Hello there.")
        assert say.text == "Hello there."
        assert {"type": "mood", "mood": "playful"} in say.events
        assert say.chat.messages[-1]["text"] == "Hello there."


def test_mood_tag_split_across_chunks():
    mood, said, felt = Mood(), "", None
    for part in ["[", "exc", "ited", "] Fou", "nd it [really]."]:
        f, words = mood.feed(part)
        felt, said = felt or f, said + words
    assert (felt, said) == ("excited", "Found it [really].")
    assert Mood().feed("No tag here") == (None, "No tag here")
    assert Mood().feed("[ok", last=True) == (None, "[ok")
    assert Mood().feed("[weird] hm") == (None, "hm")


async def test_he_remembers_what_you_tell_him_once(talk):
    async with talk() as say:
        fact = {"kind": "small_talk", "remember": "Hates coriander"}
        await say("I can't stand coriander", fact, "Noted.")
        assert "remembered" in say.types
        await say("no coriander, really", fact, "Got it.")
        assert "remembered" not in say.types
        assert "Hates coriander" in say.llm.seen[0][0]


async def test_he_points_only_at_real_things(talk):
    async with talk() as say:
        show = [("show_on_screen", {"place": "dish", "id": "D0001"})]
        await say("where is that dosa?", {"kind": "ask_question"}, show, "Right here.")
        event = next(e for e in say.events if e["type"] == "show")
        assert event["dish_id"] == "D0001" and event["restaurant_id"].startswith("R")
        fake = [("show_on_screen", {"place": "restaurant", "id": "R99999"})]
        await say("show me", {"kind": "ask_question"}, fake, "I can't find it.")
        assert "show" not in say.types


async def test_habits_need_more_than_one_order(talk):
    async with talk() as say:
        async with Session() as db:
            assert (await persona(db, say.user)).bond == "new"
        for _ in range(3):
            await say("dosa", *ORDER)
            await say("yes")
        async with Session() as db:
            p = await persona(db, say.user)
        assert p.orders == 3 and p.bond == "friend" and p.favourite == "Mysore Masala Dosa"
        assert any("spicy" in h for h in p.habits) and "Mysore Masala Dosa" in p.greeting
