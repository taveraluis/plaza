import logging
from datetime import date, datetime

from sqlalchemy.orm import Session, selectinload
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.database import SessionLocal
from app.models import RecurringOrder, User
from app.schemas import OrderLineIn
from app.services.notifications import notify_order
from app.services.orders import create_order, load_order

logger = logging.getLogger(__name__)


def local_today() -> date:
    try:
        return datetime.now(ZoneInfo(get_settings().timezone)).date()
    except Exception:
        return date.today()


def process_due_recurring(_db: Session | None = None) -> list[int]:
    today = local_today()
    weekday = today.weekday()
    created_ids: list[int] = []
    db = SessionLocal()
    try:
        rows = (
            db.query(RecurringOrder)
            .options(selectinload(RecurringOrder.items))
            .filter(RecurringOrder.is_active.is_(True), RecurringOrder.weekday == weekday)
            .all()
        )
        row_ids = [r.id for r in rows]
    finally:
        db.close()

    for row_id in row_ids:
        session = SessionLocal()
        try:
            row = (
                session.query(RecurringOrder)
                .options(selectinload(RecurringOrder.items))
                .filter(RecurringOrder.id == row_id, RecurringOrder.is_active.is_(True))
                .with_for_update()
                .first()
            )
            if not row or row.last_run_date == today:
                continue
            if row.skip_next:
                row.skip_next = False
                row.last_run_date = today
                session.commit()
                continue
            user = session.get(User, row.created_by_user_id)
            if not user or not user.is_active or user.business_id != row.buying_business_id:
                user = (
                    session.query(User)
                    .filter(User.business_id == row.buying_business_id, User.is_active.is_(True))
                    .first()
                )
            if not user:
                continue
            items = [
                OrderLineIn(listing_id=i.listing_id, quantity=i.quantity, variant_id=i.variant_id)
                for i in row.items
            ]
            if not items:
                continue
            order = create_order(
                session,
                user,
                row.selling_business_id,
                items,
                row.wants_shipping,
                None,
                None,
                notes=f"Recurring: {row.name}. {row.notes}".strip(),
                pay_later=False,
                recurring_id=row.id,
            )
            row.last_run_date = today
            session.commit()
            loaded = load_order(session, order.id)
            if loaded:
                notify_order(session, loaded, "created")
            created_ids.append(order.id)
        except Exception:
            logger.exception("Failed to submit recurring order %s", row_id)
            session.rollback()
        finally:
            session.close()
    return created_ids
