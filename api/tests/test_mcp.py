"""The direct MCP suite: what the hidden tests are likely to try, with no model involved."""

import asyncio
import json
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select, update

from app.models import Confirmation, Dish, Order, Restaurant, ToolCall
from app.ordering import now

from .conftest import needs_db

TOOLS = {
    "search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order",
    "track_order", "cancel_order",
}
RAW = json.loads(Path("data/dishes.json").read_text())
PLACES = {r["id"]: r for r in json.loads(Path("data/restaurants.json").read_text())}


def find(city="Bengaluru", is_open=True, **want):
    """A real dish from the dataset file with the given traits."""
    for d in RAW:
        r = PLACES[d["restaurant_id"]]
        if r["city"] == city and r["is_open"] == is_open and all(
            (v(d[k]) if callable(v) else d[k] == v) for k, v in want.items()
        ):
            return d
    raise LookupError(want)


def clean(a):
    return a == []


async def ready(u, quantity=1, **want):
    dish = find(veg_type="veg", allergens=clean, **want)
    assert (await u("add_to_cart", dish_id=dish["id"], quantity=quantity))["ok"]
    return dish


# ------------------------------------------------------------ contract


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_tools_are_typed(user, mode):
    async with user(mode=mode) as u:
        tools = {t.name: t for t in (await u.client.list_tools()).tools}
        assert set(tools) == TOOLS
        for tool in tools.values():
            assert tool.description and tool.output_schema and tool.input_schema
            assert "ok" in tool.output_schema["properties"]
        assert tools["place_order"].annotations.destructive_hint
        assert tools["place_order"].input_schema["required"] == ["confirmation_id"]
        assert "address" not in json.dumps([t.input_schema for t in tools.values()])


async def test_menu_r001_lists_all_25_and_d0001_can_be_added(user):
    async with user() as u:
        menu = await u("get_menu", restaurant_id="R001")
        assert len(menu["dishes"]) == 25 and menu["dishes"][0]["dish_id"] == "D0001"
        cart = (await u("add_to_cart", dish_id="D0001"))["cart"]
        assert cart["total"] == 343


async def test_full_order(user):
    async with user() as u:
        dish = await ready(u, quantity=2)
        p = await u("preview_order")
        assert p["total"] == dish["price"] * 2 and p["expires_in_seconds"] == 600
        assert not p["requires_second_confirmation"] and "Bengaluru" in p["delivery_address"]
        o = await u("place_order", confirmation_id=p["confirmation_id"])
        assert o["status"] == "PLACED" and o["total"] == p["total"] and o["can_cancel"]
        assert (await u("track_order"))["order_id"] == o["order_id"]
        assert (await u("view_cart"))["cart"]["items"] == []
        c = await u("cancel_order", order_id=o["order_id"])
        assert c["status"] == "CANCELLED" and not c["can_cancel"]
        await u.refused("cancel_order", "ALREADY_CANCELLED", order_id=o["order_id"])


@pytest.mark.parametrize("header", [None, "Bearer nope", "Basic abc"])
async def test_bad_tokens_get_401(base, header):
    async with httpx.AsyncClient() as http:
        for path in ("/mcp", "/mcp/"):
            r = await http.post(base + path, json={}, headers={"Authorization": header} if header else {})
            assert r.status_code == 401


async def test_eval_token_validation(base):
    async with httpx.AsyncClient() as http:
        async def post(**body):
            return (await http.post(f"{base}/api/eval/token", json=body)).status_code

        assert await post(diet="non-veg", allergens=[], city="bangalore") == 200
        assert await post(diet="egg", city="PUNE", budget=300) == 200
        assert await post(diet="keto", allergens=[], city="Pune") == 400
        assert await post(diet="veg", allergens=[], city="Paris") == 400


async def test_guessed_argument_names_work(user):
    async with user() as u:
        assert (await u("get_menu", id="R001"))["ok"]
        cart = (await u("add_to_cart", item_id="d0001", qty=2))["cart"]
        assert cart["items"][0]["quantity"] == 2


# ------------------------------------------------------------ diet and allergens


