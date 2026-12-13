from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

VISIBILITY_PUBLIC = "public"
VISIBILITY_RESTRICTED = "restricted"
VISIBILITY_PRIVATE = "private"
VISIBILITIES = (VISIBILITY_PUBLIC, VISIBILITY_RESTRICTED, VISIBILITY_PRIVATE)

ROLE_ADMIN = "admin"
ROLE_MANAGER = "manager"
BUSINESS_ROLES = (ROLE_ADMIN, ROLE_MANAGER)

LISTING_PHYSICAL = "physical"
LISTING_DIGITAL = "digital"
LISTING_APPOINTMENT = "appointment"
LISTING_COMMISSION = "commission"
LISTING_KINDS = (LISTING_PHYSICAL, LISTING_DIGITAL, LISTING_APPOINTMENT, LISTING_COMMISSION)

PAYMENT_UNPAID = "unpaid"
PAYMENT_SIMULATED = "simulated"
PAYMENT_RECORDED = "recorded"


class ShopCategory(Base):
    __tablename__ = "shop_categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    physical_ship: Mapped[bool] = mapped_column(Boolean, default=True)
    pickup: Mapped[bool] = mapped_column(Boolean, default=True)
    min_qty_pricing: Mapped[bool] = mapped_column(Boolean, default=False)
    variants: Mapped[bool] = mapped_column(Boolean, default=False)
    inventory: Mapped[bool] = mapped_column(Boolean, default=False)
    digital_delivery: Mapped[bool] = mapped_column(Boolean, default=False)
    booking: Mapped[bool] = mapped_column(Boolean, default=False)
    custom_quote: Mapped[bool] = mapped_column(Boolean, default=False)
    recurring: Mapped[bool] = mapped_column(Boolean, default=False)

    businesses: Mapped[list["Business"]] = relationship(back_populates="category")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    is_platform_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    business_id: Mapped[int | None] = mapped_column(ForeignKey("businesses.id"), nullable=True, index=True)
    business_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    preferred_contact_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    preferred_contact_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    business: Mapped["Business | None"] = relationship(back_populates="users", foreign_keys=[business_id])
    orders_placed: Mapped[list["Order"]] = relationship(back_populates="buyer", foreign_keys="Order.buying_user_id")

    @property
    def is_business_admin(self) -> bool:
        return bool(self.business_id and self.business_role == ROLE_ADMIN)

    @property
    def is_business_manager(self) -> bool:
        return bool(self.business_id and self.business_role in BUSINESS_ROLES)

    @property
    def is_admin(self) -> bool:
        """Back-compat alias used by a few templates."""
        return self.is_platform_admin


