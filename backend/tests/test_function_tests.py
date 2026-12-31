"""Runs real programs with the languages on this computer, in place of the Docker runner."""
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import inspect, text

from app.database import add_new_columns, db
from app.services import code_grader
from app.services.function_tests import read_expected, same
from test_password_reset import app   # noqa: F401 (a fixture)

COMMANDS = {
    "python": ("main.py", ["python3"]),
    "javascript": ("main.js", ["node"]),
    "typescript": ("main.ts", ["node", "--experimental-strip-types", "--no-warnings"]),
    "go": ("main.go", ["go", "run"]),
}


def run_here(_user, lang, code, stdin=""):
    name, command = COMMANDS[lang]
    if not shutil.which(command[0]):
        pytest.skip(f"{command[0]} is not installed")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, name)
        path.write_text(code, encoding="utf-8")
        done = subprocess.run([*command, str(path)], input=stdin, capture_output=True, text=True, timeout=60)
    return {"stdout": done.stdout, "stderr": done.stderr, "exitCode": done.returncode}


class Case:
    def __init__(self, stdin, expected_output, is_hidden=False):
        self.id, self.stdin, self.expected_output, self.is_hidden = "t", stdin, expected_output, is_hidden


def grade(monkeypatch, lang, code, *cases):
    monkeypatch.setattr(code_grader, "run_code", run_here)
    outcome = code_grader.CodeGrader().run_tests(lang, "function", [Case(*c) for c in cases], code, "u")
    return outcome["results"]


PY = '''
def add_all(numbers):
    print("checking", numbers)
    return sum(numbers)

def flip(word): return word[::-1]
def pair(a): return a, str(a)
def nothing(n): print(n * 2)
async def later(): return {1: "a"}
def seen(x): return set(x)
def third(): return 0.1 + 0.2
def crash(): return 1 / 0

if __name__ == "__main__":
    print(add_all(list(map(int, input().split()))))
'''


def test_python(monkeypatch):
    results = grade(monkeypatch, "python", PY, ("add_all([1, 2, 3])", "6"), ("flip('héllo')", "olléh"),
                    ("flip('ab')", '"ba"'), ("pair(1)", "(1, '1')"), ("later()", "{1: 'a'}"), ("seen([2, 1, 1])", "[1, 2]"),
                    ("third()", "0.3"), ("add_all([])", "0"))
    assert [r["passed"] for r in results] == [True] * 8, results
    assert results[0]["printed"].startswith("checking [1, 2, 3]")


def test_wrong_answers_say_what_came_back(monkeypatch):
    wrong, printed, crash, missing = grade(
        monkeypatch, "python", PY, ("add_all([1])", "2"), ("nothing(2)", "4"), ("crash()", "1"), ("nope()", "1"))
    assert not any(r["passed"] for r in (wrong, printed, crash, missing))
    assert wrong["actual_output"] == "1"
    assert "printed the answer instead of returning it" in printed["actual_output"]
    assert "ZeroDivisionError" in crash["stderr"] and "nope" in missing["stderr"]


@pytest.mark.parametrize("lang, code", [
    ("javascript", "const addAll = (n) => n.reduce((a, b) => a + b, 0);\nasync function user() { return { name: 'Ada', tags: new Set(['a']) }; } // end"),
    ("typescript", "const addAll = (n: number[]): number => n.reduce((a, b) => a + b, 0);\nexport async function user(): Promise<object> { return { name: 'Ada', tags: ['a'] }; }"),
])
def test_javascript_and_typescript(monkeypatch, lang, code):
    results = grade(monkeypatch, lang, code, ("addAll([1, 2, 3]);", "6"), ("user()", '{"name": "Ada", "tags": ["a"]}'),
                    ("addAll([1])", '"1"'), ("missing()", "1"))
    assert [r["passed"] for r in results] == [True, True, False, False], results
    assert "missing is not defined" in results[3]["stderr"]


GO = '''package main // my answer

import (
	"errors"
	"fmt"
	"encoding/json"
)

func AddAll(numbers []int) int {
	total := 0
	for _, n := range numbers {
		total += n
	}
	fmt.Println("total", total)
	return total
}

func Divide(a, b int) (int, error) {
	if b == 0 {
		return 0, errors.New("cannot divide by zero")
	}
	return a / b, nil
}

func None() []string { return nil }
func Text() string { b, _ := json.Marshal("<é>"); return string(b) }

func main() {
	fmt.Println(AddAll([]int{1}))
}
'''


