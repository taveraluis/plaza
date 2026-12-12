import re

from sqlalchemy.orm import Session, selectinload

from app.models import (
    LISTING_APPOINTMENT,
    LISTING_COMMISSION,
    LISTING_DIGITAL,
    LISTING_KINDS,
    LISTING_PHYSICAL,
    VISIBILITY_PRIVATE,
    VISIBILITY_PUBLIC,
    VISIBILITY_RESTRICTED,
    Business,
    BusinessRestrictedBuyer,
    Catalog,
    Listing,
    ListingVariant,
    ShopCategory,
    User,
)


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "item"


def unique_slug(
    db: Session,
    model,
    base: str,
    *,
    exclude_id: int | None = None,
    business_id: int | None = None,
    catalog_id: int | None = None,
) -> str:
    slug = slugify(base)
    n = 2
    candidate = slug
    while True:
        q = db.query(model).filter(model.slug == candidate)
        if exclude_id:
            q = q.filter(model.id != exclude_id)
        if business_id is not None and hasattr(model, "business_id"):
            q = q.filter(model.business_id == business_id)
        if catalog_id is not None and hasattr(model, "catalog_id"):
            q = q.filter(model.catalog_id == catalog_id)
        if not q.first():
            return candidate
        candidate = f"{slug}-{n}"
        n += 1


def is_on_allowlist(db: Session, seller_id: int, buyer_business_id: int | None) -> bool:
    if not buyer_business_id:
        return False
    return (
        db.query(BusinessRestrictedBuyer)
        .filter(
            BusinessRestrictedBuyer.seller_id == seller_id,
            BusinessRestrictedBuyer.buyer_business_id == buyer_business_id,
        )
        .first()
        is not None
    )


def catalog_visible_to(db: Session, catalog: Catalog, user: User | None) -> bool:
    if not catalog.is_active:
        return False
    if user and user.is_platform_admin:
        return True
    if catalog.visibility == VISIBILITY_PUBLIC:
        return True
    if not user:
        return False
    if user.business_id == catalog.business_id and user.is_business_manager:
        return True
    if catalog.visibility == VISIBILITY_PRIVATE:
        return False
    if catalog.visibility == VISIBILITY_RESTRICTED:
        return is_on_allowlist(db, catalog.business_id, user.business_id)
    return False


def visible_catalogs_for_shop(db: Session, shop: Business, user: User | None) -> list[Catalog]:
    catalogs = (
        db.query(Catalog)
        .options(selectinload(Catalog.listings).selectinload(Listing.variants))
        .filter(Catalog.business_id == shop.id, Catalog.is_active.is_(True))
        .order_by(Catalog.id)
        .all()
    )
    visible = [c for c in catalogs if catalog_visible_to(db, c, user)]
    for catalog in visible:
        catalog.listings = [p for p in catalog.listings if p.is_active]
        for listing in catalog.listings:
            listing.variants = [v for v in listing.variants if v.is_active]
    return visible


def allowed_listing_kinds(category: ShopCategory) -> tuple[str, ...]:
    kinds: list[str] = []
    if category.physical_ship or category.pickup:
        kinds.append(LISTING_PHYSICAL)
    if category.digital_delivery:
        kinds.append(LISTING_DIGITAL)
    if category.booking:
        kinds.append(LISTING_APPOINTMENT)
    if category.custom_quote:
        kinds.append(LISTING_COMMISSION)
    return tuple(kinds)


def apply_category_listing_rules(category: ShopCategory, fields: dict) -> str | None:
    """Keep a listing inside the flags configured for its shop category."""
    kind = fields.get("kind") or LISTING_PHYSICAL
    if kind not in LISTING_KINDS:
        return "Unknown listing type."
    allowed = allowed_listing_kinds(category)
    if not allowed:
        return "This category has no listing types configured."
    if kind not in allowed:
        return f"This category only allows: {', '.join(allowed)}."
    fields["kind"] = kind
    if not category.min_qty_pricing:
        fields["min_order_qty"] = 1
        fields["preferential_after_qty"] = None
        fields["preferential_unit_price"] = None
    else:
        qty = fields.get("min_order_qty") or 1
        if qty < 1:
            return "Minimum quantity must be at least 1."
        fields["min_order_qty"] = qty
    if not category.inventory:
        fields["stock"] = None
    if kind != LISTING_APPOINTMENT:
        fields["duration_minutes"] = None
    if kind not in (LISTING_DIGITAL, LISTING_COMMISSION):
        fields["digital_note"] = None
    return None


