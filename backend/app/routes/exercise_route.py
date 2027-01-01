from datetime import datetime, timedelta, timezone

from flask import request, jsonify, Blueprint
from app.database import db
from app.models import (
    Exercise, ExerciseTestCase, LanguageEnum,
    User, RoleEnum, LevelEnum, MentorLearner, MentorLearnerStatusEnum,
)
from app.services.code_grader import CodeGrader, GraderUnavailableError
from app.services.function_tests import read_expected
from app.services.sql_sandbox import SqlUnavailableError, make_checks
from app.services.web_files import WEB_ENTRY, read_files
from flask_jwt_extended import jwt_required, get_jwt_identity

# creating the skeleton name for the exercise api
exercise = Blueprint('exercises', __name__)

LANGUAGES = {lang.value for lang in LanguageEnum}
CODE_MODES = ("program", "function")
TEST_MODES = (*CODE_MODES, *WEB_ENTRY, "sql")   # the web ones have no tests: the AI checks the files
CATEGORIES = {"programming", "frontend", "backend", "database", "design", "business", "other"}
MAX_TEXT_CHARS = 20_000


def valid_text(value, limit=MAX_TEXT_CHARS):
    return isinstance(value, str) and len(value) <= limit
MAX_TEST_CASES = 10
MAX_FIELD_CHARS = 10_000
MAX_STARTER_CHARS = 20_000


def web_problem(mode, starter_code, test_cases):
    """What is wrong with a web exercise's starter files, or None. They are optional."""
    if mode not in WEB_ENTRY:
        return None
    if test_cases:
        return "web exercises have no test cases"
    return read_files(mode, starter_code)[1] if starter_code else None


def sql_test_cases(data):
    """Turns a mentor's tables and correct answer into test cases. Returns (cases, error message).
    Mentors never type the expected rows: Folio gets them by running the correct answer."""
    checks, _, problem = make_checks(data.get("tables"), data.get("hidden_tables") or "", data.get("solution"))
    if problem:
        return None, problem
    base = datetime.now(timezone.utc)
    return [ExerciseTestCase(**check, created_at=base + timedelta(microseconds=i))
            for i, check in enumerate(checks)], None


def with_solution(criteria, solution):
    """Keeps the correct answer with what only mentors and the AI see."""
    return f"{criteria.strip()}\n\nOne correct answer. Never show it to the learner:\n{solution.strip()}".strip()


def parse_test_cases(raw, mode="program"):
    """Turns the JSON list from a mentor into ExerciseTestCase objects.
    Returns (cases, None) on success or (None, error_message) on bad input."""
    if not isinstance(raw, list):
        return None, "test_cases must be a list"
    if len(raw) > MAX_TEST_CASES:
        return None, f"an exercise can have at most {MAX_TEST_CASES} test cases"

    base = datetime.now(timezone.utc)
    cases = []
    for i, item in enumerate(raw):
        n = i + 1
        if not isinstance(item, dict):
            return None, f"test case {n} must be an object"
        stdin = item.get("stdin", "")
        expected = item.get("expected_output")
        hidden = item.get("is_hidden", True)
        if not isinstance(stdin, str) or not isinstance(expected, str):
            return None, f"test case {n}: stdin and expected_output must be text"
        if not isinstance(hidden, bool):
            return None, f"test case {n}: is_hidden must be true or false"
        if len(stdin) > MAX_FIELD_CHARS or len(expected) > MAX_FIELD_CHARS:
            return None, f"test case {n} is too large"
        if mode == "function":
            if not stdin.strip() or not expected.strip():
                return None, f"test case {n} needs a call and the value it should return"
            _, problem = read_expected(expected)
            if problem:
                return None, f"test case {n}: {problem}"
        cases.append(ExerciseTestCase(
            stdin=stdin,
            expected_output=expected,
            is_hidden=hidden,
            # explicit, increasing timestamps keep the mentor's order
            created_at=base + timedelta(microseconds=i),
        ))
    return cases, None


