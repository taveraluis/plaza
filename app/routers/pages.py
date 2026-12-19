from zoneinfo import ZoneInfo
from datetime import UTC
from urllib.parse import urlencode

import segno
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.database import get_db
from app.deps import get_current_user, get_current_user_optional
from app.models import (
    VISIBILITY_PUBLIC,
    Business,
    Catalog,
    CommissionRequest,
    InAppNotice,
    Alert, PushSubscription, PushMute,
    Listing,
    Order,
    RecurringOrder,
    ShopCategory,
    User,
)
from app.services.catalog import (
    allowed_listing_kinds,
    get_shop_by_slug,
    listings_for_shop,
    public_shops,
    recurring_vendors_payload,
    visible_catalogs_for_shop,
)
from app.routers.api_notifications import current_device
from app.services.notifications import CATEGORIES, SELLER_CATEGORIES, inbox
from app.services.orders import list_orders_for, quote_recurring, settings_row

router = APIRouter(tags=["Website"])
templates = Jinja2Templates(directory="app/templates")
WEEKDAYS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
LABELS = {
    "public": "público",
    "restricted": "restringido",
    "private": "privado",
    "admin": "administrador",
    "manager": "encargado",
    "physical": "físico",
    "digital": "digital",
    "appointment": "cita",
    "commission": "encargo",
    "pending": "pendiente",
    "approved": "aprobado",
    "ready": "listo para recoger",
    "fulfilled": "entregado",
    "cancelled": "cancelado",
    "unpaid": "sin pagar",
    "simulated": "simulado",
    "recorded": "cobrado",
    "phone": "teléfono",
    "whatsapp": "WhatsApp",
    "sms": "SMS",
    "email": "correo",
    "other": "otro",
    "requested": "solicitado",
    "quoted": "cotizado",
    "accepted": "aceptado",
}
CONTACT_OPTIONS = [
    ("phone", "Teléfono"),
    ("whatsapp", "WhatsApp"),
    ("sms", "SMS"),
    ("email", "Correo"),
    ("other", "Otro"),
]
CATEGORY_COPY = {
    "food": "Comida para recoger o enviar, con mínimo de pedido y precio por volumen.",
    "manual-crafts": "Oficios y piezas hechas a mano, con variantes y existencias.",
    "art": "Obra física, archivos digitales y encargos a cotizar.",
    "services": "Citas, cotizaciones y entrega digital. Sin envío de paquete.",
}


def _label_es(value: str | None) -> str:
    if not value:
        return ""
    return LABELS.get(value, value)


templates.env.filters["es"] = _label_es


def directory_href(category: str = "", free: bool = False, q: str = "") -> str:
    params: dict[str, str] = {}
    if category:
        params["category"] = category
    if free:
        params["free"] = "1"
    if q:
        params["q"] = q
    query = urlencode(params)
    return (f"/?{query}" if query else "/") + "#negocios"


def ctx(request: Request, db: Session, user: User | None, **extra):
    row = settings_row(db)
    settings = get_settings()
    return {
        "request": request,
        "user": user,
        "unread": inbox(db, user).filter_by(unread=True).count() if user else 0,
        "sys": row,
        "bakery": settings.marketplace_name,
        "stripe_enabled": settings.stripe_enabled,
        "umami_id": settings.umami_website_id if request.scope["endpoint"].__name__ in {
            "home", "category_page", "shop_page", "catalog_page", "listing_page"
        } else "",
        "base_url": settings.public_base_url.rstrip("/"),
        "weekdays": WEEKDAYS,
        "contact_options": CONTACT_OPTIONS,
        "social_networks": Business.SOCIAL_NETWORKS,
        "directory_href": directory_href,
        **extra,
    }


@router.get("/", response_class=HTMLResponse)
def home(
    request: Request,
    category: str = "",
    free: str = "",
    q: str = "",
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user_optional),
):
    categories = db.query(ShopCategory).order_by(ShopCategory.name).all()
    shops = public_shops(db)
    active_category = category.strip()
    free_only = free in {"1", "true", "on"}
    query = q.strip()
    if active_category and not any(row.slug == active_category for row in categories):
        active_category = ""
    shown = []
    for shop in shops:
        if active_category and (not shop.category or shop.category.slug != active_category):
            continue
        if free_only and (not shop.category.physical_ship or shop.shipping_flat_cost):
            continue
        if query and query.casefold() not in shop.name.casefold():
            continue
        shown.append(shop)
    return templates.TemplateResponse(
        "home.html",
        ctx(
            request,
            db,
            user,
            categories=categories,
            shops=sorted(shown, key=lambda shop: shop.id),
            shop_total=len(shops),
            active_category=active_category,
            free_only=free_only,
            query=query,
            category_copy=CATEGORY_COPY,
        ),
    )


