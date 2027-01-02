import re

import bcrypt
from flask import request,jsonify,Blueprint
from sqlalchemy.exc import IntegrityError
from app.database import db
from app.models import User, RoleEnum
from app.services import email_client
from app.services.password_reset_service import find_user, request_reset, reset_password
from app.services.limits import GuessLimit, client_address
from flask_jwt_extended import create_access_token

auth = Blueprint("auth",__name__)

# Wrong passwords. The second limit covers someone who tries one account from many places; it is
# higher, so that a stranger cannot easily lock the owner out. A new password lifts both.
guesses = GuessLimit(limit=10, window=15 * 60)           # for one account from one address
account_guesses = GuessLimit(limit=50, window=15 * 60)   # for one account from anywhere
# Many people can share one address, such as a school or a phone network, so these are generous.
sign_ups = GuessLimit(limit=30, window=60 * 60)
reset_requests = GuessLimit(limit=30, window=60 * 60)

EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
NO_PASSWORD = bcrypt.hashpw(b"no such account", bcrypt.gensalt())
PASSWORD_RULE = "Use a password of 8 to 72 characters"


def _values(*names):
    """The named texts from the request, or None if any is missing."""
    data = request.get_json(silent=True)
    values = [data.get(n) if isinstance(data, dict) else None for n in names]
    return values if all(isinstance(v, str) and v.strip() for v in values) else None


def _good_password(password):
    return len(password) >= 8 and len(password.encode("utf-8")) <= 72   # bcrypt uses at most 72 bytes


@auth.route("/register", methods=["POST"])
def register():
    values = _values("email", "password", "role")
    if values is None:
        return jsonify({"message": "email, password and role are required"}), 400
    email, password, role = values
    email = email.strip().lower()

    if role not in ("learner", "mentor"):
        return jsonify({"message": "Invalid role"}), 400
    if len(email) > 200 or not EMAIL.fullmatch(email):
        return jsonify({"message": "Enter a full email address, such as you@example.com"}), 400
    if not _good_password(password):
        return jsonify({"message": PASSWORD_RULE}), 400
    if not sign_ups.allow(client_address()):
        return jsonify({"message": "Too many new accounts from here. Try again in an hour."}), 429
    if find_user(email):
        return jsonify({"message": "user already exists"}), 409

    password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    db.session.add(User(email=email, password_hash=password_hash, role=RoleEnum(role)))
    try:
        db.session.commit()
    except IntegrityError:   # the same address twice at the same moment
        db.session.rollback()
        return jsonify({"message": "user already exists"}), 409
    return jsonify({"message": f"{role} successfully created!"}), 201


@auth.route("/login", methods=["POST"])
def login():
    values = _values("email", "password")
    if values is None:
        return jsonify({"message": "email and password are required"}), 400
    email, password = values
    email = email.strip()

    account = email.lower()
    here = (account, client_address())
    if not guesses.allow(here) or not account_guesses.allow(account):
        return jsonify({"message": "Too many wrong tries. Wait 15 minutes, or reset your password."}), 429

    user = find_user(email)
    # Checks something even when there is no such account, so that both answers take as long.
    stored = user.password_hash.encode("utf-8") if user else NO_PASSWORD
    if not bcrypt.checkpw(password.encode("utf-8")[:72], stored) or user is None:
        return jsonify({"message": "invalid email or password"}), 401
    guesses.forget(here)
    account_guesses.forget(account)

    # Said only to someone who knows the password
    if user.suspended_at:
        return jsonify({"message": "This account is suspended. Contact Folio for help."}), 403
    return jsonify({
        "message": "login successful !!",
        "access_token": create_access_token(identity=user.id, additional_claims={"session": user.session}),
        "role": user.role.value,
    }), 200


@auth.route("/forgot-password", methods=["POST"])
def forgot_password():
    values = _values("email")
    if values is None:
        return jsonify({"message": "email is required"}), 400

    if not email_client.is_configured():
        return jsonify({"message": "Password reset is not available right now"}), 503

    if not reset_requests.allow(client_address()):
        return jsonify({"message": "Too many requests from here. Try again in an hour."}), 429

    request_reset(values[0].strip())
    return jsonify({"message": "If that email has an account, a link is on its way."}), 200


@auth.route("/reset-password", methods=["POST"])
def set_new_password():
    values = _values("token", "password")
    if values is None:
        return jsonify({"message": "token and password are required"}), 400
    token, password = values
    if not _good_password(password):
        return jsonify({"message": PASSWORD_RULE}), 400

    email = reset_password(token, password)
    if email is None:
        return jsonify({"message": "This link has expired or was already used. Ask for a new one."}), 400
    account = email.lower()
    account_guesses.forget(account)
    guesses.forget((account, client_address()))
    return jsonify({"message": "Your password has been changed."}), 200
