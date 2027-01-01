"""Folio's admins: who they are, signing in, and what they see about learners and mentors.

An admin is an address in ADMIN_EMAILS, such as "ada@example.com, ben@example.com". They choose a
password from a link sent to that address, so nobody can become an admin without owning it.
"""
import hashlib
import logging
import os
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

import bcrypt
from sqlalchemy import case, func, or_

from app.database import db
from app.models import (Admin, Exercise, MentorLearner, MentorLearnerStatusEnum, Profile, RoleEnum,
                        Submit_Exercise, User, _iso_utc)
from app.services.email_client import send_email
from app.services.password_reset_service import WEBSITE

LINK_LIFETIME = timedelta(hours=1)
LINK_PAUSE = timedelta(minutes=2)   # between two emails to the same admin
PAGE_SIZE = 20
NO_PASSWORD = bcrypt.hashpw(b"no such admin", bcrypt.gensalt()).decode("utf-8")


def _utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)   # dates are stored without a timezone


def admin_emails():
    return {e.strip().lower() for e in os.getenv("ADMIN_EMAILS", "").split(",") if e.strip()}


class GuessLimit:
    """Stops password guessing. In memory, which works because Folio runs as one process."""

    def __init__(self, limit, window):
        self.limit, self.window = limit, window
        self.lock, self.tries = threading.Lock(), {}

    def allow(self, key):
        """Counts a try, and says whether it may go ahead."""
        now = time.monotonic()
        with self.lock:
            self.tries = {k: v for k, v in self.tries.items() if now - v[1] < self.window}
            count, since = self.tries.get(key, (0, now))
            if count >= self.limit:
                return False
            self.tries[key] = (count + 1, since)
            return True

    def forget(self, key):
        with self.lock:
            self.tries.pop(key, None)


# Few people are admins, so one limit per address is enough. A new password lifts it.
guesses = GuessLimit(limit=10, window=15 * 60)


def sign_in(email, password):
    """Returns the admin, None if the details are wrong, or False after too many tries."""
    email = email.strip().lower()
    if email not in admin_emails():
        bcrypt.checkpw(password.encode("utf-8")[:72], NO_PASSWORD.encode("utf-8"))   # take as long
        return None
    if not guesses.allow(email):
        return False
    admin = Admin.query.filter_by(email=email).first()
    stored = (admin and admin.password_hash) or NO_PASSWORD
    if not bcrypt.checkpw(password.encode("utf-8")[:72], stored.encode("utf-8")) or stored == NO_PASSWORD:
        return None
    guesses.forget(email)
    return admin


def find_admin(admin_id, session):
    """The admin a sign-in belongs to, if it still counts."""
    admin = db.session.get(Admin, admin_id)
    if admin is None or admin.session != session or admin.email not in admin_emails():
        return None
    return admin