def recurring_vendors_payload(db: Session, user: User) -> list[dict]:
    vendors = []
    shops = (
        db.query(Business)
        .options(selectinload(Business.category))
        .order_by(Business.name)
        .all()
    )
    for shop in shops:
        if shop.id == user.business_id:
            continue
        if not shop.category or not shop.category.recurring:
            continue
        listings = []
        for catalog in visible_catalogs_for_shop(db, shop, user):
            for listing in catalog.listings:
                if listing.kind in {LISTING_COMMISSION, LISTING_APPOINTMENT}:
                    continue
                listings.append(
                    {
                        "id": listing.id,
                        "name": listing.name,
                        "min_order_qty": listing.min_order_qty,
                        "unit_price": float(listing.unit_price),
                        "preferential_after_qty": listing.preferential_after_qty,
                        "preferential_unit_price": (
                            float(listing.preferential_unit_price)
                            if listing.preferential_unit_price is not None
                            else None
                        ),
                        "catalog": catalog.name,
                    }
                )
        if listings:
            vendors.append(
                {
                    "id": shop.id,
                    "name": shop.name,
                    "shipping_flat_cost": float(shop.shipping_flat_cost),
                    "listings": listings,
                }
            )
    return vendors


def public_shops(db: Session) -> list[Business]:
    shops = (
        db.query(Business)
        .options(selectinload(Business.category), selectinload(Business.catalogs))
        .order_by(Business.name)
        .all()
    )
    shown: list[Business] = []
    for shop in shops:
        if any(c.is_active and c.visibility == VISIBILITY_PUBLIC for c in shop.catalogs):
            shown.append(shop)
    return shown


def get_shop_by_slug(db: Session, slug: str) -> Business | None:
    return (
        db.query(Business)
        .options(selectinload(Business.category), selectinload(Business.restricted_buyers))
        .filter(Business.slug == slug)
        .first()
    )


def listings_for_shop(db: Session, shop: Business, user: User | None) -> list[dict]:
    """Return active listings for a shop, formatted for a dropdown."""
    listings = []
    for catalog in visible_catalogs_for_shop(db, shop, user):
        for listing in catalog.listings:
            if listing.kind in {LISTING_COMMISSION, LISTING_APPOINTMENT}:
                continue
            listings.append(
                {
                    "id": listing.id,
                    "name": f"{listing.name} — ${float(listing.unit_price):.2f} c/u",
                    "min_order_qty": listing.min_order_qty,
                    "unit_price": float(listing.unit_price),
                }
            )
    return listings


def get_visible_listing(db: Session, listing_id: int, user: User | None) -> Listing | None:
    listing = (
        db.query(Listing)
        .options(selectinload(Listing.catalog), selectinload(Listing.variants))
        .filter(Listing.id == listing_id)
        .first()
    )
    if not listing or not listing.is_active:
        return None
    catalog = listing.catalog
    if not catalog or not catalog_visible_to(db, catalog, user):
        return None
    return listing


def get_variant(listing: Listing, variant_id: int | None) -> ListingVariant | None:
    if variant_id is None:
        return None
    return next((v for v in listing.variants if v.id == variant_id and v.is_active), None)


def set_restricted_buyers(db: Session, seller_id: int, buyer_ids: list[int]) -> None:
    db.query(BusinessRestrictedBuyer).filter(BusinessRestrictedBuyer.seller_id == seller_id).delete()
    unique_ids = []
    for bid in buyer_ids:
        if bid == seller_id or bid in unique_ids:
            continue
        unique_ids.append(bid)
        db.add(BusinessRestrictedBuyer(seller_id=seller_id, buyer_business_id=bid))
