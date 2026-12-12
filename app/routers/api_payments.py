import stripe
from fastapi import APIRouter, Depends, Request, HTTPException

from app.config import get_settings
from app.services.payments import lock_order, record_collected, settle, start_checkout
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.deps import get_current_user
from app.models import Order, Payment, User
from app.schemas import PaymentOut

router = APIRouter(prefix="/api/payments", tags=["Payments"])


@router.get("", response_model=list[PaymentOut], summary="Payment history")
def list_payments(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[Payment]:
    q = db.query(Payment).join(Order).options(selectinload(Payment.order))
    if user.is_platform_admin:
        return q.order_by(Payment.id.desc()).all()
    if user.business_id:
        return (
            q.filter(
                (Order.buying_business_id == user.business_id) | (Order.selling_business_id == user.business_id)
            )
            .order_by(Payment.id.desc())
            .all()
        )
    return q.filter(Order.buying_user_id == user.id).order_by(Payment.id.desc()).all()


@router.post("/{order_id}/checkout")
def checkout(order_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return {"url": start_checkout(db, lock_order(db, order_id), user)}


@router.post("/{order_id}/collect")
def collect(order_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    record_collected(db, lock_order(db, order_id), user)
    return {"ok": True}


async def signed_event(request: Request):
    settings = get_settings()
    if not settings.stripe_enabled:
        raise HTTPException(503, "Stripe desactivado.")
    try:
        return stripe.Webhook.construct_event(
            await request.body(), request.headers.get("stripe-signature", ""),
            settings.stripe_webhook_secret,
        )
    except (ValueError, stripe.SignatureVerificationError) as exc:
        raise HTTPException(400, "Firma inválida.") from exc


@router.post("/webhook")
def webhook(event=Depends(signed_event), db: Session = Depends(get_db)):
    settle(db, event)
    return {"ok": True}
