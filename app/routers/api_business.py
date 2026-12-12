from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session, selectinload

from app.auth import hash_password
from app.database import get_db
from app.deps import get_business_admin, get_business_staff, get_platform_admin
from app.models import (
    BUSINESS_ROLES,
    ROLE_ADMIN,
    ROLE_MANAGER,
    VISIBILITIES,
    Business,
    Catalog,
    Listing,
    ListingVariant,
    Order,
    User,
)
from app.schemas import (
    AllowlistIn,
    BusinessIn,
    BusinessOut,
    BusinessProfileIn,
    BusinessUpdateIn,
    BusinessUserCreateIn,
    BusinessUserRoleIn,
    CatalogIn,
    CatalogOut,
    CatalogUpdateIn,
    ListingIn,
    ListingOut,
    ListingUpdateIn,
    ListingVariantIn,
    ListingVariantOut,
    UserOut,
)
from app.services.audit import log_event
from app.services.catalog import apply_category_listing_rules, set_restricted_buyers, unique_slug

router = APIRouter(prefix="/api", tags=["Business"])

UPLOAD_DIR = Path("app/static/uploads")
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
MAX_IMAGE_BYTES = 4 * 1024 * 1024


def _save_image(file: UploadFile, stem: str) -> str:
    suffix = Path(file.filename or "photo.jpg").suffix.lower()
    if suffix not in IMAGE_SUFFIXES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Use a jpg, png, webp, or gif image.")
    data = file.file.read()
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Image must be 4 MB or smaller.")
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    dest = UPLOAD_DIR / f"{stem}{suffix}"
    dest.write_bytes(data)
    return f"/static/uploads/{dest.name}"


def _load_business(db: Session, business_id: int) -> Business:
    business = (
        db.query(Business)
        .options(selectinload(Business.restricted_buyers), selectinload(Business.category))
        .filter(Business.id == business_id)
        .first()
    )
    if not business:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Business not found.")
    return business


def _staff_shop(user: User) -> int:
    if not user.business_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This account is not assigned to a business.")
    return user.business_id


def _owned_catalog(db: Session, catalog_id: int, business_id: int) -> Catalog:
    catalog = db.get(Catalog, catalog_id)
    if not catalog or catalog.business_id != business_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Catalog not found.")
    return catalog


def _owned_listing(db: Session, listing_id: int, business_id: int) -> Listing:
    listing = db.get(Listing, listing_id)
    if not listing:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing not found.")
    catalog = db.get(Catalog, listing.catalog_id)
    if not catalog or catalog.business_id != business_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing not found.")
    return listing


def _admin_count(db: Session, business_id: int) -> int:
    return (
        db.query(User)
        .filter(User.business_id == business_id, User.business_role == ROLE_ADMIN, User.is_active.is_(True))
        .count()
    )


@router.post("/admin/businesses", response_model=BusinessOut, tags=["Admin"], summary="Create a seller and its first admin")
def create_business(
    payload: BusinessIn, db: Session = Depends(get_db), admin: User = Depends(get_platform_admin)
) -> Business:
    if db.query(Business).filter(Business.name == payload.name).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "A business with that name already exists.")
    if db.query(User).filter(User.username == payload.admin_username).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "That admin username is taken.")
    slug = payload.slug or unique_slug(db, Business, payload.name)
    if db.query(Business).filter(Business.slug == slug).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "That shop slug is taken.")
    business = Business(
        name=payload.name,
        slug=slug,
        category_id=payload.category_id,
        email=payload.email,
        preferred_contact_type=payload.preferred_contact_type,
        preferred_contact_value=payload.preferred_contact_value,
        notes=payload.notes,
        allow_unpaid_orders=payload.allow_unpaid_orders,
        simulated_payment_label=payload.simulated_payment_label,
        shipping_flat_cost=payload.shipping_flat_cost,
    )
    db.add(business)
    db.flush()
    shop_admin = User(
        username=payload.admin_username,
        password_hash=hash_password(payload.admin_password),
        business_id=business.id,
        business_role=ROLE_ADMIN,
        preferred_contact_type=payload.preferred_contact_type,
        preferred_contact_value=payload.preferred_contact_value,
    )
    db.add(shop_admin)
    set_restricted_buyers(db, business.id, payload.restricted_buyer_ids)
    log_event(db, admin, "business.create", "business", business.id, business.name)
    db.commit()
    return _load_business(db, business.id)


