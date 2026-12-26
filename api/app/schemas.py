"""Shapes shared by the MCP tools and the REST API."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ErrorInfo(BaseModel):
    code: str
    message: str = Field(description="One plain sentence you can repeat to the user")
    hint: str | None = Field(None, description="What you, the assistant, should do next")
    details: dict[str, Any] = {}


class Envelope(BaseModel):
    ok: bool = True
    error: ErrorInfo | None = Field(None, description="Set only when ok is false")


class DishOut(BaseModel):
    dish_id: str
    name: str
    restaurant_id: str
    price: int
    diet: str = Field(description="veg, egg or nonveg")
    jain_ok: bool
    spice_level: int = Field(description="0 (mild) to 5 (very hot)")
    allergens: list[str]
    rating: float
    prep_minutes: int
    eta_min: int = Field(description="Minutes to the user's door: cooking plus travel")
    allowed: bool = Field(description="False when it breaks this user's diet or allergies")
    blocked_reasons: list[str] = []


class RestaurantOut(BaseModel):
    restaurant_id: str
    name: str
    cuisine: str
    rating: float
    price_band: int
    is_open: bool
    open_hours: str
    distance_km: float
    eta_min: int | None


class RestaurantHit(RestaurantOut):
    matching_dishes: list[DishOut] = []


class SearchResult(Envelope):
    restaurants: list[RestaurantHit] = []
    total_matching_dishes: int = 0
    excluded: dict[str, int] = Field({}, description="Dishes left out, counted by first reason")
    applied: dict[str, Any] = Field({}, description="Every filter used, profile rules included")
    available_cuisines: list[str] = Field(
        [], description="Only when nothing matched: cuisines this user can order now"
    )
    lowest_price: int | None = Field(
        None, description="Only when nothing matched: cheapest dish this user can order now"
    )


class MenuResult(Envelope):
    restaurant: RestaurantOut | None = None
    dishes: list[DishOut] = []
    blocked: dict[str, int] = {}


class CartLine(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int
    spice_level: int
    added_by: str | None = Field(
        None, description="In a group order: the friend who added this line. Null for your own."
    )


class CartIssue(BaseModel):
    dish_id: str | None
    code: str
    message: str


class CartRestaurant(BaseModel):
    restaurant_id: str
    name: str
    is_open: bool


class CartOut(BaseModel):
    restaurant: CartRestaurant | None = None
    items: list[CartLine] = []
    total: int = 0
    eta_min: int | None = None
    extra_allergens: list[str] = []
    issues: list[CartIssue] = Field([], description="Lines that can no longer be ordered")


class CartResult(Envelope):
    cart: CartOut | None = None


class BudgetInfo(BaseModel):
    stated_limit: int | None
    profile_budget: int | None
    over_profile_budget: bool


class PreviewResult(Envelope):
    confirmation_id: str | None = None
    expires_at: datetime | None = None
    expires_in_seconds: int | None = None
    cart: CartOut | None = None
    total: int | None = None
    eta_min: int | None = None
    delivery_address: str | None = None
    budget: BudgetInfo | None = None
    requires_second_confirmation: bool | None = None
    second_confirmation_reasons: list[str] = []
    next_step: str | None = None


class OrderLine(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int


class StatusAt(BaseModel):
    status: str
    at: datetime


class Point(BaseModel):
    lat: float
    lng: float


class OrderMap(BaseModel):
    """Where the order travels. The rider is simulated: a straight line between the two points,
    timed from `out_at` to `arrives_at`."""

    restaurant: Point
    home: Point
    out_at: datetime
    arrives_at: datetime
    rider: Point | None = Field(None, description="Set while the order is out for delivery")


class OrderResult(Envelope):
    order_id: str | None = None
    status: str | None = Field(
        None,
        description="PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY, DELIVERED or CANCELLED",
    )
    restaurant_name: str | None = None
    items: list[OrderLine] = []
    total: int | None = None
    eta_min: int | None = Field(None, description="Delivery estimate when the order was placed")
    eta_remaining_min: int | None = None
    delivery_address: str | None = None
    placed_at: datetime | None = None
    cancelled_at: datetime | None = None
    can_cancel: bool | None = None
    cancel_reason: str | None = None
    map: OrderMap | None = None
    delivery_note: str | None = Field(None, description="The person's note for the rider")
    rating: int | None = Field(None, description="1 to 5 stars, once the person has rated it")
    payment_method: str | None = Field(None, description="cod (pay the rider) or online")
    payment_status: str | None = Field(
        None, description="due, paid, refunded, refund_pending or not_charged"
    )
    timeline: list[StatusAt] = []
