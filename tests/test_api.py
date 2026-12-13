def register_admin(client):
    response = client.post("/api/auth/register", json={"username": "baker", "password": "password1"})
    assert response.status_code == 200
    return response


def category_id(client, slug):
    cats = client.get("/api/categories").json()
    return next(c["id"] for c in cats if c["slug"] == slug)


def pastry_shop(client):
    return client.get("/api/shops/pastrypastry").json()


def create_cafe(client, allowlist_on_pastry=True):
    food = category_id(client, "food")
    created = client.post(
        "/api/admin/businesses",
        json={
            "name": "Cafe Flour",
            "category_id": food,
            "email": "cafe@example.com",
            "preferred_contact_type": "phone",
            "preferred_contact_value": "555-0100",
            "admin_username": "cafelead",
            "admin_password": "password1",
        },
    )
    assert created.status_code == 200
    cafe = created.json()
    if allowlist_on_pastry:
        pastry = pastry_shop(client)
        patched = client.patch(
            f"/api/admin/businesses/{pastry['id']}",
            json={"restricted_buyer_ids": [cafe["id"]]},
        )
        assert patched.status_code == 200
    return cafe


def wholesale_item(client):
    catalog = client.get("/api/shops/pastrypastry/catalogs/cafe-wholesale").json()
    return next(p for p in catalog["listings"] if p["slug"] == "item-x-tray-croissant")


def test_only_four_categories(client):
    slugs = {c["slug"] for c in client.get("/api/categories").json()}
    assert slugs == {"food", "manual-crafts", "art", "services"}


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["marketplace"] == "Plaza"


def test_logged_in_user_can_change_own_password(client):
    register_admin(client)
    page = client.get("/account")
    assert page.status_code == 200
    assert 'action="/api/auth/password"' in page.text
    denied = client.post(
        "/api/auth/password",
        json={
            "current_password": "wrong-pass",
            "new_password": "password2",
            "new_password_confirm": "password2",
        },
    )
    assert denied.status_code == 400
    mismatch = client.post(
        "/api/auth/password",
        json={
            "current_password": "password1",
            "new_password": "password2",
            "new_password_confirm": "password3",
        },
    )
    assert mismatch.status_code == 400
    changed = client.post(
        "/api/auth/password",
        json={
            "current_password": "password1",
            "new_password": "password2",
            "new_password_confirm": "password2",
        },
    )
    assert changed.status_code == 200
    client.post("/api/auth/logout")
    old = client.post("/api/auth/login", json={"username": "baker", "password": "password1"})
    assert old.status_code == 401
    new = client.post("/api/auth/login", json={"username": "baker", "password": "password2"})
    assert new.status_code == 200


def test_guest_can_see_public_catalog_only(client):
    catalogs = client.get("/api/shops/pastrypastry/catalogs").json()
    slugs = {c["slug"] for c in catalogs}
    assert "retail" in slugs
    assert "cafe-wholesale" not in slugs
    assert "scratch" not in slugs
    assert all(c["visibility"] == "public" for c in catalogs)


def test_first_user_is_platform_admin_and_creates_business_with_admin(client):
    register_admin(client)
    me = client.get("/api/auth/me").json()
    assert me["is_platform_admin"] is True
    cafe = create_cafe(client)
    assert cafe["email"] == "cafe@example.com"
    client.post("/api/auth/logout")
    login = client.post("/api/auth/login", json={"username": "cafelead", "password": "password1"})
    assert login.status_code == 200
    me = client.get("/api/auth/me").json()
    assert me["business_role"] == "admin"
    assert me["business_id"] == cafe["id"]


