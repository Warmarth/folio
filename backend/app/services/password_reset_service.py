"""Forgot password: emails a link that sets a new password.

A link works once, for an hour. Only a fingerprint of its secret is stored, so a copy of the
database cannot be used to reset anyone's password.
"""
import hashlib
import logging
import os
import secrets
import threading
from datetime import datetime, timedelta, timezone

import bcrypt
from sqlalchemy import func

from app.database import db
from app.models import PasswordReset, User
from app.services.email_client import send_email

LINK_LIFETIME = timedelta(hours=1)
MAX_LINKS_PER_HOUR = 3   # per account
WEBSITE = "https://folio-frontend-chi.vercel.app"


def _fingerprint(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def find_user(email):
    """Ignores capital letters, but prefers the exact spelling: sign-up allows both."""
    users = User.query.filter(func.lower(User.email) == email.lower()).all()
    return next((u for u in users if u.email == email), users[0] if users else None)


def _send(email, link):
    try:
        send_email(email, "Reset your Folio password", (
            "Someone asked to reset the password of your Folio account.\n\n"
            f"Choose a new password here:\n{link}\n\n"
            "The link works once and expires in an hour. If you did not ask for this, ignore this email."
        ))
    except Exception as err:   # Brevo's answer can explain it, for example an unverified sender
        detail = err.read().decode("utf-8", "replace")[:300] if hasattr(err, "read") else ""
        logging.error("password reset: email not sent: %s %s", err, detail)


def request_reset(email):
    """Emails a link if the account exists. Says nothing either way, so that nobody can use
    this to find out who has an account."""
    user = find_user(email)
    if user is None:
        return
    now = datetime.now(timezone.utc)
    recent = PasswordReset.query.filter(
        PasswordReset.user_id == user.id, PasswordReset.created_at > now - timedelta(hours=1)
    ).count()
    if recent >= MAX_LINKS_PER_HOUR:
        logging.warning("password reset: an account asked too often")
        return

    token = secrets.token_urlsafe(32)
    db.session.add(PasswordReset(user_id=user.id, token_hash=_fingerprint(token), expires_at=now + LINK_LIFETIME))
    db.session.commit()

    website = (os.getenv("FRONTEND_URL") or WEBSITE).rstrip("/")
    # After the #, the secret stays in the browser and out of server logs.
    link = f"{website}/reset-password#{token}"
    # In the background, so the answer takes as long whether or not the account exists.
    threading.Thread(target=_send, args=(user.email, link), daemon=True).start()


def reset_password(token, password):
    """Returns the account's email, or None if the link is unknown, used or expired."""
    now = datetime.now(timezone.utc)
    reset = PasswordReset.query.filter_by(token_hash=_fingerprint(token)).first()
    if reset is None:
        return None
    password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    # One statement, so the same link cannot be used twice at the same moment.
    used = PasswordReset.query.filter(
        PasswordReset.id == reset.id, PasswordReset.used_at.is_(None), PasswordReset.expires_at > now
    ).update({"used_at": now}, synchronize_session=False)
    if not used:
        db.session.rollback()
        return None
    # The account's other links stop working too.
    PasswordReset.query.filter(
        PasswordReset.user_id == reset.user_id, PasswordReset.used_at.is_(None)
    ).update({"used_at": now}, synchronize_session=False)
    User.query.filter_by(id=reset.user_id).update(
        {"password_hash": password_hash, "session": User.session + 1}, synchronize_session=False)
    email = db.session.query(User.email).filter_by(id=reset.user_id).scalar()
    db.session.commit()
    return email