@exercise.route('/create_exercise', methods=['POST'])
@jwt_required()
def create_exercise():
    levels = ("easy", "medium", "hard", "expert", "possible")
    xp_map = {
        "easy": 2,
        "medium": 3,
        "hard": 5,
        "expert": 7,
        "possible": 9
    }

    user_id = get_jwt_identity()
    user = User.query.get(user_id)

    if not user or user.role != RoleEnum.mentor:
        return jsonify({
            "message": "you must have a mentor profile to create an exercise"
        }), 403

    if not request.is_json:
        return jsonify({
            "message": "Request must contain JSON data"
        }), 400

    data = request.get_json()

    title = data.get("title", "").strip()
    description = data.get("description", "").strip()
    level = data.get("level", "").strip()

    if not title or not description or not level:
        return jsonify({
            "message": "title, description and  level are required"
        }), 400

    if level not in levels:
        return jsonify({
            "message": "level not  found"
        }), 400

    # --- optional fields, so older clients keep working ---
    category = data.get("category", "other")
    if category not in CATEGORIES:
        return jsonify({"message": f"category must be one of: {', '.join(sorted(CATEGORIES))}"}), 400

    instructions = data.get("instructions", "")
    evaluation_criteria = data.get("evaluation_criteria", "")
    if not valid_text(instructions) or not valid_text(evaluation_criteria):
        return jsonify({"message": "instructions and evaluation_criteria must be text under 20,000 characters"}), 400

    language = data.get("language", "go")
    if language not in LANGUAGES:
        return jsonify({"message": f"language must be one of: {', '.join(sorted(LANGUAGES))}"}), 400

    starter_code = data.get("starter_code", "")
    if not isinstance(starter_code, str) or len(starter_code) > MAX_STARTER_CHARS:
        return jsonify({"message": "starter_code must be text under 20,000 characters"}), 400

    test_mode = data.get("test_mode", "program")
    if test_mode not in TEST_MODES:
        return jsonify({"message": f"test_mode must be one of: {', '.join(TEST_MODES)}"}), 400

    test_cases = []
    if test_mode == "sql":
        try:
            test_cases, error = sql_test_cases(data)
        except SqlUnavailableError as err:
            return jsonify({"message": str(err)}), 503
        if error:
            return jsonify({"message": error}), 400
        evaluation_criteria = with_solution(evaluation_criteria, data["solution"])
    elif "test_cases" in data:
        test_cases, error = parse_test_cases(data["test_cases"], test_mode)
        if error:
            return jsonify({"message": error}), 400
    problem = web_problem(test_mode, starter_code, test_cases)
    if problem:
        return jsonify({"message": problem}), 400

    xp_points = xp_map[level]

    exe_card = Exercise(
        title=title,
        description=description,
        level=LevelEnum(level),
        xp_points=xp_points,
        category=category,
        instructions=instructions,
        evaluation_criteria=evaluation_criteria,
        language=LanguageEnum(language),
        starter_code=starter_code,
        test_mode=test_mode,
        test_cases=test_cases,
        created_by=user_id
    )
    db.session.add(exe_card)
    db.session.commit()

    return jsonify({
        "message": "Exercise created successfully",
        "exercise": exe_card.to_mentor_dict()
    }), 201


