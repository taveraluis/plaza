import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from unittest.mock import patch

from app.config import get_settings


def approved_order(client):
    client.post("/api/auth/register", json={"username": "buyer", "password": "password1"})
    shop = client.get("/api/shops/pastrypastry").json()
    product = client.get("/api/shops/pastrypastry/catalogs/retail").json()["listings"][0]
    order = client.post("/api/orders", json={
        "selling_business_id": shop["id"],
        "items": [{"listing_id": product["id"], "quantity": 2}],
        "contact_type": "phone", "contact_value": "555-0100",
    }).json()
    response = client.patch(f"/api/orders/{order['id']}", json={"status": "approved"})
    assert response.status_code == 200
    return response.json()


def send_event(client, session, kind="completed"):
    body = json.dumps({"type": f"checkout.session.{kind}", "object": "event",
                       "data": {"object": session}})
    timestamp = int(time.time())
    signature = hmac.new(b"whsec_test", f"{timestamp}.{body}".encode(), hashlib.sha256).hexdigest()
    return client.post("/api/payments/webhook", content=body,
                       headers={"Stripe-Signature": f"t={timestamp},v1={signature}"})


def test_stripe_checkout(client, monkeypatch):
    order = approved_order(client)
    path = f"/api/payments/{order['id']}"
    assert client.post(path + "/checkout").status_code == 503
    monkeypatch.setattr(get_settings(), "stripe_secret_key", "sk_test_dummy")
    monkeypatch.setattr(get_settings(), "stripe_webhook_secret", "whsec_test")
    with patch("stripe.checkout.Session.create") as create:
        create.return_value = SimpleNamespace(id="cs_first", url="https://checkout.stripe.com/test")
        assert client.post(path + "/checkout").json()["url"] == create.return_value.url
        assert client.post(path + "/checkout").status_code == 200
        assert create.call_count == 1
        price = create.call_args.kwargs["line_items"][0]["price_data"]
        assert price["unit_amount"] == int(float(order["total"]) * 100)
        assert price["currency"] == "mxn"
        assert client.post(path + "/collect").status_code == 409
        assert client.post("/api/payments/webhook", content=b"{}").status_code == 400
        session = {"id": "cs_first", "object": "checkout.session", "metadata": create.call_args.kwargs["metadata"],
                   "client_reference_id": order["public_ref"]}
        assert send_event(client, session, "expired").status_code == 200
        create.return_value.id = "cs_second"
        assert client.post(path + "/checkout").status_code == 200
        assert create.call_count == 2
    session.update(id="cs_second", currency="mxn", payment_status="paid",
                   payment_intent="pi_mock", amount_total=1)
    assert send_event(client, session).status_code == 409
    session["amount_total"] = price["unit_amount"]
    for _ in range(2):
        assert send_event(client, session).status_code == 200
    assert client.get("/api/orders").json()[0]["payment_status"] == "paid"
    assert len(client.get("/api/payments").json()) == 1
    assert client.get("/notifications").text.count("Pago confirmado") == 1
    assert client.post(path + "/checkout").status_code == 409


def test_direct_collection(client):
    order = approved_order(client)
    path = f"/api/payments/{order['id']}/collect"
    assert client.post(path).status_code == 200
    assert client.post(path).status_code == 409
    assert client.get("/api/orders").json()[0]["payment_status"] == "recorded"