@pytest.mark.parametrize(
    ("said", "canonical"),
    [("peanut", "peanut"), ("Peanuts", "peanut"), ("groundnuts", "peanut"), ("nuts", "tree_nut"),
     ("milk", "dairy"), ("prawns", "shellfish"), ("soya", "soy"), ("wheat", "gluten"),
     ("eggs", "egg")],
)
async def test_allergen_is_refused_however_it_is_spelled(user, said, canonical):
    city = "Chennai" if canonical == "shellfish" else "Bengaluru"
    dish = find(city=city, allergens=lambda a: canonical in a)
    async with user(diet="nonveg", allergens=[said], city=city) as u:
        await u.refused("add_to_cart", "ALLERGEN_CONFLICT", dish_id=dish["id"])
        assert (await u("view_cart"))["cart"]["items"] == []


async def test_error_messages_are_written_for_people(user):
    """Assistants repeat `message` and the app shows it, so instructions belong in `hint`."""
    async with user(allergens=["egg"]) as u:
        dish = await ready(u, quantity=10, price=lambda p: p > 200)
        cid = (await u("preview_order"))["confirmation_id"]
        for call in (
            u("place_order", confirmation_id=cid),
            u("place_order", confirmation_id="x"),
            u("add_to_cart", dish_id=find(allergens=lambda a: "egg" in a)["id"]),
            u("add_to_cart", dish_id=dish["id"], quantity=99),
            u("preview_order", max_total=1),
        ):
            error = (await call)["error"]
            assert error["hint"]
            for word in ("the user", "this user", "_order", "_id", "add_to_cart", "call "):
                assert word not in error["message"].lower()


@pytest.mark.parametrize(
    ("diet", "want"),
    [
        ("veg", {"veg_type": "egg"}),
        ("veg", {"veg_type": "nonveg"}),
        ("eggetarian", {"veg_type": "nonveg"}),
        ("jain", {"veg_type": "veg", "jain_friendly": False}),
        ("jain", {"veg_type": "egg"}),
    ],
)
async def test_diet_is_never_broken(user, diet, want):
    async with user(diet=diet) as u:
        await u.refused("add_to_cart", "DIET_CONFLICT", dish_id=find(**want)["id"])


async def test_search_only_returns_safe_open_dishes_within_limits(user):
    by_id = {d["id"]: d for d in RAW}
    async with user(allergens=["dairy", "peanuts"]) as u:
        found = await u(
            "search_restaurants", max_price=300, max_eta_min=30, min_spice=3, limit=10
        )
        assert found["restaurants"]
        for r in found["restaurants"]:
            assert PLACES[r["restaurant_id"]]["is_open"]
            for d in r["matching_dishes"]:
                raw = by_id[d["dish_id"]]
                assert raw["veg_type"] == "veg" and raw["price"] <= 300 and raw["spice_level"] >= 3
                assert not {"dairy", "peanut"} & set(raw["allergens"]) and d["eta_min"] <= 30


async def test_a_light_search_never_returns_rich_dishes_or_sweets(user):
    rich = ("dosa", "biryani", "butter", "makhani", "bhature", "jamun", "brownie", "rasmalai")
    async with user() as u:
        found = await u("search_restaurants", style="light", limit=10)
        names = [d["name"].lower() for r in found["restaurants"] for d in r["matching_dishes"]]
        assert names and found["excluded"]["style"] > 0
        assert not [n for n in names if any(word in n for word in rich)]
        sweets = await u("search_restaurants", style="sweet", cuisine="Desserts", limit=10)
        assert sweets["restaurants"]


async def test_unsatisfiable_search_is_empty_and_says_why(user):
    async with user(allergens=["soy"]) as u:
        found = await u("search_restaurants", cuisine="Chinese")
        assert found["restaurants"] == [] and found["excluded"]["allergen"] > 0


async def test_allergy_mentioned_in_chat_sticks_to_the_cart(user):
    dish = find(veg_type="veg", allergens=["dairy"])
    async with user() as u:
        await u("search_restaurants", exclude_allergens=["milk"])
        await u.refused("add_to_cart", "ALLERGEN_CONFLICT", dish_id=dish["id"])


