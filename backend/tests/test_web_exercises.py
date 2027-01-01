import json

import pytest

from app.evaluator import ai_evaluator
from app.services import submit_exercise_service as service
from app.services.web_files import read_files
from test_function_tests import account
from test_password_reset import app   # noqa: F401 (a fixture)

PAGE = {"index.html": "<h1>Hi</h1>", "style.css": "h1 { color: red }"}


def test_reading_files():
    assert read_files("page", json.dumps(PAGE)) == (PAGE, None)
    for mode, text in (("page", "hello"), ("page", "[]"), ("page", '{"index.html": 1}'), ("react", json.dumps(PAGE)),
                       ("page", json.dumps({**PAGE, "../x.js": ""})), ("page", json.dumps({**PAGE, "a.js": "x" * 16_000})),
                       ("page", json.dumps({**PAGE, **{f"f{i}.js": "" for i in range(9)}}))):
        files, problem = read_files(mode, text)
        assert files is None and problem, text[:40]


def test_the_whole_way(app, monkeypatch):   # noqa: F811
    seen = []
    verdict = {"passed": False, "feedback": "The button is missing."}
    monkeypatch.setattr(service, "web_review_ai", lambda param: seen.append(param) or verdict)
    mentor, learner = account(app, "mentor"), account(app, "learner")
    learner("post", "/api/create_profile", name="Ada")
    exercise = {"title": "A page", "description": "Make it", "instructions": "Add a button", "level": "easy",
                "category": "frontend", "evaluation_criteria": "Uses a button element", "test_mode": "page"}
    create = lambda **more: mentor("post", "/api/exercises/create_exercise", **{**exercise, **more})
    assert create(starter_code="not files").status_code == 400
    assert create(test_cases=[{"stdin": "", "expected_output": "x"}]).status_code == 400
    made = create(starter_code=json.dumps(PAGE))
    assert made.status_code == 201
    path = made.get_json()["exercise"]["id"]

    submit = lambda answer: learner("post", f"/api/submit/post_exercise/{path}", answer=answer)
    assert submit("just text").status_code == 400 and not seen
    failed = submit(json.dumps(PAGE)).get_json()["submission"]
    assert not failed["is_completed"] and failed["score"] == 0 and failed["feedback"] == "The button is missing."
    assert seen[0]["files"] == PAGE and "Add a button" in seen[0]["task"] and seen[0]["criteria"] == "Uses a button element"
    verdict["passed"] = True
    passed = submit(json.dumps(PAGE)).get_json()["submission"]
    assert passed["is_completed"] and passed["score"] == 2 and passed["test_mode"] == "page"
    review = mentor("get", f"/api/submit/mentor/submission/{passed['id']}").get_json()["data"]
    assert json.loads(review["answer"]) == PAGE

    change = lambda **body: mentor("patch", f"/api/exercises/all_exercise/{path}/update", **body).status_code
    assert change(starter_code="oops") == 400
    assert change(title="Better") == 200
    assert change(test_mode="react", test_cases=[]) == 400   # the starter files are for a page
    assert change(test_mode="react", test_cases=[], starter_code=json.dumps({"App.jsx": ""})) == 200
    assert change(test_mode="react", test_cases=[], starter_code=json.dumps({"App.tsx": ""})) == 200
    assert change(test_mode="react", test_cases=[], starter_code=json.dumps({"Card.tsx": ""})) == 400


def test_ai_trouble_is_not_the_learners_fault(app, monkeypatch):   # noqa: F811
    monkeypatch.setattr(service, "web_review_ai", lambda _: 1 / 0)
    mentor, learner = account(app, "mentor"), account(app, "learner")
    learner("post", "/api/create_profile", name="Ada")
    path = mentor("post", "/api/exercises/create_exercise", title="t", description="d", level="easy",
                  test_mode="page").get_json()["exercise"]["id"]
    answer = learner("post", f"/api/submit/post_exercise/{path}", answer=json.dumps(PAGE))
    assert answer.status_code == 502 and answer.get_json()["submission"]["status"] == "failed"


@pytest.mark.parametrize("reply, ok", [
    ({"passed": True, "feedback": " Good. "}, True), ({"passed": "true", "feedback": "x"}, False),
    ({"passed": True, "feedback": ""}, False), ({"feedback": "x"}, False)])
def test_the_ai_reply_is_checked(monkeypatch, reply, ok):
    asked = {}

    class Fake:
        def __getattr__(self, _):
            return self

        def with_options(self, **_):
            return self

        def create(self, **options):
            asked.update(options)
            self.content = json.dumps(reply)
            return self

        def __getitem__(self, _):
            return self

    monkeypatch.setattr(ai_evaluator, "client", Fake())
    param = {"title": "t", "task": "Add a button", "criteria": "", "kind": "page", "files": PAGE}
    if ok:
        assert ai_evaluator.web_review_ai(param) == {"passed": True, "feedback": "Good."}
        assert "--- style.css ---" in asked["messages"][1]["content"]
    else:
        with pytest.raises((ValueError, KeyError)):
            ai_evaluator.web_review_ai(param)
