from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user
from app.models import LISTING_COMMISSION, CommissionRequest, User
from app.schemas import CommissionCreateIn, CommissionOut, CommissionQuoteIn
from app.services.catalog import get_visible_listing
from app.services.notifications import notify_commission, notify_order
from app.services.orders import create_commission_order, is_seller_staff

router = APIRouter(prefix="/api/commissions", tags=["Commissions"])


def _load(db: Session, request_id: int, user: User) -> CommissionRequest:
    row = db.get(CommissionRequest, request_id)
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Commission request not found.")
    if user.is_platform_admin:
        return row
    if row.buying_user_id == user.id:
        return row
    if user.business_id and row.selling_business_id == user.business_id:
        return row
    if user.business_id and row.buying_business_id == user.business_id:
        return row
    raise HTTPException(status.HTTP_404_NOT_FOUND, "Commission request not found.")


@router.get("", response_model=list[CommissionOut])
def list_commissions(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[CommissionRequest]:
    q = db.query(CommissionRequest)
    if user.is_platform_admin:
        return q.order_by(CommissionRequest.id.desc()).all()
    if user.business_id:
        return (
            q.filter(
                (CommissionRequest.selling_business_id == user.business_id)
                | (CommissionRequest.buying_business_id == user.business_id)
            )
            .order_by(CommissionRequest.id.desc())
            .all()
        )
    return q.filter(CommissionRequest.buying_user_id == user.id).order_by(CommissionRequest.id.desc()).all()


@router.post("", response_model=CommissionOut, status_code=201)
def create_commission(
    payload: CommissionCreateIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> CommissionRequest:
    listing = get_visible_listing(db, payload.listing_id, user)
    if not listing or listing.kind != LISTING_COMMISSION:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That listing is not open for commissions.")
    seller_id = listing.catalog.business_id
    if user.business_id == seller_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "A shop cannot commission itself.")
    row = CommissionRequest(
        listing_id=listing.id,
        buying_user_id=user.id,
        buying_business_id=user.business_id,
        selling_business_id=seller_id,
        brief=payload.brief,
        pay_later=payload.pay_later,
    )
    db.add(row)
    db.flush()
    notify_commission(db, row)
    db.commit()
    db.refresh(row)
    return row


@router.patch("/{request_id}", response_model=CommissionOut)
def quote_commission(
    request_id: int,
    payload: CommissionQuoteIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> CommissionRequest:
    row = _load(db, request_id, user)
    if not user.is_platform_admin and not is_seller_staff(user, row.selling_business_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the selling shop can quote.")
    changed = row.quoted_price != payload.quoted_price or row.status != (payload.status or "quoted")
    row.quoted_price = payload.quoted_price
    row.status = payload.status or "quoted"
    if changed and row.status == "quoted":
        notify_commission(db, row)
    db.commit()
    db.refresh(row)
    return row


@router.post("/{request_id}/accept", response_model=CommissionOut)
def accept_commission(
    request_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> CommissionRequest:
    row = _load(db, request_id, user)
    if row.buying_user_id != user.id and not (user.business_id and row.buying_business_id == user.business_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the buyer can accept a quote.")
    if row.status != "quoted" or row.quoted_price is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Wait for a quote first.")
    listing = get_visible_listing(db, row.listing_id, user)
    if not listing:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Listing is no longer available.")
    order = create_commission_order(
        db,
        user,
        listing,
        row.quoted_price,
        notes=f"Commission #{row.id}: {row.brief[:200]}",
        pay_later=False,
    )
    row.status = "accepted"
    row.order_id = order.id
    notify_order(db, order, "created")
    db.commit()
    db.refresh(row)
    return row