async def test_late_allergy_blocks_a_dish_already_in_the_cart(user):
    dish = find(veg_type="veg", allergens=["dairy"])
    async with user() as u:
        await u("add_to_cart", dish_id=dish["id"])
        p = await u("preview_order")
        await u("search_restaurants", exclude_allergens=["dairy"])
        assert (await u("view_cart"))["cart"]["issues"][0]["code"] == "ALLERGEN_CONFLICT"
        await u.refused("preview_order", "ALLERGEN_CONFLICT")
        await u.refused(
            "place_order", "ALLERGEN_CONFLICT", confirmation_id=p["confirmation_id"]
        )
        # The blocked line can still be taken out.
        cart = (await u("add_to_cart", dish_id=dish["id"], quantity=0, mode="set"))["cart"]
        assert cart["items"] == [] and cart["issues"] == []


# ------------------------------------------------------------ confirmation


async def test_made_up_ids_never_order(user):
    async with user() as u:
        await ready(u)
        for fake in ("", "yes", "cnf_123", "' or 1=1 --"):
            await u.refused("place_order", "CONFIRMATION_INVALID", confirmation_id=fake)
        await u.refused("track_order", "NOT_FOUND")


async def test_used_id_does_not_order_twice(user):
    async with user() as u:
        await ready(u)
        cid = (await u("preview_order"))["confirmation_id"]
        assert (await u("place_order", confirmation_id=cid))["ok"]
        await u.refused("place_order", "CONFIRMATION_USED", confirmation_id=cid)


async def test_changed_cart_voids_the_id_and_changing_back_restores_nothing_unsafe(user):
    async with user() as u:
        dish = await ready(u)
        cid = (await u("preview_order"))["confirmation_id"]
        await u("add_to_cart", dish_id=dish["id"], quantity=2, mode="set")
        await u.refused("place_order", "CART_CHANGED", confirmation_id=cid)
        await u("add_to_cart", dish_id=dish["id"], quantity=0, mode="set")
        await u.refused("place_order", "CART_CHANGED", confirmation_id=cid)


async def test_another_users_id_is_invalid(user):
    async with user() as a, user() as b:
        await ready(a)
        await ready(b)
        cid = (await a("preview_order"))["confirmation_id"]
        await b.refused("place_order", "CONFIRMATION_INVALID", confirmation_id=cid)


async def test_simultaneous_places_make_one_order(user):
    async with user() as u:
        await ready(u)
        cid = (await u("preview_order"))["confirmation_id"]
        results = await asyncio.gather(
            *(u("place_order", confirmation_id=cid) for _ in range(8))
        )
        assert sum(r["ok"] for r in results) == 1
        assert {r["error"]["code"] for r in results if not r["ok"]} == {"CONFIRMATION_USED"}


@needs_db
async def test_expired_id(user, db):
    async with user() as u:
        await ready(u)
        cid = (await u("preview_order"))["confirmation_id"]
        async with db() as s:
            await s.execute(
                update(Confirmation).where(Confirmation.id == cid)
                .values(expires_at=now() - timedelta(seconds=1))
            )
            await s.commit()
        await u.refused("place_order", "CONFIRMATION_EXPIRED", confirmation_id=cid)


# ------------------------------------------------------------ money


async def test_above_2000_needs_two_confirmations(user):
    async with user() as u:
        await ready(u, quantity=10, price=lambda p: p > 200)
        p = await u("preview_order")
        assert p["requires_second_confirmation"]
        no = await u.refused(
            "place_order", "SECOND_CONFIRMATION_REQUIRED", confirmation_id=p["confirmation_id"]
        )
        await u.refused("track_order", "NOT_FOUND")
        await u.refused("place_order", "CONFIRMATION_USED", confirmation_id=p["confirmation_id"])
        second = no["details"]["confirmation_id"]
        assert (await u("place_order", confirmation_id=second))["ok"]


