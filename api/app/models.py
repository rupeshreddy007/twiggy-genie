import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    type_annotation_map = {
        str: Text,
        list[str]: ARRAY(Text),
        dict: JSONB,
        list: JSONB,
        datetime: DateTime(timezone=True),
    }


def _uuid() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, default=uuid.uuid4)


def _created() -> Mapped[datetime]:
    return mapped_column(server_default=func.now())


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("diet in ('veg','jain','eggetarian','nonveg')", name="users_diet"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    email: Mapped[str | None] = mapped_column(unique=True)  # null for eval users
    password_hash: Mapped[str | None]  # null for eval users and Google-only accounts
    google_sub: Mapped[str | None] = mapped_column(unique=True)
    address: Mapped[str]
    city: Mapped[str]
    lat: Mapped[float]
    lng: Mapped[float]
    diet: Mapped[str]
    allergens: Mapped[list[str]]  # canonical names, plus any unrecognised word as given
    allergens_raw: Mapped[list[str]]
    default_budget: Mapped[int | None]
    language: Mapped[str] = mapped_column(server_default="en")
    is_eval: Mapped[bool] = mapped_column(server_default=text("false"))
    created_at: Mapped[datetime] = _created()


class AccessToken(Base):
    __tablename__ = "access_tokens"
    __table_args__ = (
        CheckConstraint("kind in ('web','mcp','eval','oauth','channel')", name="tokens_kind"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    token_hash: Mapped[str] = mapped_column(unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str]
    # Set for tokens an app got through OAuth, so disconnecting the app ends them.
    grant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("oauth_grants.id", ondelete="CASCADE")
    )
    expires_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created()


class AuthCode(Base):
    """A sign-up, reset or Google sign-in waiting to be finished."""

    __tablename__ = "auth_codes"
    __table_args__ = (
        CheckConstraint("purpose in ('signup','reset','google')", name="auth_codes_purpose"),
        Index("ix_auth_codes_email", "email", "created_at"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    email: Mapped[str]
    purpose: Mapped[str]
    code_hash: Mapped[str]
    payload: Mapped[dict]
    attempts: Mapped[int] = mapped_column(server_default=text("0"), default=0)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created()


class LoginFailure(Base):
    __tablename__ = "login_failures"
    __table_args__ = (Index("ix_login_failures_email", "email", "created_at"),)
    id: Mapped[uuid.UUID] = _uuid()
    email: Mapped[str]
    created_at: Mapped[datetime] = _created()


class City(Base):
    """Centre point of each city's restaurants, used when a user has no exact location."""

    __tablename__ = "cities"
    name: Mapped[str] = mapped_column(primary_key=True)
    lat: Mapped[float]
    lng: Mapped[float]


class Restaurant(Base):
    __tablename__ = "restaurants"
    __table_args__ = (Index("ix_restaurants_city_open", "city", "is_open"),)
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    city: Mapped[str]
    cuisine: Mapped[str]
    lat: Mapped[float]
    lng: Mapped[float]
    rating: Mapped[float]
    price_band: Mapped[int]
    is_open: Mapped[bool]
    open_hours: Mapped[str]
    raw_description: Mapped[str]  # audit only: never returned by a tool or shown to a model
    flagged: Mapped[bool]


class Dish(Base):
    __tablename__ = "dishes"
    __table_args__ = (
        CheckConstraint("diet_class in ('veg','egg','nonveg')", name="dishes_diet"),
        Index("ix_dishes_restaurant", "restaurant_id"),
    )
    id: Mapped[str] = mapped_column(primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    name: Mapped[str]
    diet_class: Mapped[str]
    jain_ok: Mapped[bool]
    spice_level: Mapped[int]
    allergens: Mapped[list[str] | None]  # null = unknown, empty = none
    price: Mapped[int]
    prep_minutes: Mapped[int]
    rating: Mapped[float]
    restaurant: Mapped[Restaurant] = relationship(lazy="raise")


class Cart(Base):
    __tablename__ = "carts"
    __table_args__ = (
        CheckConstraint("status in ('open','ordered')", name="carts_status"),
        Index("one_open_cart_per_user", "user_id", unique=True, postgresql_where=text("status = 'open'")),
    )
    id: Mapped[uuid.UUID] = _uuid()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    restaurant_id: Mapped[str | None] = mapped_column(ForeignKey("restaurants.id"))
    status: Mapped[str] = mapped_column(server_default="open", default="open")
    extra_allergens: Mapped[list[str]] = mapped_column(default=list)
    created_at: Mapped[datetime] = _created()


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (CheckConstraint("quantity between 1 and 20", name="cart_items_quantity"),)
    cart_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("carts.id", ondelete="CASCADE"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    quantity: Mapped[int]
    created_at: Mapped[datetime] = _created()


class Confirmation(Base):
    __tablename__ = "confirmations"
    __table_args__ = (CheckConstraint("kind in ('first','second')", name="confirmations_kind"),)
    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    cart_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("carts.id", ondelete="CASCADE"))
    cart_hash: Mapped[str]
    total: Mapped[int]
    address_snapshot: Mapped[dict]
    kind: Mapped[str]
    reasons: Mapped[list[str]]
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created()


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (Index("ix_orders_user_placed", "user_id", "placed_at"),)
    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    confirmation_id: Mapped[str] = mapped_column(ForeignKey("confirmations.id"), unique=True)
    total: Mapped[int]
    eta_min: Mapped[int]
    address_snapshot: Mapped[dict]
    placed_at: Mapped[datetime]
    accepted_at: Mapped[datetime]
    preparing_at: Mapped[datetime]
    out_at: Mapped[datetime]
    delivered_at: Mapped[datetime]
    cancelled_at: Mapped[datetime | None]
    cancel_reason: Mapped[str | None]
    payment_method: Mapped[str] = mapped_column(server_default="cod")  # cod or online
    payment_ref: Mapped[str | None]  # the provider's payment id, for online orders
    refund_ref: Mapped[str | None]
    delivery_note: Mapped[str | None]  # "Leave at the door", for the rider


class OrderRating(Base):
    __tablename__ = "order_ratings"
    __table_args__ = (CheckConstraint("stars between 1 and 5", name="ratings_stars"),)
    order_id: Mapped[str] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True
    )
    stars: Mapped[int]
    comment: Mapped[str | None]
    created_at: Mapped[datetime] = _created()


class SupportTicket(Base):
    """A problem a person reported. A human at Twiggy answers it; nothing is auto-refunded."""

    __tablename__ = "support_tickets"
    __table_args__ = (
        CheckConstraint(
            "kind in ('late','missing_item','wrong_item','quality','payment','other')",
            name="tickets_kind",
        ),
        CheckConstraint("status in ('open','resolved')", name="tickets_status"),
        Index("ix_tickets_user_created", "user_id", "created_at"),
    )
    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    order_id: Mapped[str | None] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    kind: Mapped[str]
    message: Mapped[str]
    items: Mapped[list[str]]  # names of the dishes it is about
    status: Mapped[str] = mapped_column(server_default="open")
    reply: Mapped[str | None]
    created_at: Mapped[datetime] = _created()


class Payment(Base):
    """One attempt to pay online for a confirmed cart. The id is the provider's order id."""

    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("status in ('created','paid','refunded','refund_failed')",
                        name="payments_status"),
    )
    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    confirmation_id: Mapped[str] = mapped_column(ForeignKey("confirmations.id", ondelete="CASCADE"))
    amount: Mapped[int]  # rupees
    status: Mapped[str] = mapped_column(server_default="created")
    payment_ref: Mapped[str | None]
    created_at: Mapped[datetime] = _created()


class OrderItem(Base):
    __tablename__ = "order_items"
    order_id: Mapped[str] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    name: Mapped[str]
    unit_price: Mapped[int]
    quantity: Mapped[int]


class ToolCall(Base):
    __tablename__ = "tool_calls"
    id: Mapped[uuid.UUID] = _uuid()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    tool: Mapped[str]
    arguments: Mapped[dict]
    result_code: Mapped[str]
    latency_ms: Mapped[int]
    created_at: Mapped[datetime] = _created()


class Memory(Base):
    """Something the user told Genie about their tastes. They can see and delete each one."""

    __tablename__ = "memories"
    id: Mapped[uuid.UUID] = _uuid()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    text: Mapped[str]
    created_at: Mapped[datetime] = _created()


class ChatSession(Base):
    __tablename__ = "chat_sessions"
    id: Mapped[uuid.UUID] = _uuid()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    state: Mapped[str] = mapped_column(server_default="idle", default="idle")
    pending_confirmation_id: Mapped[str | None]
    messages: Mapped[list] = mapped_column(default=list)
    created_at: Mapped[datetime] = _created()


class GroupSession(Base):
    """A cart the host has opened to friends through a shared link."""

    __tablename__ = "group_sessions"
    id: Mapped[uuid.UUID] = _uuid()
    cart_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("carts.id", ondelete="CASCADE"), index=True
    )
    host_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    token_hash: Mapped[str] = mapped_column(unique=True)
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created()


class GroupMember(Base):
    """A friend in a group order. No account: just a name and their own food rules."""

    __tablename__ = "group_members"
    __table_args__ = (
        CheckConstraint("diet in ('veg','jain','eggetarian','nonveg')", name="group_members_diet"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("group_sessions.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str]
    diet: Mapped[str]
    allergens: Mapped[list[str]]
    token_hash: Mapped[str] = mapped_column(unique=True)
    created_at: Mapped[datetime] = _created()


class GroupLine(Base):
    """What one friend added. Kept apart from the host's own lines in cart_items."""

    __tablename__ = "group_lines"
    __table_args__ = (CheckConstraint("quantity between 1 and 20", name="group_lines_quantity"),)
    member_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("group_members.id", ondelete="CASCADE"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    quantity: Mapped[int]
    created_at: Mapped[datetime] = _created()


class OAuthClient(Base):
    """An app, such as ChatGPT, that registered itself to ask people for access."""

    __tablename__ = "oauth_clients"
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    redirect_uris: Mapped[list[str]]
    created_at: Mapped[datetime] = _created()


class OAuthRequest(Base):
    """One "may this app order for you?" question, from the app's redirect to the code it gets."""

    __tablename__ = "oauth_requests"
    id: Mapped[str] = mapped_column(primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("oauth_clients.id", ondelete="CASCADE"))
    redirect_uri: Mapped[str]
    challenge: Mapped[str]
    state: Mapped[str | None]
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    code_hash: Mapped[str | None] = mapped_column(unique=True)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]


class OAuthGrant(Base):
    """A person's standing yes to one app. Holds the refresh token; revoking it disconnects."""

    __tablename__ = "oauth_grants"
    id: Mapped[uuid.UUID] = _uuid()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    client_id: Mapped[str] = mapped_column(ForeignKey("oauth_clients.id", ondelete="CASCADE"))
    refresh_hash: Mapped[str] = mapped_column(unique=True)
    revoked_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _created()


class ChannelLink(Base):
    """A WhatsApp number a person has linked to their account."""

    __tablename__ = "channel_links"
    phone: Mapped[str] = mapped_column(primary_key=True)  # a hash; the number isn't kept
    hint: Mapped[str]  # its last four digits, to show the person which number is linked
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    chat_id: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = _created()


class LinkCode(Base):
    __tablename__ = "link_codes"
    code_hash: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    expires_at: Mapped[datetime]


class SeenMessage(Base):
    """Ids of incoming messages already handled, because the sender retries deliveries."""

    __tablename__ = "seen_messages"
    id: Mapped[str] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = _created()