class Business(Base):
    __tablename__ = "businesses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(160), unique=True)
    slug: Mapped[str] = mapped_column(String(180), unique=True, index=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("shop_categories.id"), index=True)
    email: Mapped[str] = mapped_column(String(255))
    preferred_contact_type: Mapped[str] = mapped_column(String(32))
    preferred_contact_value: Mapped[str] = mapped_column(String(255))
    notes: Mapped[str] = mapped_column(Text, default="")
    hours_text: Mapped[str] = mapped_column(Text, default="")
    pickup_note: Mapped[str] = mapped_column(Text, default="")
    allow_unpaid_orders: Mapped[bool] = mapped_column(Boolean, default=True)
    simulated_payment_label: Mapped[str] = mapped_column(
        String(160), default="Business card on file (simulated)"
    )
    shipping_flat_cost: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("8.50"))
    logo_url: Mapped[str | None] = mapped_column(String(320), nullable=True)
    banner_url: Mapped[str | None] = mapped_column(String(320), nullable=True)
    instagram_url: Mapped[str] = mapped_column(String(320), default="")
    facebook_url: Mapped[str] = mapped_column(String(320), default="")
    tiktok_url: Mapped[str] = mapped_column(String(320), default="")
    whatsapp_url: Mapped[str] = mapped_column(String(320), default="")
    youtube_url: Mapped[str] = mapped_column(String(320), default="")
    x_url: Mapped[str] = mapped_column(String(320), default="")
    website_url: Mapped[str] = mapped_column(String(320), default="")
    # stripe_account_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # stripe_charge_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    SOCIAL_NETWORKS = (
        ("instagram_url", "Instagram"),
        ("facebook_url", "Facebook"),
        ("tiktok_url", "TikTok"),
        ("whatsapp_url", "WhatsApp"),
        ("youtube_url", "YouTube"),
        ("x_url", "X"),
        ("website_url", "Sitio web"),
    )

    category: Mapped[ShopCategory] = relationship(back_populates="businesses")
    users: Mapped[list[User]] = relationship(back_populates="business", foreign_keys="User.business_id")
    catalogs: Mapped[list["Catalog"]] = relationship(back_populates="business", cascade="all, delete-orphan")
    restricted_buyers: Mapped[list["BusinessRestrictedBuyer"]] = relationship(
        back_populates="seller",
        foreign_keys="BusinessRestrictedBuyer.seller_id",
        cascade="all, delete-orphan",
    )
    incoming_orders: Mapped[list["Order"]] = relationship(
        back_populates="seller", foreign_keys="Order.selling_business_id"
    )
    outgoing_recurring: Mapped[list["RecurringOrder"]] = relationship(
        back_populates="buyer_business", foreign_keys="RecurringOrder.buying_business_id"
    )

    @property
    def restricted_buyer_ids(self) -> list[int]:
        return [row.buyer_business_id for row in self.restricted_buyers]

    @staticmethod
    def _instagram_handle(url: str) -> str | None:
        text = url.strip().rstrip("/")
        lowered = text.lower()
        markers = ("instagram.com/", "instagr.am/")
        for marker in markers:
            idx = lowered.find(marker)
            if idx < 0:
                continue
            rest = text[idx + len(marker) :].lstrip("/")
            handle = rest.split("/", 1)[0].split("?", 1)[0].strip()
            if handle and handle.lower() not in {"p", "reel", "reels", "stories", "explore"}:
                return handle.lstrip("@")
        if text.startswith("@") and " " not in text:
            return text[1:]
        return None

    @property
    def socials(self) -> list[dict]:
        items = []
        for key, label in self.SOCIAL_NETWORKS:
            url = (getattr(self, key) or "").strip()
            if not url:
                continue
            display = label
            if key == "instagram_url":
                handle = self._instagram_handle(url)
                if handle:
                    display = f"Instagram @{handle}"
            items.append({"key": key, "label": display, "url": url})
        return items