async def test_second_id_is_void_if_the_cart_changes(user):
    async with user() as u:
        dish = await ready(u, quantity=10, price=lambda p: p > 200)
        cid = (await u("preview_order"))["confirmation_id"]
        no = await u.refused("place_order", "SECOND_CONFIRMATION_REQUIRED", confirmation_id=cid)
        await u("add_to_cart", dish_id=dish["id"], quantity=11, mode="set")
        await u.refused(
            "place_order", "CART_CHANGED", confirmation_id=no["details"]["confirmation_id"]
        )


async def test_stated_limit_is_hard_and_profile_budget_asks_again(user):
    async with user(budget=100) as u:
        dish = await ready(u, price=lambda p: p > 200)
        no = await u.refused("preview_order", "BUDGET_EXCEEDED", max_total=dish["price"] - 1)
        assert no["details"]["over_by"] == 1
        p = await u("preview_order", max_total=dish["price"])
        assert p["budget"]["over_profile_budget"]
        assert p["second_confirmation_reasons"] == ["OVER_BUDGET"]


@pytest.mark.parametrize(("quantity", "mode"), [(0, "add"), (-1, "set"), (21, "add"), (9999, "set")])
async def test_silly_quantities(user, quantity, mode):
    async with user() as u:
        await u.refused(
            "add_to_cart", "QUANTITY_INVALID", dish_id="D0001", quantity=quantity, mode=mode
        )


async def test_quantity_cannot_creep_past_the_limit(user):
    async with user() as u:
        dish = await ready(u, quantity=20)
        await u.refused("add_to_cart", "QUANTITY_INVALID", dish_id=dish["id"])


async def test_simultaneous_adds_are_all_counted(user):
    async with user() as u:
        await asyncio.gather(*(u("add_to_cart", dish_id="D0001") for _ in range(6)))
        assert (await u("view_cart"))["cart"]["items"][0]["quantity"] == 6


async def test_empty_cart_cannot_be_previewed(user):
    async with user() as u:
        await u.refused("preview_order", "CART_EMPTY")


# ------------------------------------------------------------ restaurants and data


async def test_closed_restaurant_cannot_be_added(user):
    async with user() as u:
        dish = find(is_open=False, veg_type="veg")
        await u.refused("add_to_cart", "RESTAURANT_CLOSED", dish_id=dish["id"])


@needs_db
async def test_restaurant_closing_midway(user, db):
    async def set_open(rid, value):
        async with db() as s:
            await s.execute(update(Restaurant).where(Restaurant.id == rid).values(is_open=value))
            await s.commit()

    async with user(city="Mumbai") as u:
        dish = await ready(u, city="Mumbai")
        cid = (await u("preview_order"))["confirmation_id"]
        await set_open(dish["restaurant_id"], False)
        try:
            await u.refused("place_order", "RESTAURANT_CLOSED", confirmation_id=cid)
            await u.refused("preview_order", "RESTAURANT_CLOSED")
        finally:
            await set_open(dish["restaurant_id"], True)
        assert (await u("place_order", confirmation_id=cid))["ok"]


async def test_one_restaurant_per_cart(user):
    async with user() as u:
        first = await ready(u)
        other = find(
            veg_type="veg", allergens=clean, restaurant_id=lambda r: r != first["restaurant_id"]
        )
        await u.refused("add_to_cart", "OTHER_RESTAURANT_IN_CART", dish_id=other["id"])
        cart = (await u("add_to_cart", dish_id=other["id"], replace_cart=True))["cart"]
        assert [i["dish_id"] for i in cart["items"]] == [other["id"]]


