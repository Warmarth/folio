"""Prices and payments. Everything is in naira; only Paystack is told kobo.

A payment counts only after Folio has asked Paystack about it. What a browser or a webhook says is
just a reason to ask.
"""
import logging
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import func

from app.database import db
from app.models import BillingSettings, Payment, RoleEnum, User, _iso_utc
from app.services import paystack_client as paystack
from app.services.password_reset_service import WEBSITE

PLAYGROUND_DAYS = 30
MIN_PRICE, MAX_PRICE = 100, 1_000_000
MIN_CUT, MAX_CUT = 5, 50


def _utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)   # dates are stored without a timezone


def is_whole(value, low, high):
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def settings():
    return db.session.get(BillingSettings, 1) or BillingSettings(id=1, playground_price=None, course_cut=10)


def change_settings(price, cut, admin):
    """Returns what is wrong, or None once it is saved."""
    if price is not None and not is_whole(price, MIN_PRICE, MAX_PRICE):
        return f"The playground price must be a whole number from {MIN_PRICE:,} to {MAX_PRICE:,} naira"
    if not is_whole(cut, MIN_CUT, MAX_CUT):
        return f"Folio's share must be a whole number from {MIN_CUT} to {MAX_CUT} percent"
    if price is not None and not paystack.is_configured():
        return "Add PAYSTACK_SECRET_KEY to the API first. Until then nobody could pay, so the playgrounds stay free."
    db.session.merge(BillingSettings(id=1, playground_price=price, course_cut=cut))
    db.session.commit()
    logging.warning("admin %s set the playground price to %s and the course share to %s%%", admin.id, price, cut)
    return None


def playground(user):
    """Whether this person may use the playgrounds, and what it costs. Mentors never pay."""
    price = settings().playground_price if user.role == RoleEnum.learner and paystack.is_configured() else None
    until = user.playground_until
    return {
        "price": price,
        "days": PLAYGROUND_DAYS,
        "until": _iso_utc(until) if until and until > _utcnow() else None,
        "locked": price is not None and not (until and until > _utcnow()),
    }


def owns(user_id, course_id):
    return db.session.query(Payment.id).filter(
        Payment.user_id == user_id, Payment.course_id == course_id, Payment.paid_at.isnot(None)).first() is not None


def start(user, amount, course=None, subaccount=None):
    """Begins a payment. Returns Paystack's page, or None if an earlier try turns out to be paid already."""
    course_id = course.id if course else None
    earlier = Payment.query.filter(
        Payment.user_id == user.id, Payment.course_id == course_id, Payment.paid_at.is_(None),
        Payment.created_at > _utcnow() - timedelta(days=1)).order_by(Payment.created_at.desc()).first()
    if earlier and check(earlier) == "paid":   # they paid but never came back: do not charge them twice
        return None
    payment = Payment(user_id=user.id, course_id=course_id, amount=amount, cut=settings().course_cut if course else 100)
    db.session.add(payment)
    db.session.commit()
    website = (os.getenv("FRONTEND_URL") or WEBSITE).rstrip("/")
    try:
        return paystack.start(user.email, amount, payment.id, f"{website}/dashboard/payment",
                              subaccount, amount * payment.cut)   # naira x percent is kobo
    except paystack.PaystackError:
        db.session.delete(payment)   # nobody was given a page to pay on
        db.session.commit()
        raise


def check(payment):
    """Asks Paystack about a payment and records it once: "paid", "waiting" or "failed"."""
    if payment.paid_at:
        return "paid"
    try:
        found = paystack.look_up(payment.id)
    except paystack.PaystackError as err:
        if err.status in (400, 404):   # Paystack never heard of it, so nothing was paid
            return "failed"
        raise
    if found.get("status") != "success":
        return "failed" if found.get("status") in ("failed", "abandoned", "reversed") else "waiting"
    if found.get("currency") != "NGN" or found.get("amount") != payment.amount * 100:
        logging.error("payment %s: expected %s naira, Paystack says %s %s kobo",
                      payment.id, payment.amount, found.get("currency"), found.get("amount"))
        return "failed"
    _record(payment)
    return "paid"


def _record(payment):
    now = _utcnow()
    # One statement, so the webhook and the browser cannot both count the same payment.
    first = Payment.query.filter(Payment.id == payment.id, Payment.paid_at.is_(None)).update(
        {"paid_at": now}, synchronize_session=False)
    if first and payment.course_id is None:
        user = User.query.filter_by(id=payment.user_id).populate_existing().with_for_update().one()
        user.playground_until = max(now, user.playground_until or now) + timedelta(days=PLAYGROUND_DAYS)
    db.session.commit()
    db.session.refresh(payment)


def _payment(row):
    return {
        "id": row.id,
        "email": row.user.email,
        "course": row.course.title if row.course else None,
        "amount": row.amount,
        "folio_share": row.amount * row.cut / 100,
        "paid_at": _iso_utc(row.paid_at),
    }


def for_admin():
    now = _utcnow()
    paid = Payment.query.filter(Payment.paid_at >= now - timedelta(days=30))

    def total(query, value):
        return float(query.with_entities(func.coalesce(func.sum(value), 0)).scalar())

    courses = paid.filter(Payment.course_id.isnot(None))
    current = settings()
    return {
        "playground_price": current.playground_price,
        "course_cut": current.course_cut,
        "paystack_ready": paystack.is_configured(),
        "test_mode": os.getenv("PAYSTACK_SECRET_KEY", "").strip().startswith("sk_test_"),
        "subscribers": User.query.filter(User.playground_until > now).count(),
        "month": {
            "playgrounds": total(paid.filter(Payment.course_id.is_(None)), Payment.amount),
            "courses": total(courses, Payment.amount),
            "courses_folio": total(courses, Payment.amount * Payment.cut) / 100,
        },
        "latest": [_payment(p) for p in
                   Payment.query.filter(Payment.paid_at.isnot(None)).order_by(Payment.paid_at.desc()).limit(20)],
    }
