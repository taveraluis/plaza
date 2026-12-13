from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from app.config import get_settings
from app.database import SessionLocal
from app.models import Alert, Business, OrderReminder, PushDelivery, PushSubscription, User
from app.services.delivery import process_jobs

API = "/api/notifications"
DEVICE = {"endpoint": "https://web.push.apple.com/test", "keys": {"p256dh": "test", "auth": "test"}}


def order_for_customer(client):
    client.post("/api/auth/register", json={"username": "customer", "password": "password1"})
    shop = client.get("/api/shops/pastrypastry").json()
    listing = client.get("/api/shops/pastrypastry/catalogs/retail").json()["listings"][0]
    with SessionLocal.begin() as db:
        db.add(User(username="owner", business_id=shop["id"], business_role="admin", password_hash="unused"))
        other = db.query(Business).filter(Business.id != shop["id"]).first()
        db.add(User(username="other", business_id=other.id, business_role="manager", password_hash="unused"))
    contact = {"preferred_contact_type": "phone", "preferred_contact_value": "5550100"}
    assert client.patch("/api/auth/contact", json=contact).status_code == 200
    return client.post("/api/orders", json={"selling_business_id": shop["id"],
                       "items": [{"listing_id": listing["id"], "quantity": 2}]}).json()


def due_now(model):
    with SessionLocal.begin() as db:
        db.query(model).update({"due": datetime.now(UTC) - timedelta(seconds=2)})


def test_history_role_and_reminder(client):
    order = order_for_customer(client)
    url = f"/api/orders/{order['id']}"
    assert client.patch(url, json={"notes": "Cambio"}).status_code == 200
    due_now(OrderReminder)
    process_jobs()
    process_jobs()
    with SessionLocal() as db:
        seller = db.query(User).filter_by(username="owner").one()
        alerts = db.query(Alert).filter_by(user_id=seller.id).all()
        assert {a.category for a in alerts} == {"sales", "reminders"}
        assert len(alerts) == 3
        assert all(a.url == f"/orders?role=received#order-{order['id']}" for a in alerts)
        assert not db.query(Alert).filter_by(user_id=db.query(User).filter_by(username="other").one().id).count()
    for _ in range(2):
        assert client.patch(url, json={"status": "approved"}).status_code == 200
    assert client.get(API + "/unread").json()["count"] == 2
    assert "Pedido aprobado" in client.get("/notifications").text
    client.post(API + "/read")
    assert client.get(API + "/unread").json()["count"] == 0
    with SessionLocal() as db:
        assert db.query(Alert).filter_by(user_id=seller.id, unread=True).count() == 3


def test_delivery_and_logout(client, monkeypatch):
    order = order_for_customer(client)
    assert client.put(API + "/subscription", json={**DEVICE, "endpoint": "http://localhost/a"}).status_code == 400
    saved = client.put(API + "/subscription", json=DEVICE).json()
    client.cookies.delete("plaza_device")
    second = client.put(API + "/subscription", json={**DEVICE, "endpoint": DEVICE["endpoint"]+"2"}).json()
    assert second["id"] != saved["id"]
    assert client.put(API + "/preferences/orders?enabled=false").status_code == 200
    url = f"/api/orders/{order['id']}"
    client.patch(url, json={"status": "approved"})
    with SessionLocal() as db:
        assert db.query(PushDelivery).count() == 0
    client.put(API + "/preferences/orders?enabled=true")
    client.patch(url, json={"status": "ready"})
    monkeypatch.setattr(get_settings(), "vapid_public_key", "test")
    monkeypatch.setattr(get_settings(), "vapid_private_key", "test")
    with patch("app.services.delivery.send", side_effect=[503, 201, 410]) as send:
        process_jobs()
        with SessionLocal() as db:
            assert db.query(PushDelivery).one().attempts == 1
        due_now(PushDelivery)
        process_jobs()
        assert send.call_count == 3
    with SessionLocal() as db:
        assert db.query(PushDelivery).count() == 0
        assert db.query(PushSubscription).count() == 1
    client.put(API + "/subscription", json={**DEVICE, "endpoint": DEVICE["endpoint"]+"3"})
    client.post("/api/auth/logout")
    with SessionLocal() as db:
        assert not db.query(PushSubscription).filter_by(endpoint=DEVICE["endpoint"]+"3").count()


def test_revoked_role_and_approved_reminder(client, monkeypatch):
    order = order_for_customer(client)
    with SessionLocal.begin() as db:
        owner = db.query(User).filter_by(username="owner").one()
        device = PushSubscription(user_id=owner.id, endpoint=DEVICE["endpoint"], p256dh="a", auth="b")
        db.add(device)
        db.flush()
        alert = db.query(Alert).filter_by(user_id=owner.id).first()
        db.add(PushDelivery(alert_id=alert.id, subscription_id=device.id))
        owner.business_role = None
        owner.business_id = None
    client.patch(f"/api/orders/{order['id']}", json={"status": "approved"})
    due_now(OrderReminder)
    monkeypatch.setattr(get_settings(), "vapid_public_key", "test")
    monkeypatch.setattr(get_settings(), "vapid_private_key", "test")
    with patch("app.services.delivery.send") as send:
        process_jobs()
        send.assert_not_called()
    with SessionLocal() as db:
        assert db.query(OrderReminder).count() == 0
        assert db.query(Alert).filter_by(category="reminders").count() == 0
        assert db.query(PushDelivery).count() == 0


def test_signed_encrypted_delivery(monkeypatch):
    from base64 import urlsafe_b64encode
    from types import SimpleNamespace
    import http_ece
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    from app.services.delivery import send

    def encode(data):
        return urlsafe_b64encode(data).decode().rstrip("=")

    receiver = ec.generate_private_key(ec.SECP256R1())
    public = receiver.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    auth = b"0123456789abcdef"
    device = SimpleNamespace(endpoint=DEVICE["endpoint"], p256dh=encode(public), auth=encode(auth))
    alert = SimpleNamespace(title="Aviso", body="Texto privado", id=3, url="/orders?role=placed#order-1")
    key = ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value
    monkeypatch.setattr(get_settings(), "vapid_private_key", encode(key.to_bytes(32, "big")))
    with patch("requests.Session.post") as post:
        post.return_value.status_code = 201
        assert send(device, alert) == 201
        params = post.call_args.kwargs
        assert not params["allow_redirects"]
        assert "authorization" in {name.lower() for name in params["headers"]}
        data = http_ece.decrypt(params["data"], private_key=receiver, auth_secret=auth, version="aes128gcm")
        assert alert.url in data.decode()