def _fingerprint(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _send(email, link):
    try:
        send_email(email, "Set your Folio admin password", (
            "Someone asked to set the password of your Folio admin account.\n\n"
            f"Choose a password here:\n{link}\n\n"
            "The link works once and expires in an hour. If you did not ask for this, ignore this email."
        ))
    except Exception as err:
        detail = err.read().decode("utf-8", "replace")[:300] if hasattr(err, "read") else ""
        logging.error("admin password: email not sent: %s %s", err, detail)


def request_link(email):
    """Emails a link that sets a password, for the first time or after forgetting it."""
    email = email.strip().lower()
    if email not in admin_emails():
        return
    now = _utcnow()
    admin = Admin.query.filter_by(email=email).first()
    if admin is None:
        admin = Admin(email=email)
        db.session.add(admin)
    elif admin.link_sent_at and now - admin.link_sent_at < LINK_PAUSE:
        return
    token = secrets.token_urlsafe(32)
    admin.link_hash, admin.link_sent_at = _fingerprint(token), now
    db.session.commit()
    website = (os.getenv("FRONTEND_URL") or WEBSITE).rstrip("/")
    threading.Thread(target=_send, args=(email, f"{website}/admin/set-password#{token}"), daemon=True).start()


def set_password(token, password):
    """Returns False if the link is unknown, used or expired."""
    link = _fingerprint(token)
    admin = Admin.query.filter(Admin.link_hash == link, Admin.link_sent_at > _utcnow() - LINK_LIFETIME).first()
    if admin is None or admin.email not in admin_emails():
        return False
    email = admin.email
    password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    # One statement, so the same link cannot be used twice at the same moment.
    used = Admin.query.filter(Admin.link_hash == link).update(
        {"password_hash": password_hash, "link_hash": None, "session": Admin.session + 1}, synchronize_session=False)
    db.session.commit()
    if used:
        guesses.forget(email)
    return bool(used)


# --- What is happening on Folio --------------------------------------------------------------

def _submission(row):
    return {
        "id": row.id,
        "learner_id": row.user_id,
        "learner_name": row.user.profile.name if row.user and row.user.profile else None,
        "exercise_name": row.exercise.title,
        "is_completed": row.is_completed,
        "reviewed_at": _iso_utc(row.reviewed_at),
        "submitted_at": _iso_utc(row.submitted_at),
    }


def overview():
    week = _utcnow() - timedelta(days=7)
    people = dict(db.session.query(User.role, func.count(User.id)).group_by(User.role).all())
    sent = Submit_Exercise.query.filter(Submit_Exercise.submitted_at >= week)
    return {
        "learners": people.get(RoleEnum.learner, 0),
        "mentors": people.get(RoleEnum.mentor, 0),
        "suspended": User.query.filter(User.suspended_at.isnot(None)).count(),
        "exercises": Exercise.query.count(),
        "week": {
            "new_people": User.query.filter(User.created_at >= week).count(),
            "active_learners": sent.with_entities(func.count(func.distinct(Submit_Exercise.user_id))).scalar(),
            "submissions": sent.count(),
            "passed": sent.filter(Submit_Exercise.is_completed.is_(True)).count(),
        },
        "waiting": {
            "reviews": Submit_Exercise.query.filter(Submit_Exercise.reviewed_at.is_(None)).count(),
            "requests": MentorLearner.query.filter_by(status=MentorLearnerStatusEnum.pending).count(),
        },
        "latest": [_submission(s) for s in
                   Submit_Exercise.query.order_by(Submit_Exercise.submitted_at.desc()).limit(10)],
    }


def _person(user, name):
    return {
        "id": user.id,
        "name": name,
        "email": user.email,
        "role": user.role.value,
        "total_xp": user.total_xp,
        "joined_at": _iso_utc(user.created_at),
        "suspended_at": _iso_utc(user.suspended_at),
    }


def people(role, search, page):
    query = db.session.query(User, Profile.name).outerjoin(Profile, Profile.user_id == User.id)
    if role in ("learner", "mentor"):
        query = query.filter(User.role == RoleEnum(role))
    elif role == "suspended":
        query = query.filter(User.suspended_at.isnot(None))
    if search:
        query = query.filter(or_(User.email.icontains(search, autoescape=True),
                                 Profile.name.icontains(search, autoescape=True)))
    total = query.count()
    rows = query.order_by(User.created_at.desc(), User.id).offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE).all()

    # When each of them was last seen working: learners submit, mentors review.
    ids = [user.id for user, _ in rows]
    last = dict(db.session.query(Submit_Exercise.user_id, func.max(Submit_Exercise.submitted_at))
                .filter(Submit_Exercise.user_id.in_(ids)).group_by(Submit_Exercise.user_id).all())
    last.update(db.session.query(Exercise.created_by, func.max(Submit_Exercise.reviewed_at))
                .join(Submit_Exercise, Submit_Exercise.exercise_id == Exercise.id)
                .filter(Exercise.created_by.in_(ids)).group_by(Exercise.created_by).all())
    return {
        "people": [{**_person(user, name), "last_active_at": _iso_utc(last.get(user.id))} for user, name in rows],
        "total": total,
        "page": page,
        "pages": max(1, -(-total // PAGE_SIZE)),
    }


def person(user_id):
    """One learner or mentor: who they work with and what they have done. None if unknown."""
    user = db.session.get(User, user_id)
    if user is None:
        return None
    is_mentor = user.role == RoleEnum.mentor
    data = _person(user, user.profile.name if user.profile else None)
    data["bio"] = user.profile.bio if user.profile else None

    links = MentorLearner.query.filter(
        (MentorLearner.mentor_id if is_mentor else MentorLearner.learner_id) == user.id,
        MentorLearner.status.in_([MentorLearnerStatusEnum.active, MentorLearnerStatusEnum.pending]),
    ).order_by(MentorLearner.requested_at.desc())
    data["partners"] = [{
        "id": row.learner_id if is_mentor else row.mentor_id,
        "name": (row.to_dict()["learner_name"] if is_mentor else row.to_dict()["mentor_name"]),
        "status": row.status.value,
        "since": _iso_utc(row.responded_at or row.requested_at),
    } for row in links]

    work = Submit_Exercise.query
    if is_mentor:
        work = work.join(Exercise).filter(Exercise.created_by == user.id)
        data["exercises"] = Exercise.query.filter_by(created_by=user.id).count()
    else:
        work = work.filter(Submit_Exercise.user_id == user.id)
    total, passed, reviewed = work.with_entities(
        func.count(Submit_Exercise.id),
        func.sum(case((Submit_Exercise.is_completed.is_(True), 1), else_=0)),
        func.count(Submit_Exercise.reviewed_at),
    ).one()
    data["submissions"] = {"total": total, "passed": int(passed or 0), "reviewed": reviewed}
    data["latest"] = [_submission(s) for s in work.order_by(Submit_Exercise.submitted_at.desc()).limit(10)]
    return data


def set_suspended(user_id, suspended, admin):
    """Keeps someone out, or lets them back in. Nothing of theirs is deleted. False if unknown."""
    user = db.session.get(User, user_id)
    if user is None:
        return False
    if suspended != bool(user.suspended_at):
        user.suspended_at = _utcnow() if suspended else None
        db.session.commit()
        logging.warning("admin %s %s account %s", admin.id, "suspended" if suspended else "restored", user.id)
    return True