@router.get("/admin/businesses", response_model=list[BusinessOut], tags=["Admin"])
def list_businesses(db: Session = Depends(get_db), _: User = Depends(get_platform_admin)) -> list[Business]:
    return db.query(Business).options(selectinload(Business.restricted_buyers)).order_by(Business.name).all()


@router.patch("/admin/businesses/{business_id}", response_model=BusinessOut, tags=["Admin"])
def update_business(
    business_id: int,
    payload: BusinessUpdateIn,
    db: Session = Depends(get_db),
    admin: User = Depends(get_platform_admin),
) -> Business:
    business = db.get(Business, business_id)
    if not business:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Business not found.")
    data = payload.model_dump(exclude_unset=True)
    buyer_ids = data.pop("restricted_buyer_ids", None)
    for key, value in data.items():
        setattr(business, key, value)
    if buyer_ids is not None:
        set_restricted_buyers(db, business.id, buyer_ids)
    log_event(db, admin, "business.update", "business", business.id)
    db.commit()
    return _load_business(db, business.id)


@router.delete("/admin/businesses/{business_id}", tags=["Admin"])
def delete_business(
    business_id: int, db: Session = Depends(get_db), admin: User = Depends(get_platform_admin)
) -> dict:
    business = db.get(Business, business_id)
    if not business:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Business not found.")
    log_event(db, admin, "business.delete", "business", business.id, business.name)
    db.delete(business)
    db.commit()
    return {"ok": True}


@router.get("/business/me", response_model=BusinessOut)
def my_business(db: Session = Depends(get_db), user: User = Depends(get_business_staff)) -> Business:
    return _load_business(db, _staff_shop(user))


@router.patch("/business/me", response_model=BusinessOut, summary="Update shop profile (staff)")
def update_my_business(
    payload: BusinessUpdateIn, db: Session = Depends(get_db), user: User = Depends(get_business_staff)
) -> Business:
    data = payload.model_dump(exclude_unset=True)
    buyer_ids = data.pop("restricted_buyer_ids", None)
    payment_keys = {"simulated_payment_label", "allow_unpaid_orders", "shipping_flat_cost"}
    if buyer_ids is not None or any(k in data for k in payment_keys):
        if user.business_role != ROLE_ADMIN:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Business admin only.")
    business = db.get(Business, user.business_id)
    assert business
    for key, value in data.items():
        setattr(business, key, value)
    if buyer_ids is not None:
        set_restricted_buyers(db, business.id, buyer_ids)
    log_event(db, user, "business.update", "business", business.id)
    db.commit()
    return _load_business(db, business.id)


@router.patch("/business/profile", response_model=BusinessOut, summary="Shop socials and public profile")
def update_profile(
    payload: BusinessProfileIn, db: Session = Depends(get_db), user: User = Depends(get_business_staff)
) -> Business:
    business = db.get(Business, user.business_id)
    assert business
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(business, key, value)
    log_event(db, user, "business.profile", "business", business.id)
    db.commit()
    return _load_business(db, business.id)


@router.post("/business/logo", response_model=BusinessOut)
def upload_logo(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_business_staff),
) -> Business:
    business = db.get(Business, user.business_id)
    assert business
    business.logo_url = _save_image(file, f"business-{business.id}-logo")
    log_event(db, user, "business.logo", "business", business.id)
    db.commit()
    return _load_business(db, business.id)


@router.post("/business/banner", response_model=BusinessOut)
def upload_banner(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_business_staff),
) -> Business:
    business = db.get(Business, user.business_id)
    assert business
    business.banner_url = _save_image(file, f"business-{business.id}-banner")
    log_event(db, user, "business.banner", "business", business.id)
    db.commit()
    return _load_business(db, business.id)


@router.put("/business/allowlist", response_model=BusinessOut, summary="Restricted-catalog buyer list (admin)")
def replace_allowlist(
    payload: AllowlistIn, db: Session = Depends(get_db), user: User = Depends(get_business_admin)
) -> Business:
    set_restricted_buyers(db, user.business_id, payload.restricted_buyer_ids)
    log_event(db, user, "business.allowlist", "business", user.business_id)
    db.commit()
    return _load_business(db, user.business_id)


@router.get("/business/users", response_model=list[UserOut])
def list_business_users(db: Session = Depends(get_db), user: User = Depends(get_business_staff)) -> list[User]:
    return db.query(User).filter(User.business_id == user.business_id).order_by(User.username).all()


