"""The admin side of Folio, under /api/admin. Its sign-ins do not work anywhere else, and the ones
of learners and mentors do not work here."""
from datetime import timedelta
from functools import wraps

from flask import Blueprint, g, jsonify, request
from flask_jwt_extended import create_access_token, get_jwt, verify_jwt_in_request

from app.services import admin_service as service
from app.services import billing_service, email_client

admin = Blueprint("admin", __name__)


def admin_required(view):
    @wraps(view)
    def checked(*args, **kwargs):
        verify_jwt_in_request()
        token = get_jwt()
        g.admin = service.find_admin(token["sub"], token.get("session")) if token.get("kind") == "admin" else None
        if g.admin is None:
            return jsonify({"message": "Sign in as an admin"}), 401
        return view(*args, **kwargs)
    return checked


def _text(*names):
    """The named values from the request, or None if any is missing."""
    data = request.get_json(silent=True)
    values = [data.get(n) if isinstance(data, dict) else None for n in names]
    return values if all(isinstance(v, str) and v.strip() for v in values) else None


@admin.post("/login")
def login():
    values = _text("email", "password")
    if values is None:
        return jsonify({"message": "Enter your email and password"}), 400
    found = service.sign_in(*values)
    if found is False:
        return jsonify({"message": "Too many wrong tries. Wait 15 minutes, or set a new password."}), 429
    if found is None:
        return jsonify({"message": "Wrong email or password"}), 401
    token = create_access_token(identity=found.id, expires_delta=timedelta(hours=8),
                                additional_claims={"kind": "admin", "session": found.session})
    return jsonify({"access_token": token, "email": found.email}), 200


@admin.post("/password-link")
def password_link():
    values = _text("email")
    if values is None:
        return jsonify({"message": "Enter your email"}), 400
    if not email_client.is_configured():
        return jsonify({"message": "Email is not set up, so a link cannot be sent"}), 503
    service.request_link(values[0])
    return jsonify({"message": "If that email belongs to an admin, a link is on its way."}), 200


@admin.post("/set-password")
def set_password():
    values = _text("token", "password")
    # bcrypt uses at most 72 bytes
    if values is None or len(values[1]) < 12 or len(values[1].encode("utf-8")) > 72:
        return jsonify({"message": "Use a password of 12 to 72 characters"}), 400
    if not service.set_password(*values):
        return jsonify({"message": "This link has expired or was already used. Ask for a new one."}), 400
    return jsonify({"message": "Your password is set."}), 200


@admin.get("/overview")
@admin_required
def overview():
    return jsonify({**service.overview(), "email": g.admin.email}), 200


@admin.get("/people")
@admin_required
def people():
    page = min(max(request.args.get("page", 1, type=int), 1), 100_000)
    return jsonify(service.people(request.args.get("role"), request.args.get("search", "").strip()[:100], page)), 200


@admin.get("/people/<user_id>")
@admin_required
def person(user_id):
    found = service.person(user_id)
    return (jsonify(found), 200) if found else (jsonify({"message": "Nobody found"}), 404)


@admin.patch("/people/<user_id>")
@admin_required
def change_person(user_id):
    data = request.get_json(silent=True)
    suspended = data.get("suspended") if isinstance(data, dict) else None
    if not isinstance(suspended, bool):
        return jsonify({"message": "suspended must be true or false"}), 400
    if not service.set_suspended(user_id, suspended, g.admin):
        return jsonify({"message": "Nobody found"}), 404
    return jsonify(service.person(user_id)), 200


@admin.get("/billing")
@admin_required
def see_billing():
    return jsonify(billing_service.for_admin()), 200


@admin.put("/billing")
@admin_required
def change_billing():
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    problem = billing_service.change_settings(data.get("playground_price"), data.get("course_cut"), g.admin)
    if problem:
        return jsonify({"message": problem}), 400
    return jsonify(billing_service.for_admin()), 200
