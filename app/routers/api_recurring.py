from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.deps import get_business_staff
from app.models import Business, RecurringItem, RecurringOrder, User
from app.schemas import OrderLineIn, RecurringCreateIn, RecurringOut, RecurringUpdateIn
from app.services.orders import quote_lines, raise_if_conflicts

router = APIRouter(prefix="/api/recurring", tags=["Recurring"])


def _load(db: Session, recurring_id: int, user: User) -> RecurringOrder:
    row = (
        db.query(RecurringOrder)
        .options(selectinload(RecurringOrder.items))
        .filter(RecurringOrder.id == recurring_id)
        .first()
    )
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Recurring order not found.")
    if not user.is_platform_admin and row.buying_business_id != user.business_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Recurring order not found.")
    return row


def _validate_items(db: Session, user: User, selling_business_id: int, items) -> None:
    if user.business_id == selling_business_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Standing orders must target another shop.")
    seller = db.get(Business, selling_business_id)
    if not seller or not seller.category or not seller.category.recurring:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Standing orders are only available from shops whose category allows them.",
        )
    lines = [
        OrderLineIn(listing_id=i.listing_id, quantity=i.quantity, variant_id=i.variant_id) for i in items
    ]
    quote = quote_lines(db, user, selling_business_id, lines, False)
    raise_if_conflicts(quote)


@router.get("", response_model=list[RecurringOut])
def list_recurring(db: Session = Depends(get_db), user: User = Depends(get_business_staff)) -> list[RecurringOrder]:
    q = db.query(RecurringOrder).options(selectinload(RecurringOrder.items))
    if not user.is_platform_admin:
        q = q.filter(RecurringOrder.buying_business_id == user.business_id)
    return q.order_by(RecurringOrder.id.desc()).all()


@router.post("", response_model=RecurringOut, status_code=201)
def create_recurring(
    payload: RecurringCreateIn, db: Session = Depends(get_db), user: User = Depends(get_business_staff)
) -> RecurringOrder:
    if not user.business_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Recurring orders belong to a business.")
    _validate_items(db, user, payload.selling_business_id, payload.items)
    row = RecurringOrder(
        buying_business_id=user.business_id,
        selling_business_id=payload.selling_business_id,
        created_by_user_id=user.id,
        name=payload.name,
        weekday=payload.weekday,
        wants_shipping=payload.wants_shipping,
        pay_later=payload.pay_later,
        notes=payload.notes,
    )
    db.add(row)
    db.flush()
    for item in payload.items:
        db.add(
            RecurringItem(
                recurring_id=row.id,
                listing_id=item.listing_id,
                quantity=item.quantity,
                variant_id=item.variant_id,
            )
        )
    db.commit()
    return _load(db, row.id, user)


@router.patch("/{recurring_id}", response_model=RecurringOut)
def update_recurring(
    recurring_id: int,
    payload: RecurringUpdateIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_business_staff),
) -> RecurringOrder:
    row = _load(db, recurring_id, user)
    data = payload.model_dump(exclude_unset=True)
    items = data.pop("items", None)
    for key, value in data.items():
        setattr(row, key, value)
    if items is not None:
        _validate_items(db, user, row.selling_business_id, payload.items or [])
        row.items.clear()
        db.flush()
        for item in payload.items or []:
            db.add(
                RecurringItem(
                    recurring_id=row.id,
                    listing_id=item.listing_id,
                    quantity=item.quantity,
                    variant_id=item.variant_id,
                )
            )
    db.commit()
    return _load(db, row.id, user)


@router.delete("/{recurring_id}")
def delete_recurring(
    recurring_id: int, db: Session = Depends(get_db), user: User = Depends(get_business_staff)
) -> dict:
    row = _load(db, recurring_id, user)
    db.delete(row)
    db.commit()
    return {"ok": True}
