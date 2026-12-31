"""Jobs that an outside timer, such as cron-job.org, starts by calling an address."""
import hmac
import os

from flask import Blueprint, current_app, jsonify, request

from app.services import email_client
from app.services.language_report_service import start_report

tasks = Blueprint("tasks", __name__, url_prefix="/tasks")


@tasks.route("/language-report", methods=["GET", "POST"])
def language_report():
    key = os.getenv("TASK_KEY", "").strip()
    if not key or not os.getenv("REPORT_EMAIL", "").strip() or not email_client.is_configured():
        return jsonify({"message": "The language report is not set up"}), 503
    if not hmac.compare_digest(request.headers.get("X-Task-Key", "").strip().encode(), key.encode()):
        return jsonify({"message": "Wrong or missing X-Task-Key"}), 401

    if start_report(current_app._get_current_object()):
        return jsonify({"message": "The report is on its way"}), 202
    return jsonify({"message": "This month's report was already sent"}), 200