class BusinessRestrictedBuyer(Base):
    __tablename__ = "business_restricted_buyers"
    __table_args__ = (UniqueConstraint("seller_id", "buyer_business_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    seller_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    buyer_business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)

    seller: Mapped[Business] = relationship(back_populates="restricted_buyers", foreign_keys=[seller_id])
    buyer: Mapped[Business] = relationship(foreign_keys=[buyer_business_id])


DEFAULT_MARKETPLACE_TAGLINE = (
    "Mercado en línea de emprendedores de Tijuana. "
    "Si te interesa ser parte de este proyecto, comunícate con nosotros."
)
DEFAULT_SEO_TITLE = "Plaza | Mercado local de Tijuana"
DEFAULT_SEO_DESCRIPTION = (
    "Mercado en línea de emprendedores de Tijuana. "
    "Si te interesa ser parte de este proyecto, comunícate con nosotros."
)


class SystemSettings(Base):
    __tablename__ = "system_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    marketplace_tagline: Mapped[str] = mapped_column(String(255), default=DEFAULT_MARKETPLACE_TAGLINE)
    seo_title: Mapped[str] = mapped_column(String(160), default=DEFAULT_SEO_TITLE)
    seo_description: Mapped[str] = mapped_column(String(320), default=DEFAULT_SEO_DESCRIPTION)


class Catalog(Base):
    __tablename__ = "catalogs"
    __table_args__ = (UniqueConstraint("business_id", "slug"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    name: Mapped[str] = mapped_column(String(160))
    slug: Mapped[str] = mapped_column(String(180), index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    visibility: Mapped[str] = mapped_column(String(32), default=VISIBILITY_PUBLIC, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    seo_title: Mapped[str | None] = mapped_column(String(160), nullable=True)
    seo_description: Mapped[str | None] = mapped_column(String(320), nullable=True)

    business: Mapped[Business] = relationship(back_populates="catalogs")
    listings: Mapped[list["Listing"]] = relationship(back_populates="catalog", cascade="all, delete-orphan")


class Listing(Base):
    __tablename__ = "listings"
    __table_args__ = (UniqueConstraint("catalog_id", "slug"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    catalog_id: Mapped[int] = mapped_column(ForeignKey("catalogs.id"), index=True)
    name: Mapped[str] = mapped_column(String(160))
    slug: Mapped[str] = mapped_column(String(180), index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[str] = mapped_column(String(32), default=LISTING_PHYSICAL)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    min_order_qty: Mapped[int] = mapped_column(Integer, default=1)
    preferential_after_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    preferential_unit_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    stock: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    digital_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_url: Mapped[str | None] = mapped_column(String(320), nullable=True)
    lead_time_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    catalog: Mapped[Catalog] = relationship(back_populates="listings")
    variants: Mapped[list["ListingVariant"]] = relationship(
        back_populates="listing", cascade="all, delete-orphan"
    )


class ListingVariant(Base):
    __tablename__ = "listing_variants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    sku: Mapped[str] = mapped_column(String(80), default="")
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    stock: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    listing: Mapped[Listing] = relationship(back_populates="variants")


class RecurringOrder(Base):
    __tablename__ = "recurring_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    buying_business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    selling_business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(160))
    weekday: Mapped[int] = mapped_column(Integer)
    wants_shipping: Mapped[bool] = mapped_column(Boolean, default=False)
    pay_later: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str] = mapped_column(Text, default="")
    skip_next: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_run_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    buyer_business: Mapped[Business] = relationship(
        back_populates="outgoing_recurring", foreign_keys=[buying_business_id]
    )
    seller_business: Mapped[Business] = relationship(foreign_keys=[selling_business_id])
    created_by: Mapped[User] = relationship()
    items: Mapped[list["RecurringItem"]] = relationship(
        back_populates="recurring", cascade="all, delete-orphan"
    )
    generated_orders: Mapped[list["Order"]] = relationship(
        back_populates="recurring", foreign_keys="Order.recurring_id"
    )


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_ref: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    buying_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    buying_business_id: Mapped[int | None] = mapped_column(ForeignKey("businesses.id"), nullable=True, index=True)
    selling_business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    payment_status: Mapped[str] = mapped_column(String(32), default=PAYMENT_UNPAID)
    pay_later: Mapped[bool] = mapped_column(Boolean, default=False)
    wants_shipping: Mapped[bool] = mapped_column(Boolean, default=False)
    shipping_cost: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0"))
    subtotal: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0"))
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0"))
    contact_type: Mapped[str] = mapped_column(String(32))
    contact_value: Mapped[str] = mapped_column(String(255))
    notes: Mapped[str] = mapped_column(Text, default="")
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recurring_id: Mapped[int | None] = mapped_column(ForeignKey("recurring_orders.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    buyer: Mapped[User] = relationship(back_populates="orders_placed", foreign_keys=[buying_user_id])
    buyer_business: Mapped[Business | None] = relationship(foreign_keys=[buying_business_id])
    seller: Mapped[Business] = relationship(back_populates="incoming_orders", foreign_keys=[selling_business_id])
    items: Mapped[list["OrderItem"]] = relationship(back_populates="order", cascade="all, delete-orphan")
    payments: Mapped[list["Payment"]] = relationship(back_populates="order", cascade="all, delete-orphan")
    recurring: Mapped[RecurringOrder | None] = relationship(
        back_populates="generated_orders", foreign_keys=[recurring_id]
    )

    @property
    def selling_business_name(self) -> str:
        return self.seller.name if self.seller is not None else ""

    @property
    def selling_business_slug(self) -> str:
        return self.seller.slug if self.seller is not None else ""

    @property
    def buying_business_name(self) -> str | None:
        return self.buyer_business.name if self.buyer_business is not None else None

    @property
    def buying_business_slug(self) -> str | None:
        return self.buyer_business.slug if self.buyer_business is not None else None


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    listing_id: Mapped[int | None] = mapped_column(
        ForeignKey("listings.id", ondelete="SET NULL"), nullable=True
    )
    listing_name: Mapped[str] = mapped_column(String(160))
    variant_id: Mapped[int | None] = mapped_column(ForeignKey("listing_variants.id", ondelete="SET NULL"), nullable=True)
    variant_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    min_order_qty: Mapped[int] = mapped_column(Integer)
    preferential_after_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    preferential_unit_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    line_total: Mapped[Decimal] = mapped_column(Numeric(10, 2))

    order: Mapped[Order] = relationship(back_populates="items")


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    status: Mapped[str] = mapped_column(String(32), default="simulated")
    provider: Mapped[str] = mapped_column(String(32), default="simulated")
    payer_label: Mapped[str] = mapped_column(String(160))
    stripe_payment_intent_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    order: Mapped[Order] = relationship(back_populates="payments")


class RecurringItem(Base):
    __tablename__ = "recurring_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    recurring_id: Mapped[int] = mapped_column(ForeignKey("recurring_orders.id"), index=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id"))
    quantity: Mapped[int] = mapped_column(Integer)
    variant_id: Mapped[int | None] = mapped_column(ForeignKey("listing_variants.id"), nullable=True)

    recurring: Mapped[RecurringOrder] = relationship(back_populates="items")
    listing: Mapped[Listing] = relationship()


class CommissionRequest(Base):
    __tablename__ = "commission_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id"), index=True)
    buying_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    buying_business_id: Mapped[int | None] = mapped_column(ForeignKey("businesses.id"), nullable=True)
    selling_business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    brief: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default="requested", index=True)
    quoted_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    pay_later: Mapped[bool] = mapped_column(Boolean, default=False)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    listing: Mapped[Listing] = relationship()
    buyer: Mapped[User] = relationship()


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"
    __table_args__ = (UniqueConstraint("endpoint"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    endpoint: Mapped[str] = mapped_column(Text)
    p256dh: Mapped[str] = mapped_column(String(255))
    auth: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    user: Mapped[User] = relationship()


class InAppNotice(Base):
    __tablename__ = "in_app_notices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    message: Mapped[str] = mapped_column(Text)
    dismissed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    user: Mapped[User] = relationship()


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(80), index=True)
    entity_type: Mapped[str] = mapped_column(String(80))
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Checkout(Base):
    __tablename__ = "plaza_checkouts"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    session_id: Mapped[str] = mapped_column(String(255), unique=True)
    url: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(24), default="open")


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    business_id: Mapped[int | None] = mapped_column()
    category: Mapped[str]
    title: Mapped[str]
    body: Mapped[str]
    url: Mapped[str]
    unread: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PushMute(Base):
    __tablename__ = "push_mutes"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    category: Mapped[str] = mapped_column(primary_key=True)


class PushDelivery(Base):
    __tablename__ = "push_deliveries"

    alert_id: Mapped[int] = mapped_column(ForeignKey("alerts.id", ondelete="CASCADE"), primary_key=True)
    subscription_id: Mapped[int] = mapped_column(ForeignKey("push_subscriptions.id", ondelete="CASCADE"), primary_key=True)
    attempts: Mapped[int] = mapped_column(default=0)
    due: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class OrderReminder(Base):
    __tablename__ = "order_reminders"

    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True)
    kind: Mapped[str] = mapped_column(primary_key=True)
    due: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
