from decimal import Decimal

from sqlalchemy.orm import Session

from app.models import (
    LISTING_PHYSICAL,
    VISIBILITY_PRIVATE,
    VISIBILITY_PUBLIC,
    VISIBILITY_RESTRICTED,
    Business,
    Catalog,
    Listing,
    ShopCategory,
    SystemSettings,
)
from app.services.catalog import slugify


CATEGORIES = [
    {
        "slug": "food",
        "name": "Comida",
        "min_qty_pricing": True,
        "recurring": True,
        "pickup": True,
        "physical_ship": True,
    },
    {
        "slug": "manual-crafts",
        "name": "Oficios",
        "variants": True,
        "inventory": True,
        "physical_ship": True,
        "pickup": True,
    },
    {
        "slug": "art",
        "name": "Arte",
        "digital_delivery": True,
        "custom_quote": True,
        "physical_ship": True,
        "pickup": True,
    },
    {
        "slug": "services",
        "name": "Servicios",
        "booking": True,
        "custom_quote": True,
        "digital_delivery": True,
        "physical_ship": False,
        "pickup": False,
    },
]

def _category(db: Session, slug: str) -> ShopCategory:
    return db.query(ShopCategory).filter(ShopCategory.slug == slug).one()


def _listing(
    catalog_id: int, name: str, desc: str, price: str, slug: str | None = None, **extra
) -> Listing:
    return Listing(
        catalog_id=catalog_id,
        name=name,
        slug=slug or slugify(name),
        description=desc,
        unit_price=Decimal(price),
        **extra,
    )


def seed_if_empty(db: Session) -> None:
    from app.config import get_settings

    if db.query(SystemSettings).first():
        return
    db.add(SystemSettings())
    db.add_all(ShopCategory(**row) for row in CATEGORIES)
    db.flush()
    if not get_settings().seed_demo:
        db.commit()
        return

    pastry = Business(
        name="Horno del Centro",
        slug="pastrypastry",
        category_id=_category(db, "food").id,
        email="hello@pastrypastry.example",
        preferred_contact_type="email",
        preferred_contact_value="hello@pastrypastry.example",
        notes="Pan dulce, hojaldres y postres de temporada.",
        allow_unpaid_orders=True,
        simulated_payment_label="Tarjeta del negocio (simulado)",
        shipping_flat_cost=Decimal("50"),
        banner_url="/static/media/shop0.jpg",
    )
    db.add(pastry)
    db.flush()

    retail = Catalog(
        business_id=pastry.id,
        name="Vitrina",
        slug="retail",
        description="Disponible para cualquier visitante.",
        visibility=VISIBILITY_PUBLIC,
        seo_title="Vitrina | Horno del Centro",
        seo_description="Croissants, tartas y pasteles.",
    )
    wholesale = Catalog(
        business_id=pastry.id,
        name="Mayoreo para cafés",
        slug="cafe-wholesale",
        description="Charolas para negocios autorizados.",
        visibility=VISIBILITY_RESTRICTED,
        seo_title="Mayoreo para cafés",
        seo_description="Charolas para cafés asociados.",
    )
    draft = Catalog(
        business_id=pastry.id,
        name="Notas de cocina",
        slug="scratch",
        description="Solo lo ve el personal del negocio.",
        visibility=VISIBILITY_PRIVATE,
    )
    db.add_all([retail, wholesale, draft])
    db.flush()

    retail_items = [
        ("Croissant de mantequilla", "Hojaldre crujiente, horneado por la mañana.", "45.00", 2, 12, "38.00", "butter-croissant"),
        ("Croissant de almendra", "Relleno de frangipane, con almendra tostada.", "55.00", 2, 12, "48.00", "almond-croissant"),
        ("Tarta de limón", "Crema cítrica con superficie caramelizada.", "60.00", 1, 8, "52.00", "lemon-tart"),
        ("Brownie de chocolate", "Centro húmedo y chocolate oscuro.", "48.00", 1, None, None, "chocolate-bundt"),
        ("Rol de pistache", "Hojaldre con crema de pistache.", "65.00", 2, 10, "54.00", "seasonal-kouign-amann"),
    ]
    retail_items.extend([
        ("Chocolatín", "Hojaldre y chocolate amargo.", "48", 1, None, None, "chocolatin"),
        ("Rol de canela", "Canela, mantequilla y glaseado.", "42", 1, None, None, "canela"),
        ("Danés de fresa", "Crema pastelera y fresas frescas.", "58", 1, None, None, "danes"),
        ("Galleta de chocolate", "Chocolate oscuro y sal de mar.", "32", 1, None, None, "galleta"),
    ])
    photos = [0, 3, 7, 8, 6, 1, 2, 4, 5]
    for photo, (name, desc, price, min_qty, after, pref, slug) in zip(photos, retail_items):
        db.add(
            _listing(
                retail.id,
                name,
                desc,
                price,
                slug=slug,
                image_url=f"/static/media/bake{photo}.jpg",
                kind=LISTING_PHYSICAL,
                min_order_qty=min_qty,
                preferential_after_qty=after,
                preferential_unit_price=Decimal(pref) if pref else None,
            )
        )
    db.add(
        _listing(
            wholesale.id,
            "Charola de croissant",
            "Mayoreo de ejemplo: $10 cada uno, mínimo 5, $8 a partir de 10 en el mismo pedido.",
            "10.00",
            slug="item-x-tray-croissant",
            kind=LISTING_PHYSICAL,
            min_order_qty=5,
            preferential_after_qty=10,
            preferential_unit_price=Decimal("8.00"),
        )
    )
    db.add(
        _listing(
            wholesale.id,
            "Charola de roles",
            "Roles de naranja y cardamomo para la vitrina del café.",
            "3.80",
            slug="morning-bun-tray",
            kind=LISTING_PHYSICAL,
            min_order_qty=12,
            preferential_after_qty=24,
            preferential_unit_price=Decimal("3.20"),
        )
    )
    db.add(
        _listing(
            draft.id,
            "Croissant de prueba",
            "Pieza de prueba, solo para el personal.",
            "1.00",
            slug="test-laminate-croissant",
            kind=LISTING_PHYSICAL,
            min_order_qty=1,
        )
    )

    for photo, name, category, item, description, price, kind in [
        (1, "Barro Norte", "manual-crafts", "Taza pintada a mano", "Cerámica de alta temperatura en tonos del desierto.", "320", "physical"),
        (2, "Casa Dalia", "services", "Taller floral", "Crea un ramo con flores de temporada en nuestro estudio.", "580", "appointment"),
        (3, "Tinta Local", "art", "Serigrafía por encargo", "Diseñamos una edición de arte impreso para tu espacio.", "650", "commission"),
    ]:
        slug = slugify(name)
        image = f"/static/media/shop{photo}.jpg"
        shop = Business(
            name=name, slug=slug, category_id=_category(db, category).id,
            email=f"{slug}@example.com", preferred_contact_type="email",
            preferred_contact_value=f"{slug}@example.com", notes=description,
            banner_url=image, shipping_flat_cost=0 if photo != 1 else 60,
        )
        db.add(shop)
        db.flush()
        catalog = Catalog(business_id=shop.id, name="Colección", slug="coleccion",
                          description=description, visibility=VISIBILITY_PUBLIC)
        db.add(catalog)
        db.flush()
        db.add(_listing(catalog.id, item, description, price, kind=kind, image_url=image,
                        duration_minutes=90 if kind == "appointment" else None))

    db.commit()