def test_restricted_catalog_and_preferential_math(client):
    register_admin(client)
    create_cafe(client)
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "cafelead", "password": "password1"})
    item = wholesale_item(client)
    pastry = pastry_shop(client)

    too_small = client.post(
        "/api/orders/quote",
        json={"selling_business_id": pastry["id"], "items": [{"listing_id": item["id"], "quantity": 2}]},
    )
    assert too_small.status_code == 200
    body = too_small.json()
    assert body["ok"] is False
    assert body["conflicts"][0]["min_order_qty"] == 5

    priced = client.post(
        "/api/orders/quote",
        json={"selling_business_id": pastry["id"], "items": [{"listing_id": item["id"], "quantity": 15}]},
    )
    assert priced.json()["total"] == "140.00"

    order = client.post(
        "/api/orders",
        json={
            "selling_business_id": pastry["id"],
            "items": [{"listing_id": item["id"], "quantity": 15}],
            "wants_shipping": False,
        },
    )
    assert order.status_code == 201
    assert order.json()["payments"] == []
    assert order.json()["selling_business_id"] == pastry["id"]
    assert order.json()["buying_business_id"] == client.get("/api/auth/me").json()["business_id"]


def test_guest_cannot_submit_order(client):
    retail = client.get("/api/shops/pastrypastry/catalogs/retail").json()
    product = retail["listings"][0]
    pastry = pastry_shop(client)
    response = client.post(
        "/api/orders",
        json={"selling_business_id": pastry["id"], "items": [{"listing_id": product["id"], "quantity": 4}]},
    )
    assert response.status_code == 401


def test_pay_later_when_seller_allows(client):
    register_admin(client)
    client.post(
        "/api/auth/register",
        json={
            "username": "eater",
            "password": "password1",
            "preferred_contact_type": "phone",
            "preferred_contact_value": "555-0199",
        },
    )
    pastry = pastry_shop(client)
    retail = client.get("/api/shops/pastrypastry/catalogs/retail").json()
    croissant = next(p for p in retail["listings"] if p["slug"] == "butter-croissant")
    order = client.post(
        "/api/orders",
        json={
            "selling_business_id": pastry["id"],
            "items": [{"listing_id": croissant["id"], "quantity": 2}],
            "pay_later": True,
        },
    )
    assert order.status_code == 201
    assert order.json()["payment_status"] == "unpaid"
    assert order.json()["payments"] == []


def test_variant_order_on_a_shop_created_by_admin(client):
    register_admin(client)
    crafts = category_id(client, "manual-crafts")
    created = client.post(
        "/api/admin/businesses",
        json={
            "name": "Taller Norte",
            "category_id": crafts,
            "email": "taller@example.com",
            "preferred_contact_type": "phone",
            "preferred_contact_value": "555-0142",
            "admin_username": "talleradmin",
            "admin_password": "password1",
        },
    )
    assert created.status_code == 200
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "talleradmin", "password": "password1"})
    catalog = client.post("/api/business/catalogs", json={"name": "Temporada", "visibility": "public"})
    assert catalog.status_code == 201
    listing = client.post(
        "/api/business/listings",
        json={
            "catalog_id": catalog.json()["id"],
            "name": "Chamarra",
            "unit_price": "128.00",
            "stock": 4,
        },
    )
    assert listing.status_code == 201
    variant = client.post(
        f"/api/business/listings/{listing.json()['id']}/variants",
        json={"name": "M", "stock": 2},
    )
    assert variant.status_code == 201
    client.post("/api/auth/logout")
    client.post(
        "/api/auth/register",
        json={
            "username": "shopper",
            "password": "password1",
            "preferred_contact_type": "email",
            "preferred_contact_value": "a@b.c",
        },
    )
    response = client.post(
        "/api/orders",
        json={
            "selling_business_id": created.json()["id"],
            "items": [{"listing_id": listing.json()["id"], "quantity": 1, "variant_id": variant.json()["id"]}],
        },
    )
    assert response.status_code == 201
    assert response.json()["payments"] == []


def test_last_admin_cannot_demote(client):
    register_admin(client)
    create_cafe(client, allowlist_on_pastry=False)
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "cafelead", "password": "password1"})
    me = client.get("/api/auth/me").json()
    response = client.patch(f"/api/business/users/{me['id']}", json={"business_role": "manager"})
    assert response.status_code == 400


