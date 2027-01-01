import json
import os
import time

import pytest

from app.models import Exercise, User
from app.services import sql_sandbox as sandbox
from test_function_tests import account
from test_password_reset import app   # noqa: F401 (a fixture)

TABLES = """CREATE TABLE staff (id INTEGER PRIMARY KEY, name TEXT, pay REAL);
INSERT INTO staff VALUES (1, 'Ada; the first', 300), (2, 'Ben', 100), (3, 'Chi', 200);"""
HIDDEN = """CREATE TABLE staff (id INTEGER PRIMARY KEY, name TEXT, pay REAL);
INSERT INTO staff VALUES (1, 'Dan', 50), (2, 'Eve', 900), (3, 'Fay', 151);"""


def one(code, setup=TABLES):
    return sandbox.run_sql([(setup, code)])[0]


def test_running():
    got = one("SELECT name, pay AS salary FROM staff WHERE pay > 150; -- done; really")
    assert got["error"] is None and got["result"] == {"columns": ["name", "salary"], "rows": [["Ada; the first", 300.0], ["Chi", 200.0]]}
    assert got["tables"][0]["name"] == "staff" and got["tables"][0]["types"] == ["INTEGER", "TEXT", "REAL"]
    changed = one("UPDATE staff SET pay = 1 WHERE id = 2; DELETE FROM staff WHERE id = 3")
    assert changed["result"] is None and [r[2] for r in changed["tables"][0]["rows"]] == [300.0, 1.0]
    assert one("")["tables"][0]["rows"][0][1] == "Ada; the first"
    assert "no such column: nam" in one("SELECT nam FROM staff")["error"]
    assert one("SELECT 1", "CREATE TABEL x")["in_setup"]
    assert one("SELECT x'00ff', 9e999, NULL")["result"]["rows"] == [["x'00ff'", "inf", None]]


@pytest.mark.parametrize("code", [
    "ATTACH '/tmp/folio-sql-escape.db' AS other; CREATE TABLE other.x (a)",
    "ATTACH 'instance/app.db' AS other; SELECT * FROM other.user",
    "VACUUM INTO '/tmp/folio-sql-escape.db'",
    "PRAGMA database_list",
    "SELECT load_extension('x')",
    "SELECT readfile('/etc/passwd')",
    "SELECT writefile('/tmp/folio-sql-escape.db', 'x')",
    "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT count(*) FROM n",
    "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n LIMIT 2000) SELECT i FROM n",
    "SELECT hex(zeroblob(90000000))",
    "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n LIMIT 900) SELECT hex(zeroblob(20000)) FROM n",
    "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT zeroblob(99999) || i AS b FROM n ORDER BY b",
])
def test_what_is_refused(code):
    got = one(code)
    assert got["error"], got
    assert not os.path.exists("/tmp/folio-sql-escape.db")


def test_the_worker_knows_nothing(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "do-not-leak")
    seen = {}
    real = sandbox.subprocess.run
    monkeypatch.setattr(sandbox.subprocess, "run", lambda *a, **k: seen.update(k) or real(*a, **k))
    one("SELECT 1")
    assert "do-not-leak" not in str(seen["env"])


def test_comparing():
    def right(solution, code):
        checks, _, problem = sandbox.make_checks(TABLES, "", solution)
        assert problem is None, problem
        return sandbox.is_right(json.loads(checks[0]["expected_output"]), one(code))

    assert right("SELECT name FROM staff", "SELECT name AS who FROM staff ORDER BY name DESC")
    assert not right("SELECT name FROM staff ORDER BY pay", "SELECT name FROM staff ORDER BY pay DESC")
    assert right("SELECT name FROM (SELECT * FROM staff ORDER BY pay)", "SELECT name FROM staff ORDER BY id DESC")
    assert right("SELECT 600", "SELECT SUM(pay) FROM staff") and right("SELECT 0.3", "SELECT 0.1 + 0.2")
    assert not right("SELECT '600'", "SELECT 600") and not right("SELECT NULL", "SELECT 0")
    assert not right("SELECT name FROM staff", "SELECT name, pay FROM staff")
    assert not right("SELECT name FROM staff", "SELECT DISTINCT 'Ben' FROM staff")
    # Changing the tables: how does not matter, only what is in them afterwards
    assert right("DELETE FROM staff WHERE pay < 150", "DELETE FROM staff WHERE name = 'Ben'; SELECT * FROM staff")
    assert not right("DELETE FROM staff WHERE pay < 150", "DELETE FROM staff")


def test_mentor_mistakes():
    problem = lambda *parts: sandbox.make_checks(*parts)[2]
    assert "makes the tables" in problem("", "", "SELECT 1") and "correct answer" in problem(TABLES, "", " ")
    assert "mistake in the tables" in problem("CREATE TABEL", "", "SELECT 1")
    assert "mistake in the hidden tables" in problem(TABLES, "nope", "SELECT 1")
    assert "does not work on the tables" in problem(TABLES, "", "SELECT x FROM staff")
    assert "no CREATE TABLE" in problem("SELECT 1", "", "SELECT 1")