@router.post("/business/users", response_model=UserOut, summary="Register a manager or extra admin")
def create_business_user(
    payload: BusinessUserCreateIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_business_staff),
) -> User:
    if payload.business_role not in BUSINESS_ROLES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Role must be admin or manager.")
    if payload.business_role == ROLE_ADMIN and user.business_role != ROLE_ADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only admins can create other admins.")
    if db.query(User).filter(User.username == payload.username).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "That username is taken.")
    staff = User(
        username=payload.username,
        password_hash=hash_password(payload.password),
        business_id=user.business_id,
        business_role=payload.business_role,
        preferred_contact_type=payload.preferred_contact_type,
        preferred_contact_value=payload.preferred_contact_value,
    )
    db.add(staff)
    log_event(db, user, "staff.create", "user", None, payload.username)
    db.commit()
    db.refresh(staff)
    return staff


@router.patch("/business/users/{user_id}", response_model=UserOut, summary="Promote, demote, or change a staff role")
def change_staff_role(
    user_id: int,
    payload: BusinessUserRoleIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_business_admin),
) -> User:
    if payload.business_role not in BUSINESS_ROLES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Role must be admin or manager.")
    target = db.get(User, user_id)
    if not target or target.business_id != user.business_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.")
    if (
        target.business_role == ROLE_ADMIN
        and payload.business_role == ROLE_MANAGER
        and _admin_count(db, user.business_id) <= 1
    ):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The business must keep at least one admin.")
    target.business_role = payload.business_role
    log_event(db, user, "staff.role", "user", target.id, payload.business_role)
    db.commit()
    db.refresh(target)
    return target


@router.delete("/business/users/{user_id}", summary="Delete a manager")
def delete_business_user(
    user_id: int, db: Session = Depends(get_db), user: User = Depends(get_business_admin)
) -> dict:
    target = db.get(User, user_id)
    if not target or target.business_id != user.business_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.")
    if target.id == user.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot delete yourself.")
    if target.business_role == ROLE_ADMIN:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Demote an admin before deleting them.")
    if db.query(Order).filter(Order.buying_user_id == target.id).first():
        target.is_active = False
        db.commit()
        return {"ok": True, "deactivated": True}
    db.delete(target)
    db.commit()
    return {"ok": True}


@router.get("/admin/users", response_model=list[UserOut], tags=["Admin"])
def admin_list_users(db: Session = Depends(get_db), _: User = Depends(get_platform_admin)) -> list[User]:
    return db.query(User).order_by(User.id).all()


@router.get("/business/catalogs", response_model=list[CatalogOut])
def list_own_catalogs(db: Session = Depends(get_db), user: User = Depends(get_business_staff)) -> list[Catalog]:
    return (
        db.query(Catalog)
        .options(selectinload(Catalog.listings).selectinload(Listing.variants))
        .filter(Catalog.business_id == user.business_id)
        .order_by(Catalog.id)
        .all()
    )


@router.post("/business/catalogs", response_model=CatalogOut, status_code=201)
def create_catalog(
    payload: CatalogIn, db: Session = Depends(get_db), user: User = Depends(get_business_staff)
) -> Catalog:
    if payload.visibility not in VISIBILITIES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Visibility must be public, restricted, or private.")
    catalog = Catalog(
        business_id=user.business_id,
        name=payload.name,
        slug=payload.slug or unique_slug(db, Catalog, payload.name, business_id=user.business_id),
        description=payload.description,
        visibility=payload.visibility,
        is_active=payload.is_active,
        seo_title=payload.seo_title,
        seo_description=payload.seo_description,
    )
    db.add(catalog)
    log_event(db, user, "catalog.create", "catalog", None, payload.name)
    db.commit()
    db.refresh(catalog)
    return catalog


@router.patch("/business/catalogs/{catalog_id}", response_model=CatalogOut)
def update_catalog(
    catalog_id: int,
    payload: CatalogUpdateIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_business_staff),
) -> Catalog:
    catalog = _owned_catalog(db, catalog_id, user.business_id)
    data = payload.model_dump(exclude_unset=True)
    if "visibility" in data and data["visibility"] not in VISIBILITIES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Visibility must be public, restricted, or private.")
    for key, value in data.items():
        setattr(catalog, key, value)
    log_event(db, user, "catalog.update", "catalog", catalog.id)
    db.commit()
    db.refresh(catalog)
    return catalog


@router.delete("/business/catalogs/{catalog_id}")
def delete_catalog(
    catalog_id: int, db: Session = Depends(get_db), user: User = Depends(get_business_staff)
) -> dict:
    catalog = _owned_catalog(db, catalog_id, user.business_id)
    db.delete(catalog)
    db.commit()
    return {"ok": True}