def test_manager_cannot_edit_payments(client):
    register_admin(client)
    create_cafe(client, allowlist_on_pastry=False)
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "cafelead", "password": "password1"})
    staff = client.post(
        "/api/business/users",
        json={"username": "cafemgr", "password": "password1", "business_role": "manager"},
    )
    assert staff.status_code == 200
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "cafemgr", "password": "password1"})
    denied = client.patch("/api/business/me", json={"shipping_flat_cost": "1.00"})
    assert denied.status_code == 403


TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_business_can_set_logo_banner_and_socials(client):
    register_admin(client)
    create_cafe(client, allowlist_on_pastry=False)
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "cafelead", "password": "password1"})

    logo = client.post("/api/business/logo", files={"file": ("logo.png", TINY_PNG, "image/png")})
    assert logo.status_code == 200
    assert "/static/uploads/business-" in logo.json()["logo_url"]
    assert logo.json()["logo_url"].endswith("-logo.png")

    banner = client.post("/api/business/banner", files={"file": ("banner.png", TINY_PNG, "image/png")})
    assert banner.status_code == 200
    assert banner.json()["banner_url"].endswith("-banner.png")

    profile = client.patch(
        "/api/business/profile",
        json={
            "instagram_url": "instagram.com/cafeflour",
            "whatsapp_url": "https://wa.me/526641111111",
            "website_url": "",
        },
    )
    assert profile.status_code == 200
    assert profile.json()["instagram_url"] == "https://instagram.com/cafeflour"
    assert profile.json()["whatsapp_url"] == "https://wa.me/526641111111"
    phone = client.patch("/api/business/profile", json={"whatsapp_url": "664 111 1111", "hours_text": "9 a 5", "pickup_note": "En el local", "notes": "Cafe del centro"})
    assert phone.status_code == 200
    assert phone.json()["whatsapp_url"] == "https://wa.me/6641111111"
    assert phone.json()["hours_text"] == "9 a 5"

    page = client.get("/shops/cafe-flour")
    assert page.status_code == 200
    html = page.text
    assert 'class="shop-logo"' in html
    assert 'class="shop-banner"' in html
    assert "https://instagram.com/cafeflour" in html
    assert "Instagram @cafeflour" in html
    assert "WhatsApp" in html
    assert 'aria-label="Redes de Cafe Flour"' in html
    assert 'property="og:image"' in html
    assert html.split('property="og:image"', 1)[1].split(">", 1)[0].endswith('-logo.png"')
    assert "9 a 5" in html
    assert "/shops/cafe-flour/qr.svg" in html
    catalog = client.post("/api/business/catalogs", json={"name": "Mostrador", "visibility": "public"})
    assert catalog.status_code == 201
    dashboard = client.get("/business")
    assert "Apariencia de la tienda" in dashboard.text
    assert 'name="instagram_url"' in dashboard.text
    assert "Cambiar logo" in dashboard.text
    assert "Cambiar banner" in dashboard.text
    assert "Precio unitario" in dashboard.text
    assert "Así aparece en la vitrina" in dashboard.text


def test_b2b_recurring_against_restricted_catalog(client):
    register_admin(client)
    create_cafe(client)
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "cafelead", "password": "password1"})
    item = wholesale_item(client)
    pastry = pastry_shop(client)
    created = client.post(
        "/api/recurring",
        json={
            "selling_business_id": pastry["id"],
            "name": "Friday trays",
            "weekday": 4,
            "items": [{"listing_id": item["id"], "quantity": 15}],
        },
    )
    assert created.status_code == 201
    assert created.json()["selling_business_id"] == pastry["id"]

    page = client.get("/account")
    assert page.status_code == 200
    html = page.text
    assert 'select name="selling_business_id" id="recurring-vendor"' in html
    assert 'id="recurring-listing"' in html
    assert 'id="recurring-qty"' in html
    assert "Horno del Centro" in html
    assert f'value="{pastry["id"]}"' in html
    assert "Elige un negocio" in html
    assert "Agregar artículo" in html
    assert 'input name="selling_business_id"' not in html
    assert 'name="lines"' not in html
    assert "precio estimado" in html
    assert "$140.00" in html