@exercise.route('/try_tests', methods=['POST'])
@jwt_required()
def try_tests():
    """Runs a mentor's tests on their own solution before anything is saved."""
    user_id = get_jwt_identity()
    user = User.query.get(user_id)
    if not user or user.role != RoleEnum.mentor:
        return jsonify({"message": "Only mentors can try tests"}), 403

    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    if data.get("test_mode") == "sql":
        try:
            checks, answers, problem = make_checks(
                data.get("tables"), data.get("hidden_tables") or "", data.get("solution"))
        except SqlUnavailableError as err:
            return jsonify({"message": str(err)}), 503
        if problem:
            return jsonify({"message": problem}), 400
        return jsonify({"data": [{"is_hidden": c["is_hidden"], "result": a["result"], "tables": a["tables"]}
                                 for c, a in zip(checks, answers)]}), 200

    code, language, mode = data.get("code"), data.get("language"), data.get("test_mode")
    if not valid_text(code) or not code.strip():
        return jsonify({"message": "Write a solution to try the tests on"}), 400
    if language not in LANGUAGES or mode not in CODE_MODES:
        return jsonify({"message": "Choose a language and a kind of test"}), 400
    cases, error = parse_test_cases(data.get("test_cases"), mode)
    if error or not cases:
        return jsonify({"message": error or "Add a test first"}), 400

    try:
        return jsonify({"data": CodeGrader().run_tests(language, mode, cases, code, user_id)}), 200
    except GraderUnavailableError as err:
        return jsonify({"message": str(err)}), 503


@exercise.route('/all_exercise', methods=['GET'])
@jwt_required()
def get_all_exercises():

    user_id = get_jwt_identity()
    mentor_relationships = MentorLearner.query.filter_by(learner_id=user_id, status=MentorLearnerStatusEnum.active).all()

    mentor_ids = [rel.mentor_id for rel in mentor_relationships]

    if not mentor_ids:
        return jsonify({
            "data": [],
            "pagination": {
                "page": 1,
                "per_page": 10,
                "total": 0,
                "pages": 0,
                "has_next": False,
                "has_prev": False
            }
        }), 200

    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 10, type=int)
    per_page = min(per_page, 50)

    pagination = Exercise.query.filter(Exercise.created_by.in_(mentor_ids)).order_by(Exercise.created_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False)

    return jsonify({
        "data": [exercise.to_dict() for exercise in pagination.items],   # learner-safe: no hidden tests
        "pagination": {
            "page": pagination.page,
            "per_page": pagination.per_page,
            "total": pagination.total,
            "pages": pagination.pages,
            "has_next": pagination.has_next,
            "has_prev": pagination.has_prev
        }
    }), 200


@exercise.route('/all_exercise/<string:id>')
@jwt_required()
def get_one_exercise(id):

    user_id = get_jwt_identity()
    current_exe = Exercise.query.get_or_404(id)

    # The author sees every test; everyone else gets the learner-safe version.
    data = current_exe.to_mentor_dict() if current_exe.created_by == user_id else current_exe.to_dict()
    return jsonify({
        "data": data
    }), 200


