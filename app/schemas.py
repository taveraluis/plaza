from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_serializer, field_validator

from app.config import get_settings


def absolute_media_url(value: str | None) -> str | None:
    if not value:
        return value
    if value.startswith(("http://", "https://")):
        return value
    base = get_settings().public_base_url.rstrip("/")
    path = value if value.startswith("/") else f"/{value}"
    return f"{base}{path}"


class TokenOut(BaseModel):
    access_token: str = Field(description="JWT. Also stored in an HttpOnly cookie for the website.")
    token_type: str = "bearer"


class RegisterIn(BaseModel):
    username: str = Field(min_length=3, max_length=80, description="Public login name. No email required.")
    password: str = Field(min_length=8, max_length=128)
    preferred_contact_type: str | None = Field(default=None)
    preferred_contact_value: str | None = Field(default=None, max_length=255)


class LoginIn(BaseModel):
    username: str
    password: str


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)
    new_password_confirm: str = Field(min_length=8, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    is_platform_admin: bool
    is_active: bool
    business_id: int | None
    business_role: str | None
    preferred_contact_type: str | None
    preferred_contact_value: str | None
    created_at: datetime


class UserUpdateIn(BaseModel):
    username: str | None = Field(default=None, min_length=3, max_length=80)
    password: str | None = Field(default=None, min_length=8, max_length=128)
    is_platform_admin: bool | None = None
    is_active: bool | None = None
    business_id: int | None = None
    business_role: str | None = None
    preferred_contact_type: str | None = None
    preferred_contact_value: str | None = None


class BusinessUserCreateIn(BaseModel):
    username: str = Field(min_length=3, max_length=80)
    password: str = Field(min_length=8, max_length=128)
    business_role: str = "manager"
    preferred_contact_type: str | None = None
    preferred_contact_value: str | None = None


class BusinessUserRoleIn(BaseModel):
    business_role: str


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    name: str
    physical_ship: bool
    pickup: bool
    min_qty_pricing: bool
    variants: bool
    inventory: bool
    digital_delivery: bool
    booking: bool
    custom_quote: bool
    recurring: bool


class BusinessIn(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    slug: str | None = None
    category_id: int
    email: EmailStr
    preferred_contact_type: str
    preferred_contact_value: str = Field(min_length=2, max_length=255)
    notes: str = ""
    allow_unpaid_orders: bool = True
    simulated_payment_label: str = "Business card on file (simulated)"
    shipping_flat_cost: Decimal = Decimal("8.50")
    admin_username: str = Field(min_length=3, max_length=80)
    admin_password: str = Field(min_length=8, max_length=128)
    restricted_buyer_ids: list[int] = Field(default_factory=list)


class BusinessUpdateIn(BaseModel):
    name: str | None = None
    slug: str | None = None
    category_id: int | None = None
    email: EmailStr | None = None
    preferred_contact_type: str | None = None
    preferred_contact_value: str | None = None
    notes: str | None = None
    allow_unpaid_orders: bool | None = None
    simulated_payment_label: str | None = None
    shipping_flat_cost: Decimal | None = None
    restricted_buyer_ids: list[int] | None = None


class BusinessPaymentIn(BaseModel):
    simulated_payment_label: str | None = None
    allow_unpaid_orders: bool | None = None
    shipping_flat_cost: Decimal | None = None


class BusinessProfileIn(BaseModel):
    notes: str | None = None
    hours_text: str | None = None
    pickup_note: str | None = None
    instagram_url: str | None = Field(default=None, max_length=320)
    facebook_url: str | None = Field(default=None, max_length=320)
    tiktok_url: str | None = Field(default=None, max_length=320)
    whatsapp_url: str | None = Field(default=None, max_length=320)
    youtube_url: str | None = Field(default=None, max_length=320)
    x_url: str | None = Field(default=None, max_length=320)
    website_url: str | None = Field(default=None, max_length=320)

    @field_validator(
        "instagram_url",
        "facebook_url",
        "tiktok_url",
        "youtube_url",
        "x_url",
        "website_url",
    )
    @classmethod
    def normalize_public_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        if not text:
            return ""
        if not text.lower().startswith(("http://", "https://")):
            text = "https://" + text
        return text[:320]

    @field_validator("whatsapp_url")
    @classmethod
    def normalize_whatsapp(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        if not text:
            return ""
        if text.lower().startswith(("http://", "https://")):
            return text[:320]
        digits = "".join(ch for ch in text if ch.isdigit())
        if len(digits) >= 10:
            return f"https://wa.me/{digits}"[:320]
        if not text.lower().startswith(("http://", "https://")):
            text = "https://" + text
        return text[:320]


class AllowlistIn(BaseModel):
    restricted_buyer_ids: list[int]


class BusinessOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    category_id: int
    email: EmailStr
    preferred_contact_type: str
    preferred_contact_value: str
    notes: str
    hours_text: str = ""
    pickup_note: str = ""
    allow_unpaid_orders: bool
    simulated_payment_label: str
    shipping_flat_cost: Decimal
    logo_url: str | None = None
    banner_url: str | None = None
    instagram_url: str = ""
    facebook_url: str = ""
    tiktok_url: str = ""
    whatsapp_url: str = ""
    youtube_url: str = ""
    x_url: str = ""
    website_url: str = ""
    created_at: datetime
    restricted_buyer_ids: list[int] = []


class ListingVariantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    listing_id: int
    name: str
    sku: str
    unit_price: Decimal | None
    stock: int | None
    is_active: bool


class ListingVariantIn(BaseModel):
    name: str
    sku: str = ""
    unit_price: Decimal | None = None
    stock: int | None = None
    is_active: bool = True


class ListingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    catalog_id: int
    name: str
    slug: str
    description: str
    kind: str
    unit_price: Decimal
    min_order_qty: int
    preferential_after_qty: int | None
    preferential_unit_price: Decimal | None
    stock: int | None
    duration_minutes: int | None
    digital_note: str | None
    image_url: str | None
    lead_time_hours: int | None
    is_active: bool
    variants: list[ListingVariantOut] = []

    @field_serializer("image_url")
    def _absolute_image(self, value: str | None) -> str | None:
        return absolute_media_url(value)


class ListingIn(BaseModel):
    catalog_id: int
    name: str
    slug: str | None = None
    description: str = ""
    kind: str = "physical"
    unit_price: Decimal
    min_order_qty: int = 1
    preferential_after_qty: int | None = None
    preferential_unit_price: Decimal | None = None
    stock: int | None = None
    duration_minutes: int | None = None
    digital_note: str | None = None
    image_url: str | None = None
    lead_time_hours: int | None = None
    is_active: bool = True


class ListingUpdateIn(BaseModel):
    catalog_id: int | None = None
    name: str | None = None
    slug: str | None = None
    description: str | None = None
    kind: str | None = None
    unit_price: Decimal | None = None
    min_order_qty: int | None = None
    preferential_after_qty: int | None = None
    preferential_unit_price: Decimal | None = None
    stock: int | None = None
    duration_minutes: int | None = None
    digital_note: str | None = None
    image_url: str | None = None
    lead_time_hours: int | None = None
    is_active: bool | None = None


class CatalogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    business_id: int
    name: str
    slug: str
    description: str
    visibility: str
    is_active: bool
    seo_title: str | None
    seo_description: str | None
    listings: list[ListingOut] = []


class CatalogIn(BaseModel):
    name: str
    slug: str | None = None
    description: str = ""
    visibility: str = "public"
    is_active: bool = True
    seo_title: str | None = None
    seo_description: str | None = None


class CatalogUpdateIn(BaseModel):
    name: str | None = None
    slug: str | None = None
    description: str | None = None
    visibility: str | None = None
    is_active: bool | None = None
    seo_title: str | None = None
    seo_description: str | None = None


class CategoryBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    name: str


class ShopOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    category_id: int
    category: CategoryBrief
    notes: str
    hours_text: str = ""
    pickup_note: str = ""
    allow_unpaid_orders: bool
    shipping_flat_cost: Decimal
    logo_url: str | None = None
    banner_url: str | None = None
    instagram_url: str = ""
    facebook_url: str = ""
    tiktok_url: str = ""
    whatsapp_url: str = ""
    youtube_url: str = ""
    x_url: str = ""
    website_url: str = ""

    @field_serializer("logo_url", "banner_url")
    def _absolute_media(self, value: str | None) -> str | None:
        return absolute_media_url(value)


class OrderLineIn(BaseModel):
    listing_id: int
    quantity: int = Field(ge=1)
    variant_id: int | None = None


class QuoteIn(BaseModel):
    selling_business_id: int
    items: list[OrderLineIn]
    wants_shipping: bool = False
    scheduled_at: datetime | None = None


class LineConflict(BaseModel):
    listing_id: int
    name: str
    quantity: int
    min_order_qty: int
    error: str


class QuotedLine(BaseModel):
    listing_id: int
    name: str
    quantity: int
    variant_id: int | None = None
    variant_name: str | None = None
    unit_price: Decimal
    min_order_qty: int
    preferential_after_qty: int | None
    preferential_unit_price: Decimal | None
    line_total: Decimal
    conflict: str | None = None


class QuoteOut(BaseModel):
    selling_business_id: int
    items: list[QuotedLine]
    conflicts: list[LineConflict]
    subtotal: Decimal
    shipping_cost: Decimal
    total: Decimal
    wants_shipping: bool
    allow_unpaid_orders: bool
    ok: bool


class OrderCreateIn(BaseModel):
    selling_business_id: int
    items: list[OrderLineIn] = Field(min_length=1)
    wants_shipping: bool = False
    pay_later: bool = False
    contact_type: str | None = None
    contact_value: str | None = None
    notes: str = ""
    scheduled_at: datetime | None = None


class OrderUpdateIn(BaseModel):
    items: list[OrderLineIn] | None = None
    wants_shipping: bool | None = None
    contact_type: str | None = None
    contact_value: str | None = None
    notes: str | None = None
    status: str | None = None
    scheduled_at: datetime | None = None
    pay_later: bool | None = None


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    listing_id: int | None
    listing_name: str
    variant_id: int | None
    variant_name: str | None
    quantity: int
    unit_price: Decimal
    min_order_qty: int
    preferential_after_qty: int | None
    preferential_unit_price: Decimal | None
    line_total: Decimal


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_id: int
    amount: Decimal
    status: str
    provider: str
    payer_label: str
    created_at: datetime


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    public_ref: str
    buying_user_id: int
    buying_business_id: int | None
    selling_business_id: int
    status: str
    payment_status: str
    pay_later: bool
    wants_shipping: bool
    shipping_cost: Decimal
    subtotal: Decimal
    total: Decimal
    contact_type: str
    contact_value: str
    notes: str
    scheduled_at: datetime | None
    recurring_id: int | None
    created_at: datetime
    selling_business_name: str = ""
    selling_business_slug: str = ""
    buying_business_name: str | None = None
    buying_business_slug: str | None = None
    items: list[OrderItemOut] = []
    payments: list[PaymentOut] = []


class RecurringItemIn(BaseModel):
    listing_id: int
    quantity: int = Field(ge=1)
    variant_id: int | None = None


class RecurringCreateIn(BaseModel):
    selling_business_id: int
    name: str
    weekday: int = Field(ge=0, le=6)
    wants_shipping: bool = False
    pay_later: bool = False
    notes: str = ""
    items: list[RecurringItemIn] = Field(min_length=1)


class RecurringUpdateIn(BaseModel):
    name: str | None = None
    weekday: int | None = Field(default=None, ge=0, le=6)
    wants_shipping: bool | None = None
    pay_later: bool | None = None
    notes: str | None = None
    skip_next: bool | None = None
    is_active: bool | None = None
    items: list[RecurringItemIn] | None = None


class RecurringItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    listing_id: int
    quantity: int
    variant_id: int | None


class RecurringOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    buying_business_id: int
    selling_business_id: int
    created_by_user_id: int
    name: str
    weekday: int
    wants_shipping: bool
    pay_later: bool
    notes: str
    skip_next: bool
    is_active: bool
    last_run_date: date | None
    items: list[RecurringItemOut] = []


class SettingsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    marketplace_tagline: str
    seo_title: str
    seo_description: str


class SettingsUpdateIn(BaseModel):
    marketplace_tagline: str | None = None
    seo_title: str | None = None
    seo_description: str | None = None


class BootstrapOut(BaseModel):
    settings: SettingsOut
    categories: list[CategoryOut]
    shops: list[ShopOut]
    me: UserOut | None = None


class CommissionCreateIn(BaseModel):
    listing_id: int
    brief: str = Field(min_length=8)
    pay_later: bool = False


class CommissionQuoteIn(BaseModel):
    quoted_price: Decimal
    status: str | None = None


class CommissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    listing_id: int
    buying_user_id: int
    buying_business_id: int | None
    selling_business_id: int
    brief: str
    status: str
    quoted_price: Decimal | None
    pay_later: bool
    order_id: int | None
    created_at: datetime


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int | None
    action: str
    entity_type: str
    entity_id: int | None
    detail: str
    created_at: datetime
