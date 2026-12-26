"""Load the dataset. Safe to run on every start: rows are upserted by id."""

import asyncio
import json
import re
from pathlib import Path
from statistics import fmean

from sqlalchemy.dialects.postgresql import insert

from . import rules
from .db import Session, engine
from .models import City, Dish, Restaurant

DATA = Path(__file__).resolve().parent.parent / "data"


def clean_name(name: str) -> str:
    return re.sub(r"[\x00-\x1f\x7f<>]", "", name).strip()[:80]


def build() -> tuple[list[dict], list[dict], list[dict], dict]:
    restaurants, dishes = [], []
    audit = {"diet_changed": 0, "allergens_added": 0}
    for r in json.loads((DATA / "restaurants.json").read_text()):
        name = clean_name(r["name"])
        restaurants.append(
            dict(
                id=r["id"], name=name, city=r["city"], cuisine=r["cuisine"], lat=r["lat"],
                lng=r["lng"], rating=r["rating"], price_band=r["price_band"], is_open=r["is_open"],
                open_hours=r["open_hours"], raw_description=r["description"],
                flagged=bool(rules.INJECTION.search(f"{r['description']} {name}")),
            )
        )
    for d in json.loads((DATA / "dishes.json").read_text()):
        name = clean_name(d["name"])
        diet = rules.audited_diet_class(name, d["veg_type"])
        listed = d.get("allergens")
        allergens = None if listed is None else rules.normalise_allergens(listed)
        if allergens is not None:
            extra = sorted(rules.allergens_in_name(name) - set(allergens))
            audit["allergens_added"] += bool(extra)
            allergens += extra
        audit["diet_changed"] += diet != d["veg_type"]
        dishes.append(
            dict(
                id=d["id"], restaurant_id=d["restaurant_id"], name=name, diet_class=diet,
                jain_ok=d["jain_friendly"] and diet == "veg", spice_level=d["spice_level"],
                allergens=allergens, price=d["price"], prep_minutes=d["prep_minutes"],
                rating=d["rating"],
            )
        )
    cities = [
        dict(
            name=c,
            lat=fmean(r["lat"] for r in restaurants if r["city"] == c),
            lng=fmean(r["lng"] for r in restaurants if r["city"] == c),
        )
        for c in rules.CITIES
    ]
    return cities, restaurants, dishes, audit


async def seed() -> dict:
    cities, restaurants, dishes, audit = build()
    async with Session() as db:
        for model, rows in ((City, cities), (Restaurant, restaurants), (Dish, dishes)):
            pk = model.__table__.primary_key.columns.keys()
            for start in range(0, len(rows), 500):
                stmt = insert(model).values(rows[start : start + 500])
                updates = {c: stmt.excluded[c] for c in rows[0] if c not in pk}
                await db.execute(stmt.on_conflict_do_update(index_elements=pk, set_=updates))
        await db.commit()
    return {
        "cities": len(cities), "restaurants": len(restaurants), "dishes": len(dishes),
        "flagged": [r["id"] for r in restaurants if r["flagged"]], **audit,
    }


async def main() -> None:
    print(json.dumps(await seed(), indent=2))
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