@router.get("/c/{category_slug}", response_class=HTMLResponse)
def category_page(
    category_slug: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user_optional),
):
    category = db.query(ShopCategory).filter(ShopCategory.slug == category_slug).first()
    if not category:
        return templates.TemplateResponse("not_found.html", ctx(request, db, user), status_code=404)
    shops = [s for s in public_shops(db) if s.category_id == category.id]
    return templates.TemplateResponse(
        "category.html",
        ctx(
            request,
            db,
            user,
            category=category,
            shops=shops,
            blurb=CATEGORY_COPY.get(category.slug, ""),
        ),
    )


@router.get("/shops/{shop_slug}", response_class=HTMLResponse)
def shop_page(
    shop_slug: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user_optional),
):
    shop = get_shop_by_slug(db, shop_slug)
    if not shop:
        return templates.TemplateResponse("not_found.html", ctx(request, db, user), status_code=404)
    catalogs = visible_catalogs_for_shop(db, shop, user)
    return templates.TemplateResponse(
        "shop.html", ctx(request, db, user, shop=shop, catalogs=catalogs)
    )


@router.get("/shops/{shop_slug}/c/{catalog_slug}", response_class=HTMLResponse)
def catalog_page(
    shop_slug: str,
    catalog_slug: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user_optional),
):
    shop = get_shop_by_slug(db, shop_slug)
    if not shop:
        return templates.TemplateResponse("not_found.html", ctx(request, db, user), status_code=404)
    catalog = next((c for c in visible_catalogs_for_shop(db, shop, user) if c.slug == catalog_slug), None)
    if not catalog:
        return templates.TemplateResponse("not_found.html", ctx(request, db, user), status_code=404)
    return templates.TemplateResponse(
        "catalog.html", ctx(request, db, user, shop=shop, catalog=catalog)
    )


@router.get("/shops/{shop_slug}/c/{catalog_slug}/{listing_slug}", response_class=HTMLResponse)
def listing_page(
    shop_slug: str,
    catalog_slug: str,
    listing_slug: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user_optional),
):
    shop = get_shop_by_slug(db, shop_slug)
    if not shop:
        return templates.TemplateResponse("not_found.html", ctx(request, db, user), status_code=404)
    catalog = next((c for c in visible_catalogs_for_shop(db, shop, user) if c.slug == catalog_slug), None)
    listing = next((p for p in (catalog.listings if catalog else []) if p.slug == listing_slug), None)
    if not catalog or not listing:
        return templates.TemplateResponse("not_found.html", ctx(request, db, user), status_code=404)
    return templates.TemplateResponse(
        "product.html", ctx(request, db, user, shop=shop, catalog=catalog, product=listing)
    )


@router.get("/shops/{shop_slug}/cart", response_class=HTMLResponse)
def shop_cart(
    shop_slug: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user_optional),
):
    shop = get_shop_by_slug(db, shop_slug)
    if not shop:
        return templates.TemplateResponse("not_found.html", ctx(request, db, user), status_code=404)
    return templates.TemplateResponse("cart.html", ctx(request, db, user, shop=shop))


@router.get("/menu", response_class=HTMLResponse)
def old_menu():
    return RedirectResponse("/", status_code=302)


@router.get("/cart", response_class=HTMLResponse)
def old_cart():
    return RedirectResponse("/", status_code=302)


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, db: Session = Depends(get_db), user: User | None = Depends(get_current_user_optional)):
    if user:
        return RedirectResponse("/account", status_code=302)
    return templates.TemplateResponse("login.html", ctx(request, db, user))


@router.get("/register", response_class=HTMLResponse)
def register_page(
    request: Request, db: Session = Depends(get_db), user: User | None = Depends(get_current_user_optional)
):
    if user:
        return RedirectResponse("/account", status_code=302)
    first = db.query(User).count() == 0
    return templates.TemplateResponse("register.html", ctx(request, db, user, first=first))


def localdate(value):
    local = (value if value.tzinfo else value.replace(tzinfo=UTC)).astimezone(ZoneInfo(get_settings().timezone))
    return local.strftime("%d/%m/%Y · %H:%M")