def test_commission_quote_path(client):
    register_admin(client)
    art = category_id(client, "art")
    shop = client.post(
        "/api/admin/businesses",
        json={
            "name": "Estudio Tinta",
            "category_id": art,
            "email": "ink@example.com",
            "preferred_contact_type": "email",
            "preferred_contact_value": "ink@example.com",
            "admin_username": "inkadmin",
            "admin_password": "password1",
        },
    )
    assert shop.status_code == 200
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "inkadmin", "password": "password1"})
    catalog = client.post("/api/business/catalogs", json={"name": "Mesa", "visibility": "public"})
    assert catalog.status_code == 201
    listing = client.post(
        "/api/business/listings",
        json={
            "catalog_id": catalog.json()["id"],
            "name": "Retrato",
            "kind": "commission",
            "unit_price": "0",
            "digital_note": "PNG",
        },
    )
    assert listing.status_code == 201
    portrait_id = listing.json()["id"]
    shop_id = shop.json()["id"]
    client.post("/api/auth/logout")
    client.post(
        "/api/auth/register",
        json={
            "username": "patron",
            "password": "password1",
            "preferred_contact_type": "email",
            "preferred_contact_value": "p@example.com",
        },
    )
    req = client.post(
        "/api/commissions",
        json={"listing_id": portrait_id, "brief": "A fox in a raincoat, full color."},
    )
    assert req.status_code == 201
    cart = client.post(
        "/api/orders/quote",
        json={"selling_business_id": shop_id, "items": [{"listing_id": portrait_id, "quantity": 1}]},
    )
    assert cart.json()["ok"] is False