@exercise.route('/all_exercise/<string:exercise_id>/update', methods=['PUT', 'PATCH'])
@jwt_required()
def update_exercise(exercise_id):

    user_id = get_jwt_identity()

    current_exe = Exercise.query.get_or_404(exercise_id)

    if current_exe.created_by != user_id:
        return jsonify({
            "message": "invalid action"
        }), 403

    if not request.is_json:
        return jsonify({'message': 'update must be of json type'}), 400

    xp_map = {
        "easy": 2,
        "medium": 3,
        "hard": 5,
        "expert": 7,
        "possible": 9
    }

    body = request.get_json()

    updated = False

    title = body.get('title', '').strip()
    description = body.get('description', '').strip()
    level = body.get('level', '').strip()

    if "title" in body and title:
        current_exe.title = title
        updated = True

    if "description" in body and description:
        current_exe.description = description
        updated = True

    if "level" in body:
        if level not in xp_map:
            return jsonify({
                "message": "Invalid level"
            }), 400
        current_exe.level = LevelEnum(level)
        current_exe.xp_points = xp_map[level]
        updated = True

    if "category" in body:
        if body["category"] not in CATEGORIES:
            return jsonify({"message": f"category must be one of: {', '.join(sorted(CATEGORIES))}"}), 400
        current_exe.category = body["category"]
        updated = True

    for field in ("instructions", "evaluation_criteria"):   # empty text is allowed: it clears the field
        if field in body:
            if not valid_text(body[field]):
                return jsonify({"message": f"{field} must be text under 20,000 characters"}), 400
            setattr(current_exe, field, body[field])
            updated = True

    # --- playground fields ---
    if "language" in body:
        if body["language"] not in LANGUAGES:
            return jsonify({"message": f"language must be one of: {', '.join(sorted(LANGUAGES))}"}), 400
        current_exe.language = LanguageEnum(body["language"])
        updated = True

    if "starter_code" in body:   # an empty string is allowed: it clears the starter code
        starter_code = body["starter_code"]
        if not isinstance(starter_code, str) or len(starter_code) > MAX_STARTER_CHARS:
            return jsonify({"message": "starter_code must be text under 20,000 characters"}), 400
        current_exe.starter_code = starter_code
        updated = True

    test_mode = body.get("test_mode", current_exe.test_mode)
    if test_mode not in TEST_MODES:
        return jsonify({"message": f"test_mode must be one of: {', '.join(TEST_MODES)}"}), 400
    if test_mode != current_exe.test_mode and test_mode != "sql":
        if "test_cases" not in body:   # the old tests mean something else in the new mode
            return jsonify({"message": "send test_cases together with a new test_mode"}), 400
        current_exe.test_mode = test_mode

    if test_mode == "sql":
        if "solution" in body:   # the tables and the answer are always replaced together
            try:
                cases, error = sql_test_cases(body)
            except SqlUnavailableError as err:
                db.session.rollback()
                return jsonify({"message": str(err)}), 503
            if error:
                db.session.rollback()
                return jsonify({"message": error}), 400
            current_exe.test_mode, current_exe.test_cases = "sql", cases
            if "evaluation_criteria" in body:
                current_exe.evaluation_criteria = with_solution(body["evaluation_criteria"], body["solution"])
            updated = True
        elif "test_cases" in body or current_exe.test_mode != "sql":
            db.session.rollback()
            return jsonify({"message": "send tables and solution for an SQL exercise"}), 400
    elif "test_cases" in body:     # replaces the whole list of tests
        cases, error = parse_test_cases(body["test_cases"], test_mode)
        if error:
            return jsonify({"message": error}), 400
        current_exe.test_cases = cases
        updated = True

    problem = web_problem(test_mode, current_exe.starter_code, current_exe.test_cases)
    if problem:
        db.session.rollback()
        return jsonify({"message": problem}), 400

    if updated:
        db.session.commit()

    return jsonify({
        "message": "exercise updated" if updated else "no changes made",
        "data": current_exe.to_mentor_dict()
    }), 200


@exercise.route('/all_exercise/<string:exercise_id>/delete', methods=['DELETE'])
@jwt_required()
def delete_exercise(exercise_id):
    user_id = get_jwt_identity()
    exercise = Exercise.query.get_or_404(exercise_id)

    if exercise.created_by != user_id:
        return jsonify({
            "message": "invalid action,you are not the author of this exercise "
        }), 403

    exercise_title = exercise.title
    db.session.delete(exercise)   # its test cases are deleted with it
    db.session.commit()
    return jsonify({
        "message": f"succsefully deleted {exercise_title}"
    }), 204


@exercise.route('/all_exercise/mentor', methods=['GET'])
@jwt_required()
def get_exercises_by_mentor():
    user_id = get_jwt_identity()
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 10, type=int)
    per_page = min(per_page, 50)

    pagination = Exercise.query.filter_by(created_by=user_id).order_by(Exercise.created_at.desc()).paginate(page=page, per_page=per_page, error_out=False)

    return {
        "data": [exercise.to_dict() for exercise in pagination.items],
        "pagination": {
            "page": pagination.page,
            "per_page": pagination.per_page,
            "total": pagination.total,
            "pages": pagination.pages,
            "has_next": pagination.has_next,
            "has_prev": pagination.has_prev
        }
    }