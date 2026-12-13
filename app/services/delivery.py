import json
import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import requests
from pywebpush import WebPushException, webpush

from app.config import get_settings
from app.database import SessionLocal
from app.models import Alert, Order, OrderReminder, PushDelivery, PushMute, PushSubscription, User
from app.services.notifications import inbox, notify_order, remember_notice

logger = logging.getLogger(__name__)


def supported_endpoint(endpoint):
    try:
        url = urlsplit(endpoint)
        return (url.scheme == "https" and url.netloc in {
            "fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com",
            "push.services.mozilla.com", "push.apple.com",
        } and len(url.path) > 1 and not url.fragment)
    except ValueError:
        return False


class PushSession(requests.Session):
    def post(self, *args, **kwargs):
        return super().post(*args, **kwargs, allow_redirects=False)


def send(device, alert):
    settings = get_settings()
    with PushSession() as http:
        response = webpush(
            subscription_info={"endpoint": device.endpoint, "keys": {
                "p256dh": device.p256dh, "auth": device.auth}},
            data=json.dumps({"title": alert.title, "body": alert.body, "url": alert.url,
                             "tag": f"plaza-{alert.id}"}, ensure_ascii=False),
            vapid_private_key=settings.vapid_private_key,
            vapid_claims={"sub": settings.vapid_subject},
            timeout=5, ttl=900, requests_session=http,
        )
        return response.status_code


def deliver(db, job, now):
    device = db.get(PushSubscription, job.subscription_id)
    user = db.get(User, device.user_id) if device else None
    alert = inbox(db, user).filter_by(id=job.alert_id).first() if user and user.is_active else None
    if not alert or db.get(PushMute, (user.id, alert.category)) or not supported_endpoint(device.endpoint):
        db.delete(job)
        return
    try:
        code = send(device, alert)
    except WebPushException as exc:
        code = getattr(exc.response, "status_code", 0)
    except Exception as exc:
        logger.warning("Push transport error: %s", type(exc).__name__)
        code = 0

    if 200 <= code < 300:
        db.delete(job)
        return
    if (not code or code in (408, 429) or code >= 500) and job.attempts < 4:
        job.attempts += 1
        job.due = now + timedelta(seconds=15 * 3 ** (job.attempts - 1))
        return
    logger.warning("Push delivery failed for device %s (%s)", device.id, code)
    if code in (404, 410):
        db.query(PushDelivery).filter_by(subscription_id=device.id).delete(synchronize_session=False)
        db.delete(device)
    else:
        db.delete(job)
    remember_notice(db, user.id, "No se pudo enviar un aviso. Revisa tus dispositivos en Cuenta.")


def process_jobs():
    settings = get_settings()
    for model in (OrderReminder, PushDelivery):
        if model is PushDelivery and not (settings.vapid_public_key and settings.vapid_private_key):
            continue
        for _ in range(30):
            with SessionLocal.begin() as db:
                now = datetime.now(UTC)
                job = (db.query(model).filter(model.due <= now).order_by(model.due)
                       .with_for_update(skip_locked=True).first())
                if not job:
                    break
                if model is PushDelivery:
                    deliver(db, job, now)
                else:
                    order = db.get(Order, job.order_id)
                    if order and ((job.kind == "pending" and order.status == "pending") or
                                  (job.kind == "appointment" and order.status == "approved" and
                                   now - job.due.replace(tzinfo=UTC) < timedelta(hours=1))):
                        notify_order(db, order, job.kind)
                    db.delete(job)