def test_mobile_directory_orders_and_bootstrap(client):
    shops = client.get("/api/shops").json()
    assert shops[0]["category"]["slug"]
    assert shops[0]["category"]["name"]
    free = client.get("/api/shops", params={"free": "1"}).json()
    assert all(float(shop["shipping_flat_cost"]) == 0 for shop in free)
    assert "pastrypastry" not in {shop["slug"] for shop in free}

    guest = client.get("/api/orders", headers={"accept": "text/html"})
    assert guest.status_code == 401
    assert guest.headers["content-type"].startswith("application/json")
    assert isinstance(guest.json()["detail"], str)

    anon = client.get("/api/bootstrap", params={"free": "1"}).json()
    assert anon["me"] is None
    assert anon["settings"]["seo_title"]
    assert anon["categories"]
    assert {shop["slug"] for shop in anon["shops"]} == {shop["slug"] for shop in free}

    register_admin(client)
    signed = client.get("/api/bootstrap").json()
    assert signed["me"]["username"] == "baker"
    create_cafe(client, allowlist_on_pastry=False)
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "cafelead", "password": "password1"})
    catalog = client.post("/api/business/catalogs", json={"name": "Menu", "visibility": "public"})
    assert catalog.status_code == 201
    logo = client.post("/api/business/logo", files={"file": ("logo.png", TINY_PNG, "image/png")})
    assert logo.status_code == 200
    me = client.get("/api/business/me").json()
    public = client.get(f"/api/shops/{me['slug']}").json()
    from app.config import get_settings

    assert public["logo_url"].startswith(f"{get_settings().public_base_url.rstrip('/')}/static/uploads/")
    assert public["category"]["slug"] == "food"

    pastry = pastry_shop(client)
    retail = client.get("/api/shops/pastrypastry/catalogs/retail").json()
    croissant = next(item for item in retail["listings"] if item["slug"] == "butter-croissant")
    created = client.post(
        "/api/orders",
        json={
            "selling_business_id": pastry["id"],
            "items": [{"listing_id": croissant["id"], "quantity": croissant["min_order_qty"]}],
            "pay_later": True,
        },
    )
    assert created.status_code == 201
    order = created.json()
    assert order["selling_business_name"] == "Horno del Centro"
    assert order["selling_business_slug"] == "pastrypastry"
    assert order["buying_business_name"] == me["name"]
    assert order["buying_business_slug"] == me["slug"]

    placed = client.get("/api/orders", params={"role": "placed"}).json()
    assert [row["id"] for row in placed] == [order["id"]]
    assert client.get("/api/orders", params={"role": "received"}).json() == []
    assert client.get("/api/orders", params={"role": "nope"}).status_code == 400
    pending = client.get("/api/orders", params={"role": "placed", "status": "pending"}).json()
    assert [row["id"] for row in pending] == [order["id"]]
    assert client.get("/api/orders", params={"role": "placed", "status": "fulfilled"}).json() == []
    assert client.get("/api/orders", params={"status": "nope"}).status_code == 400
    page = client.get("/orders?role=placed&status=pending")
    assert page.status_code == 200
    assert "Pedidos hechos" in page.text
    assert order["public_ref"] in page.text
    assert "href=\"/orders?role=placed&status=approved\"" in page.text or "href='/orders?role=placed&status=approved'" in page.text

    client.post("/api/auth/logout")
    client.post(
        "/api/auth/register",
        json={
            "username": "pastrystaff",
            "password": "password1",
            "preferred_contact_type": "email",
            "preferred_contact_value": "staff@example.com",
        },
    )
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "baker", "password": "password1"})
    users = client.get("/api/admin/users").json()
    staff = next(user for user in users if user["username"] == "pastrystaff")
    assigned = client.patch(
        f"/api/admin/users/{staff['id']}",
        json={"business_id": pastry["id"], "business_role": "admin"},
    )
    assert assigned.status_code == 200
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "pastrystaff", "password": "password1"})
    incoming = client.get("/api/orders", params={"role": "received"}).json()
    assert [row["id"] for row in incoming] == [order["id"]]
    assert client.get("/api/orders", params={"role": "placed"}).json() == []
    ready = client.patch(f"/api/orders/{order['id']}", json={"status": "ready"})
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"
    page = client.get("/orders?role=received")
    assert "Listo para recoger" in page.text or "listo para recoger" in page.text


def test_directory_search_share_qr_and_push_auth(client):
    home = client.get("/")
    assert home.status_code == 200
    assert "Mercado en línea de emprendedores de Tijuana" in home.text
    assert 'class="enter" href="/login"' in home.text
    assert "Crear un usuario es necesario para hacer pedidos" in client.get("/register").text
    found = client.get("/", params={"q": "horno"})
    assert "Horno del Centro" in found.text
    missing = client.get("/", params={"q": "no-existe"})
    assert "Ningún negocio coincide" in missing.text
    qr = client.get("/shops/pastrypastry/qr.svg")
    assert qr.status_code == 200
    assert "svg" in qr.headers["content-type"]
    assert qr.text.startswith("<svg")
    retail = client.get("/shops/pastrypastry/c/retail/butter-croissant")
    assert retail.status_code == 200
    assert "wa.me/?text=" in retail.text
    assert "Los pagos se hacen directamente con el negocio." in retail.text

    register_admin(client)
    saved = client.put(
        "/api/notifications/subscription",
        json={"endpoint": "https://web.push.apple.com/a", "keys": {"p256dh": "k", "auth": "a"}},
    )
    assert saved.status_code == 200
    client.cookies.clear()  # Test a second browser without revoking the first.
    client.post(
        "/api/auth/register",
        json={
            "username": "other",
            "password": "password1",
            "preferred_contact_type": "phone",
            "preferred_contact_value": "555-0101",
        },
    )
    stolen = client.delete("/api/notifications/subscription", params={"endpoint": "https://web.push.apple.com/a"})
    assert stolen.status_code == 404
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "baker", "password": "password1"})
    gone = client.delete("/api/notifications/subscription", params={"endpoint": "https://web.push.apple.com/a"})
    assert gone.status_code == 200