def test_the_whole_way(app, monkeypatch):   # noqa: F811
    told = []
    monkeypatch.setattr("app.services.submit_exercise_service.code_feedback_ai", lambda p: told.append(p) or "Nice.")
    mentor, learner = account(app, "mentor"), account(app, "learner")
    learner("post", "/api/create_profile", name="Ada")
    solution = "SELECT name FROM staff WHERE pay > 150 ORDER BY pay DESC"
    parts = {"test_mode": "sql", "tables": TABLES, "hidden_tables": HIDDEN, "solution": solution}

    tried = mentor("post", "/api/exercises/try_tests", **parts).get_json()["data"]
    assert [t["result"]["rows"] for t in tried] == [[["Ada; the first"], ["Chi"]], [["Eve"], ["Fay"]]]
    assert learner("post", "/api/exercises/try_tests", **parts).status_code == 403
    exercise = {"title": "Well paid", "description": "d", "level": "easy", "category": "database", **parts}
    assert mentor("post", "/api/exercises/create_exercise", **{**exercise, "solution": "SELECT x"}).status_code == 400
    made = mentor("post", "/api/exercises/create_exercise", **exercise)
    assert made.status_code == 201, made.get_json()
    id = made.get_json()["exercise"]["id"]

    # The learner sees the tables and the goal, and nothing of the answer or the hidden rows
    seen = learner("get", f"/api/exercises/all_exercise/{id}").get_json()["data"]
    page = learner("get", f"/api/submit/sql/{id}").get_json()["data"]
    assert page["tables"][0]["rows"][1] == [2, "Ben", 100.0] and page["expected"]["result"]["rows"] == [["Ada; the first"], ["Chi"]]
    assert not any(secret in json.dumps([seen, page]) for secret in ("pay > 150", "Eve", "evaluation_criteria"))

    cheat = "SELECT name FROM staff WHERE name IN ('Ada; the first', 'Chi') ORDER BY pay DESC"
    run = lambda code: learner("post", f"/api/submit/sql/{id}", code=code).get_json()["data"]
    assert run(cheat)["passed"] and not run("SELECT name FROM staff")["passed"]
    assert "It should have 2" in run("SELECT name FROM staff")["note"] and run("SELECT")["error"]
    assert learner("post", f"/api/submit/sql/{id}", code=" ").status_code == 400

    submit = lambda answer: learner("post", f"/api/submit/post_exercise/{id}", answer=answer).get_json()["submission"]
    failed = submit(cheat)   # right on the rows they can see, wrong on the hidden ones
    assert not failed["is_completed"] and [r["passed"] for r in failed["test_results"]] == [True, False]
    assert "Eve" not in json.dumps(failed) and set(failed["test_results"][1]) == {"test_id", "is_hidden", "passed"}
    assert told[0]["language"] == "SQL (SQLite)" and "Eve" not in told[0]["tests"]
    passed = submit("SELECT s.name FROM staff s WHERE s.pay > 150 ORDER BY s.pay DESC;")
    assert passed["is_completed"] and User.query.filter_by(email="learner@example.com").one().total_xp == 2

    update = lambda **body: mentor("put", f"/api/exercises/all_exercise/{id}/update", **body)
    assert update(title="Best paid").status_code == 200
    assert update(test_cases=[]).status_code == 400 and update(tables="x", solution="y").status_code == 400
    assert update(tables=TABLES, solution="SELECT 1").status_code == 200
    assert len(Exercise.query.get(id).test_cases) == 1


def test_playground(app):   # noqa: F811
    learner = account(app, "learner")
    answer = learner("post", "/playground/sql", tables=TABLES, code="SELECT count(*) FROM staff").get_json()["data"]
    assert answer["result"]["rows"] == [[3]]
    assert app.test_client().post("/playground/sql", json={}).status_code == 401


def test_tables_as_big_as_a_csv_file(app):   # noqa: F811
    learner = account(app, "learner")
    rows = ",\n".join(f"({i}, 'Person number {i}; \u20a6{i}', 'person{i}@example.com', {i}.5)" for i in range(1000))
    tables = f"CREATE TABLE people (id INTEGER, name TEXT, email TEXT, pay REAL);\nINSERT INTO people VALUES\n{rows};"
    got = learner("post", "/playground/sql", tables=tables, code="SELECT count(*), max(pay) FROM people").get_json()["data"]
    assert got["error"] is None and got["result"]["rows"] == [[1000, 999.5]]
    only_tables = learner("post", "/playground/sql", tables=tables, code="").get_json()["data"]
    assert only_tables["result"] is None and len(only_tables["tables"][0]["rows"]) == 1000
    assert learner("post", "/playground/sql", tables="x" * 200_001, code="").status_code == 413
    assert learner("post", "/playground/sql", tables="", code="x" * 10_001).status_code == 413


def test_endless_semicolons_are_stopped():
    started = time.monotonic()
    got = one("SELECT 1", "SELECT '" + ";" * 199_000)
    assert got["error"] and time.monotonic() - started < 6
