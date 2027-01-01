"""POST /playground/run: checks the login, then asks the runner service to execute the code.

Needs two environment variables on the Flask service: RUNNER_URL and RUNNER_API_KEY
(see services/runner_client.py). Uses only the standard library.
"""
from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.database import db
from app.models import Exercise, User
from app.services.billing_service import playground
from app.services.runner_client import run_code, RunnerError
from app.services.sql_sandbox import MAX_PLAYGROUND_TABLES, MAX_SETUP_CHARS, SqlUnavailableError, run_sql

run_bp = Blueprint("run", __name__, url_prefix="/playground")

LANGUAGES = {"go", "python", "javascript", "typescript"}
MAX_CODE_CHARS = 50_000
MAX_STDIN_CHARS = 10_000

NOT_PAID = "The playgrounds need a subscription. Open the playground page to start one."


def is_locked():
    user = db.session.get(User, get_jwt_identity())
    return user is None or playground(user)["locked"]


def is_for_exercise(exercise_id, lang):
    """Exercises stay free, and their Run button comes here too."""
    found = db.session.get(Exercise, exercise_id) if isinstance(exercise_id, str) else None
    return found is not None and found.test_mode == "program" and found.language.value == lang


@run_bp.post("/run")
@jwt_required()
def run_code_route():
    data = request.get_json(silent=True) or {}
    lang = data.get("lang")
    code = data.get("code")
    stdin = data.get("stdin", "")

    if lang not in LANGUAGES:
        return jsonify({"error": "Unsupported language"}), 400
    if not isinstance(code, str) or not code.strip():
        return jsonify({"error": "Write some code first"}), 400
    if len(code) > MAX_CODE_CHARS:
        return jsonify({"error": "Code is too large"}), 413
    if not isinstance(stdin, str) or len(stdin) > MAX_STDIN_CHARS:
        return jsonify({"error": "Input is too large"}), 413
    if not is_for_exercise(data.get("exercise_id"), lang) and is_locked():
        return jsonify({"error": NOT_PAID}), 402

    try:
        return jsonify(run_code(str(get_jwt_identity()), lang, code, stdin)), 200
    except RunnerError as err:
        return jsonify({"error": err.message}), err.status


@run_bp.post("/sql")
@jwt_required()
def run_sql_route():
    """The SQL playground: makes the tables, runs the query, and forgets both."""
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    tables, code = data.get("tables", ""), data.get("code", "")
    if not isinstance(tables, str) or not isinstance(code, str):
        return jsonify({"message": "The tables and the query must be text"}), 400
    for name, text, most in (("tables", tables, MAX_PLAYGROUND_TABLES), ("query", code, MAX_SETUP_CHARS)):
        if len(text) > most:
            return jsonify({"message": f"Keep the {name} under {most:,} characters"}), 413
    if is_locked():
        return jsonify({"message": NOT_PAID}), 402
    try:
        return jsonify({"data": run_sql([(tables, code)])[0]}), 200
    except SqlUnavailableError as err:
        return jsonify({"message": str(err)}), 503