templates.env.filters["localdate"] = localdate


@router.get("/notifications", response_class=HTMLResponse)
def notifications_page(request: Request, before: int | None = None, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    query = inbox(db, user)
    if before is not None:
        query = query.filter(Alert.id < before)
    rows = query.order_by(Alert.id.desc()).limit(31).all()
    return templates.TemplateResponse("notifications.html", ctx(request, db, user, alerts=rows[:30],
                                                               older=len(rows) > 30, before=before))


@router.get("/account", response_class=HTMLResponse)
def account_page(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    recurring = []
    staff = []
    business = None
    commissions = (
        db.query(CommissionRequest)
        .filter(
            (CommissionRequest.buying_user_id == user.id)
            | (CommissionRequest.selling_business_id == user.business_id)
        )
        .order_by(CommissionRequest.id.desc())
        .all()
    )
    shops = public_shops(db)
    vendors = []
    recurring_quotes = {}
    if user.business_id:
        business = _load_business(db, user.business_id)
        recurring = (
            db.query(RecurringOrder)
            .options(
                selectinload(RecurringOrder.items),
                selectinload(RecurringOrder.seller_business),
            )
            .filter(RecurringOrder.buying_business_id == user.business_id)
            .all()
        )
        staff = db.query(User).filter(User.business_id == user.business_id).all()
        vendors = recurring_vendors_payload(db, user)
        recurring_quotes = {row.id: quote_recurring(db, user, row) for row in recurring}
    return templates.TemplateResponse(
        "account.html",
        ctx(
            request,
            db,
            user,
            categories=CATEGORIES | (SELLER_CATEGORIES if user.is_business_manager else {}),
            muted={r.category for r in db.query(PushMute).filter_by(user_id=user.id)},
            devices=db.query(PushSubscription).filter_by(user_id=user.id).order_by(PushSubscription.id.desc()).all(),
            current_device=current_device(request, db, user),
            push_key=get_settings().vapid_public_key if get_settings().vapid_private_key else "",
            recurring=recurring,
            staff=staff,
            business=business,
            commissions=commissions,
            shops=shops,
            vendors=vendors,
            recurring_quotes=recurring_quotes,
        ),
    )


ORDER_STATUSES = ("pending", "approved", "ready", "fulfilled", "cancelled")


def _order_to_dict(order) -> dict:
    """Serialize an Order ORM object to a plain dict for JSON templates."""
    return {
        "id": order.id,
        "public_ref": order.public_ref,
        "status": order.status,
        "payment_status": order.payment_status,
        "total": float(order.total),
        "wants_shipping": order.wants_shipping,
        "notes": order.notes,
        "contact_type": order.contact_type,
        "contact_value": order.contact_value,
        "shipping_cost": float(order.shipping_cost),
        "selling_business_id": order.selling_business_id,
        "selling_business_name": order.selling_business_name,
        "selling_business_slug": order.selling_business_slug,
        "buying_business_name": order.buying_business_name,
        "buying_user_id": order.buying_user_id,
        "items": [
            {
                "listing_id": item.listing_id,
                "listing_name": item.listing_name,
                "variant_id": item.variant_id,
                "variant_name": item.variant_name,
                "quantity": item.quantity,
                "unit_price": float(item.unit_price),
                "line_total": float(item.line_total),
            }
            for item in (order.items or [])
        ],
        "payments": [
            {
                "provider": p.provider,
                "status": p.status,
                "amount": float(p.amount),
                "payer_label": p.payer_label,
            }
            for p in (order.payments or [])
        ],
    }


@router.get("/orders", response_class=HTMLResponse)
def orders_page(
    request: Request,
    role: str = "",
    status: str = "",
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    active_role = role if role in {"placed", "received"} else "placed"
    if active_role == "received" and not user.business_id and not user.is_platform_admin:
        active_role = "placed"
    active_status = status if status in ORDER_STATUSES else ""
    orders = list_orders_for(db, user, role=active_role, status=active_status or None)
    shop_ids = list({o.selling_business_id for o in orders})
    shop_listings = {}
    for sid in shop_ids:
        shop = db.query(Business).filter(Business.id == sid).first()
        if shop:
            shop_listings[sid] = listings_for_shop(db, shop, user)
    notices = (
        db.query(InAppNotice)
        .filter(InAppNotice.user_id == user.id, InAppNotice.dismissed.is_(False))
        .order_by(InAppNotice.id.desc())
        .all()
    )
    return templates.TemplateResponse(
        "orders.html",
        ctx(
            request,
            db,
            user,
            orders=orders,
            role=active_role,
            status=active_status,
            statuses=ORDER_STATUSES,
            shop_listings=shop_listings,
            orders_json=[_order_to_dict(o) for o in orders],
            notices=notices,
        ),
    )


@router.get("/shops/{shop_slug}/qr.svg")
def shop_qr(shop_slug: str, db: Session = Depends(get_db)):
    shop = get_shop_by_slug(db, shop_slug)
    if not shop:
        raise HTTPException(404, "Shop not found.")
    url = f"{get_settings().public_base_url.rstrip('/')}/shops/{shop.slug}"
    qr = segno.make(url, error="m")
    return Response(qr.svg_inline(scale=4), media_type="image/svg+xml")


def _load_business(db: Session, business_id: int) -> Business | None:
    return (
        db.query(Business)
        .options(selectinload(Business.restricted_buyers), selectinload(Business.category))
        .filter(Business.id == business_id)
        .first()
    )


@router.get("/business", response_class=HTMLResponse)
def business_page(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if not user.business_id:
        return RedirectResponse("/account", status_code=302)
    business = _load_business(db, user.business_id)
    catalogs = (
        db.query(Catalog)
        .options(selectinload(Catalog.listings).selectinload(Listing.variants))
        .filter(Catalog.business_id == user.business_id)
        .all()
    )
    staff = db.query(User).filter(User.business_id == user.business_id).all()
    others = db.query(Business).filter(Business.id != user.business_id).order_by(Business.name).all()
    commissions = (
        db.query(CommissionRequest)
        .filter(CommissionRequest.selling_business_id == user.business_id)
        .order_by(CommissionRequest.id.desc())
        .all()
    )
    return templates.TemplateResponse(
        "business.html",
        ctx(
            request,
            db,
            user,
            business=business,
            catalogs=catalogs,
            staff=staff,
            others=others,
            commissions=commissions,
            is_shop_admin=user.is_business_admin,
            allowed_kinds=allowed_listing_kinds(business.category) if business and business.category else (),
        ),
    )


@router.get("/admin", response_class=HTMLResponse)
def admin_page(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if not user.is_platform_admin:
        return RedirectResponse("/account", status_code=302)
    users = db.query(User).order_by(User.id).all()
    businesses = db.query(Business).options(selectinload(Business.restricted_buyers)).order_by(Business.name).all()
    categories = db.query(ShopCategory).order_by(ShopCategory.name).all()
    orders = (
        db.query(Order).options(selectinload(Order.items), selectinload(Order.payments)).order_by(Order.id.desc()).all()
    )
    return templates.TemplateResponse(
        "admin.html",
        ctx(request, db, user, users=users, businesses=businesses, categories=categories, orders=orders),
    )


@router.get("/robots.txt")
def robots():
    body = (
        "User-agent: *\nAllow: /\nDisallow: /account\nDisallow: /orders\nDisallow: /admin\nDisallow: /business\n"
        "Disallow: /api/\nSitemap: {base}/sitemap.xml\n"
    )
    return Response(body.format(base=get_settings().public_base_url.rstrip("/")), media_type="text/plain")


@router.get("/sitemap.xml")
def sitemap(db: Session = Depends(get_db)):
    base = get_settings().public_base_url.rstrip("/")
    urls = [f"{base}/", f"{base}/login", f"{base}/register"]
    for category in db.query(ShopCategory).all():
        urls.append(f"{base}/c/{category.slug}")
    catalogs = (
        db.query(Catalog)
        .options(selectinload(Catalog.listings), selectinload(Catalog.business))
        .filter(Catalog.visibility == VISIBILITY_PUBLIC, Catalog.is_active.is_(True))
        .all()
    )
    for catalog in catalogs:
        urls.append(f"{base}/shops/{catalog.business.slug}")
        urls.append(f"{base}/shops/{catalog.business.slug}/c/{catalog.slug}")
        for listing in catalog.listings:
            if listing.is_active:
                urls.append(f"{base}/shops/{catalog.business.slug}/c/{catalog.slug}/{listing.slug}")
    xml = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for url in urls:
        xml.append(f"<url><loc>{url}</loc></url>")
    xml.append("</urlset>")
    return Response("\n".join(xml), media_type="application/xml")