def test_go(monkeypatch):
    results = grade(monkeypatch, "go", GO, ("AddAll([]int{1, 2, 3})", "6"), ("Divide(6, 2)", "[3, null]"),
                    ("Divide(1, 0)", "[0, 'cannot divide by zero']"), ("None()", "[]"), ("AddAll([]int{1})", "5"))
    assert [r["passed"] for r in results] == [True, True, True, True, False], results
    only = grade(monkeypatch, "go", "package main\n\nfunc Twice(n int) int {\n\treturn m * 2\n}\n", ("Twice(2)", "4"))
    assert not only[0]["passed"] and "main.go:4:" in only[0]["stderr"]   # the learner's own line number


def test_reading_and_comparing_values():
    for typed, value in (("6", 6), ("true", True), ("True", True), ("null", None), ("None", None), ("olleh", "olleh"),
                         ("'a b'", "a b"), ("[1, 'x']", [1, "x"]), ("{1, 2}", [1, 2]), ("2 apples", "2 apples")):
        assert read_expected(typed) == (value, None), typed
    assert read_expected("[1, 2")[1] and read_expected('"open')[1]
    assert same(5, 5.0) and same([0.1 + 0.2], [0.3]) and same({"a": [1]}, {"a": [1]})
    assert not same(True, 1) and not same("1", 1) and not same([1], [1, 2]) and not same(None, 0)


def account(app, role):   # noqa: F811
    client = app.test_client()
    body = {"email": f"{role}@example.com", "password": "some-password", "role": role}
    assert client.post("/auth/register", json=body).status_code == 201
    token = client.post("/auth/login", json=body).get_json()["access_token"]
    return lambda method, path, **data: getattr(client, method)(
        path, headers={"Authorization": f"Bearer {token}"}, **({"json": data} if data else {}))


def test_the_whole_way(app, monkeypatch):   # noqa: F811
    monkeypatch.setattr(code_grader, "run_code", run_here)
    monkeypatch.setattr("app.services.submit_exercise_service.code_feedback_ai", lambda _: "Nice.")
    mentor, learner = account(app, "mentor"), account(app, "learner")
    tests = [{"stdin": "add(2, 3)", "expected_output": "5", "is_hidden": False},
             {"stdin": "add(0, 90817263)", "expected_output": "90817263", "is_hidden": True}]
    good, bad = "def add(a, b):\n    return a + b", "def add(a, b):\n    return 5"
    kind = {"language": "python", "test_mode": "function"}

    tried = mentor("post", "/api/exercises/try_tests", code=good, test_cases=tests, **kind)
    assert tried.status_code == 200 and tried.get_json()["data"]["passed"]
    assert learner("post", "/api/exercises/try_tests", code=good, test_cases=tests, **kind).status_code == 403
    exercise = {"title": "Add", "description": "d", "level": "easy", "category": "programming", **kind}
    for broken in ([{"stdin": "", "expected_output": "5"}], [{"stdin": "add(1)", "expected_output": "[1"}]):
        assert mentor("post", "/api/exercises/create_exercise", test_cases=broken, **exercise).status_code == 400
    made = mentor("post", "/api/exercises/create_exercise", test_cases=tests, **exercise)
    assert made.status_code == 201
    path = made.get_json()["exercise"]["id"]

    seen = learner("get", f"/api/exercises/all_exercise/{path}")
    assert seen.get_json()["data"]["test_mode"] == "function" and "90817263" not in seen.get_data(as_text=True)
    ran = learner("post", f"/api/submit/run_examples/{path}", code=bad)
    assert [r["passed"] for r in ran.get_json()["data"]] == [True] and "90817263" not in ran.get_data(as_text=True)

    learner("post", "/api/create_profile", name="Ada")
    failed = learner("post", f"/api/submit/post_exercise/{path}", answer=bad).get_json()["submission"]
    assert not failed["is_completed"] and failed["test_mode"] == "function"
    assert [r["passed"] for r in failed["test_results"]] == [True, False] and "90817263" not in str(failed)
    assert learner("post", f"/api/submit/post_exercise/{path}", answer=good).get_json()["submission"]["is_completed"]

    change = lambda **body: mentor("patch", f"/api/exercises/all_exercise/{path}/update", **body).status_code
    assert change(test_mode="program") == 400
    assert change(test_mode="program", test_cases=[{"stdin": "", "expected_output": "hi"}]) == 200


def test_old_databases_get_the_new_column(app):   # noqa: F811
    with db.engine.begin() as connection:
        connection.execute(text("ALTER TABLE exercises DROP COLUMN test_mode"))
        connection.execute(text(
            "INSERT INTO exercises (id, title, description, level, xp_points, category, instructions, "
            "evaluation_criteria, language, starter_code) VALUES ('old', 't', 'd', 'easy', 2, 'other', '', '', 'GO', '')"))
    add_new_columns()
    add_new_columns()
    assert "test_mode" in {c["name"] for c in inspect(db.engine).get_columns("exercises")}
    with db.engine.connect() as connection:
        assert connection.execute(text("SELECT test_mode FROM exercises")).scalar() == "program"
