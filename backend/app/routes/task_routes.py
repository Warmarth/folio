"""Jobs that an outside timer, such as cron-job.org, starts by calling an address."""
import hmac
import os

from flask import Blueprint, current_app, jsonify, request

from app.services import email_client
from app.services.language_report_service import start_report

tasks = Blueprint("tasks", __name__, url_prefix="/tasks")


def _tidy(key):
    """Drops what is easily copied along with a key: spaces, quotes and a full stop."""
    return (key or "").strip(" \t\r\n\"'.")


def _sent_key():
    """The key from the X-Task-Key header or, for timers with a login form, the password."""
    login = request.authorization
    password = login.password if login and login.type == "basic" else None
    return _tidy(request.headers.get("X-Task-Key") or password)


@tasks.route("/language-report", methods=["GET", "POST"])
def language_report():
    key = _tidy(os.getenv("TASK_KEY"))
    if not key or not os.getenv("REPORT_EMAIL", "").strip() or not email_client.is_configured():
        return jsonify({"message": "The language report is not set up"}), 503
    sent = _sent_key()
    if not sent:
        return jsonify({"message": "No key arrived. Send it in a header named X-Task-Key, or as the login password"}), 401
    if not hmac.compare_digest(sent.encode(), key.encode()):
        return jsonify({"message": f"A key of {len(sent)} characters arrived, but it is not the TASK_KEY that Folio has"}), 401

    if start_report(current_app._get_current_object()):
        return jsonify({"message": "The report is on its way"}), 202
    return jsonify({"message": "This month's report was already sent"}), 200
