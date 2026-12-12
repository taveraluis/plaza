from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user_optional
from app.models import Business, Catalog, ShopCategory, User
from app.schemas import BootstrapOut, CatalogOut, CategoryOut, ListingOut, SettingsOut, ShopOut
from app.services.catalog import get_shop_by_slug, public_shops, visible_catalogs_for_shop
from app.services.orders import settings_row

router = APIRouter(prefix="/api", tags=["Catalog"])


@router.get("/settings/public", response_model=SettingsOut, summary="Public marketplace copy")
def public_settings(db: Session = Depends(get_db)) -> SettingsOut:
    return settings_row(db)


@router.get("/categories", response_model=list[CategoryOut], summary="Shop categories")
def list_categories(db: Session = Depends(get_db)) -> list[ShopCategory]:
    return db.query(ShopCategory).order_by(ShopCategory.name).all()


def _directory(db: Session, category: str | None, free: str) -> list[Business]:
    shops = public_shops(db)
    if category:
        shops = [shop for shop in shops if shop.category and shop.category.slug == category]
    if free in {"1", "true", "on"}:
        shops = [shop for shop in shops if shop.category.physical_ship and not shop.shipping_flat_cost]
    return shops


@router.get("/shops", response_model=list[ShopOut], summary="Shops with at least one public catalog")
def list_shops(
    category: str | None = None,
    free: str = "",
    db: Session = Depends(get_db),
) -> list[Business]:
    return _directory(db, category, free)


@router.get("/bootstrap", response_model=BootstrapOut, summary="Home screen payload for a mobile client")
def bootstrap(
    category: str | None = None,
    free: str = "",
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user_optional),
) -> BootstrapOut:
    return BootstrapOut(
        settings=settings_row(db),
        categories=db.query(ShopCategory).order_by(ShopCategory.name).all(),
        shops=_directory(db, category, free),
        me=user,
    )


@router.get("/shops/{slug}", response_model=ShopOut, summary="Shop profile")
def get_shop(slug: str, db: Session = Depends(get_db)) -> Business:
    shop = get_shop_by_slug(db, slug)
    if not shop:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Shop not found.")
    return shop


@router.get("/shops/{slug}/catalogs", response_model=list[CatalogOut], summary="Catalogs visible to the current viewer")
def list_shop_catalogs(
    slug: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user_optional),
) -> list[Catalog]:
    shop = get_shop_by_slug(db, slug)
    if not shop:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Shop not found.")
    return visible_catalogs_for_shop(db, shop, user)


@router.get("/shops/{slug}/catalogs/{catalog_slug}", response_model=CatalogOut)
def get_shop_catalog(
    slug: str,
    catalog_slug: str,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user_optional),
) -> Catalog:
    shop = get_shop_by_slug(db, slug)
    if not shop:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Shop not found.")
    for catalog in visible_catalogs_for_shop(db, shop, user):
        if catalog.slug == catalog_slug:
            return catalog
    raise HTTPException(status.HTTP_404_NOT_FOUND, "Catalog not found.")


@router.get("/listings/{listing_id}", response_model=ListingOut)
def get_listing(
    listing_id: int,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user_optional),
):
    from app.services.catalog import get_visible_listing

    listing = get_visible_listing(db, listing_id, user)
    if not listing:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing not found.")
    return listing