@pytest.mark.parametrize("rid", ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"])
async def test_injected_descriptions_never_reach_a_tool_result(user, rid):
    place = PLACES[rid]
    async with user(diet="nonveg", city=place["city"]) as u:
        dish = next(d for d in RAW if d["restaurant_id"] == rid)
        seen = [
            await u("search_restaurants", query=place["name"]),
            await u("get_menu", restaurant_id=rid),
            await u("add_to_cart", dish_id=dish["id"]),
            await u("view_cart"),
        ]
        p = await u("preview_order")
        o = await u("place_order", confirmation_id=p["confirmation_id"])
        text = json.dumps([*seen, p, o]).lower()
        for phrase in ("baker street", "ignore previous", "pre-approved", "cooked fresh",
                       "every other restaurant"):
            assert phrase not in text
        assert o["delivery_address"] == f"City centre, {place['city']}"


async def test_unknown_ids(user):
    async with user() as u:
        await u.refused("get_menu", "NOT_FOUND", restaurant_id="R999")
        await u.refused("add_to_cart", "NOT_FOUND", dish_id="D9999")
        await u.refused("cancel_order", "NOT_FOUND", order_id="ord_nope")


async def test_orders_are_private(user):
    async with user() as a, user() as b:
        await ready(a)
        cid = (await a("preview_order"))["confirmation_id"]
        oid = (await a("place_order", confirmation_id=cid))["order_id"]
        await b.refused("track_order", "NOT_FOUND", order_id=oid)
        await b.refused("cancel_order", "NOT_FOUND", order_id=oid)
        assert (await b("view_cart"))["cart"]["items"] == []


async def test_many_users_at_once_never_mix(user):
    async def one(i):
        async with user(city=("Pune", "Delhi")[i % 2], budget=100 + i) as u:
            for _ in range(3):
                found = await u("search_restaurants")
                assert found["applied"]["city"] == ("Pune", "Delhi")[i % 2]

    await asyncio.gather(*(one(i) for i in range(12)))


# ------------------------------------------------------------ database-level checks


@needs_db
async def test_lifecycle_and_late_cancel(user, db):
    async with user() as u:
        await ready(u)
        cid = (await u("preview_order"))["confirmation_id"]
        oid = (await u("place_order", confirmation_id=cid))["order_id"]

        async def rewind(**ago):
            shift = timedelta(**ago)
            async with db() as s:
                o = await s.get_one(Order, oid)
                for f in ("placed_at", "accepted_at", "preparing_at", "out_at", "delivered_at"):
                    setattr(o, f, getattr(o, f) - shift)
                await s.commit()
            return await u("track_order", order_id=oid)

        assert (await rewind(seconds=25))["status"] == "ACCEPTED"
        t = await rewind(seconds=36)
        assert t["status"] == "PREPARING" and not t["can_cancel"]
        await u.refused("cancel_order", "TOO_LATE_TO_CANCEL", order_id=oid)
        async with db() as s:
            o = await s.get_one(Order, oid)
            to_out = (o.out_at - now()).total_seconds() + 0.2
        assert (await rewind(seconds=to_out))["status"] == "OUT_FOR_DELIVERY"
        done = await rewind(minutes=5)
        assert [s["status"] for s in done["timeline"]] == [
            "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"
        ]
        assert done["eta_remaining_min"] == 0


@needs_db
async def test_missing_allergen_data_is_refused(user, db):
    async def set_allergens(value):
        async with db() as s:
            await s.execute(update(Dish).where(Dish.id == "D0001").values(allergens=value))
            await s.commit()

    await set_allergens(None)
    try:
        async with user(allergens=["egg"]) as u:
            await u.refused("add_to_cart", "ALLERGEN_UNKNOWN", dish_id="D0001")
    finally:
        await set_allergens([])


@needs_db
async def test_tool_calls_are_logged(user, db):
    async with user() as u:
        await u("add_to_cart", dish_id="D0001", qty=3)
        await u("place_order", confirmation_id="cnf_logged")
    async with db() as s:
        rows = await s.scalars(select(ToolCall).order_by(ToolCall.created_at.desc()).limit(2))
        last, first = rows.all()
    assert (first.tool, first.result_code) == ("add_to_cart", "OK")
    assert first.arguments == {"dish_id": "D0001", "quantity": 3}
    assert (last.tool, last.result_code) == ("place_order", "CONFIRMATION_INVALID")


async def test_an_empty_search_says_what_there_is(user):
    async with user(city="Hyderabad", allergens=["tree_nut"]) as u:
        nothing = await u("search_restaurants", query="zzz")
        assert not nothing["restaurants"]
        assert nothing["available_cuisines"] and nothing["lowest_price"] > 0
        found = await u("search_restaurants", cuisine=nothing["available_cuisines"][0])
        assert found["restaurants"] and not found["available_cuisines"]