@router.post("/business/listings", response_model=ListingOut, status_code=201)
def create_listing(
    payload: ListingIn, db: Session = Depends(get_db), user: User = Depends(get_business_staff)
) -> Listing:
    catalog = _owned_catalog(db, payload.catalog_id, user.business_id)
    business = _load_business(db, user.business_id)
    data = payload.model_dump()
    error = apply_category_listing_rules(business.category, data)
    if error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, error)
    listing = Listing(
        catalog_id=catalog.id,
        name=data["name"],
        slug=data["slug"] or unique_slug(db, Listing, data["name"], catalog_id=catalog.id),
        description=data["description"],
        kind=data["kind"],
        unit_price=data["unit_price"],
        min_order_qty=data["min_order_qty"],
        preferential_after_qty=data["preferential_after_qty"],
        preferential_unit_price=data["preferential_unit_price"],
        stock=data["stock"],
        duration_minutes=data["duration_minutes"],
        digital_note=data["digital_note"],
        image_url=data["image_url"],
        lead_time_hours=data["lead_time_hours"],
        is_active=data["is_active"],
    )
    db.add(listing)
    db.commit()
    db.refresh(listing)
    return listing


@router.patch("/business/listings/{listing_id}", response_model=ListingOut)
def update_listing(
    listing_id: int,
    payload: ListingUpdateIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_business_staff),
) -> Listing:
    listing = _owned_listing(db, listing_id, user.business_id)
    business = _load_business(db, user.business_id)
    data = payload.model_dump(exclude_unset=True)
    if "catalog_id" in data:
        _owned_catalog(db, data["catalog_id"], user.business_id)
    merged = {
        "kind": data.get("kind", listing.kind),
        "min_order_qty": data.get("min_order_qty", listing.min_order_qty),
        "preferential_after_qty": data.get("preferential_after_qty", listing.preferential_after_qty),
        "preferential_unit_price": data.get("preferential_unit_price", listing.preferential_unit_price),
        "stock": data.get("stock", listing.stock),
        "duration_minutes": data.get("duration_minutes", listing.duration_minutes),
        "digital_note": data.get("digital_note", listing.digital_note),
    }
    error = apply_category_listing_rules(business.category, merged)
    if error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, error)
    data.update(merged)
    for key, value in data.items():
        setattr(listing, key, value)
    db.commit()
    db.refresh(listing)
    return listing


@router.delete("/business/listings/{listing_id}")
def delete_listing(
    listing_id: int, db: Session = Depends(get_db), user: User = Depends(get_business_staff)
) -> dict:
    listing = _owned_listing(db, listing_id, user.business_id)
    db.delete(listing)
    db.commit()
    return {"ok": True}


@router.post("/business/listings/{listing_id}/photo", response_model=ListingOut)
def upload_photo(
    listing_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_business_staff),
) -> Listing:
    listing = _owned_listing(db, listing_id, user.business_id)
    listing.image_url = _save_image(file, f"listing-{listing.id}")
    db.commit()
    db.refresh(listing)
    return listing


@router.post("/business/listings/{listing_id}/variants", response_model=ListingVariantOut, status_code=201)
def add_variant(
    listing_id: int,
    payload: ListingVariantIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_business_staff),
) -> ListingVariant:
    listing = _owned_listing(db, listing_id, user.business_id)
    business = _load_business(db, user.business_id)
    if not business.category.variants:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This category does not use variants.")
    variant = ListingVariant(listing_id=listing.id, **payload.model_dump())
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


@router.patch("/business/variants/{variant_id}", response_model=ListingVariantOut)
def update_variant(
    variant_id: int,
    payload: ListingVariantIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_business_staff),
) -> ListingVariant:
    variant = db.get(ListingVariant, variant_id)
    if not variant:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Variant not found.")
    _owned_listing(db, variant.listing_id, user.business_id)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(variant, key, value)
    db.commit()
    db.refresh(variant)
    return variant


@router.delete("/business/variants/{variant_id}")
def delete_variant(
    variant_id: int, db: Session = Depends(get_db), user: User = Depends(get_business_staff)
) -> dict:
    variant = db.get(ListingVariant, variant_id)
    if not variant:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Variant not found.")
    _owned_listing(db, variant.listing_id, user.business_id)
    db.delete(variant)
    db.commit()
    return {"ok": True}
