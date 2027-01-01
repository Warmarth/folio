import re
from datetime import timedelta

import pytest

from app.database import db
from app.models import Admin, Exercise, LanguageEnum, LevelEnum, Submit_Exercise, User
from app.services import admin_service as service
from test_function_tests import account
from test_password_reset import app   # noqa: F401 (a fixture)

BOSS, PASSWORD = "boss@example.com", "a long admin password"


@pytest.fixture
def emails(monkeypatch):
    sent = []

    class Now:   # sends at once instead of in the background
        def __init__(self, target, args, daemon):
            self.start = lambda: target(*args)

    monkeypatch.setattr(service.threading, "Thread", Now)
    monkeypatch.setattr(service, "send_email", lambda to, subject, text: sent.append((to, text)))
    monkeypatch.setattr(service, "guesses", service.GuessLimit(10, 900))
    monkeypatch.setenv("ADMIN_EMAILS", " Boss@Example.com , ")
    return sent


def call(app, method, path, want, token=None, **body):   # noqa: F811
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    response = getattr(app.test_client(), method)(f"/api/admin{path}", headers=headers, **({"json": body} if body else {}))
    assert response.status_code == want, response.get_json()
    return response.get_json()


def link(app, emails):   # noqa: F811
    call(app, "post", "/password-link", 200, email=" BOSS@example.com")
    to, text = emails.pop()
    assert to == BOSS
    return re.search(r"https://folio\.example/admin/set-password#(\S+)", text).group(1)


def sign_in(app, emails):   # noqa: F811
    set_password(app, link(app, emails), PASSWORD, 200)
    return call(app, "post", "/login", 200, email="Boss@example.com", password=PASSWORD)["access_token"]


def set_password(app, token, password, want):   # noqa: F811
    response = app.test_client().post("/api/admin/set-password", json={"token": token, "password": password})
    assert response.status_code == want, response.get_json()


def test_only_listed_people_get_in(app, emails, monkeypatch):   # noqa: F811
    call(app, "post", "/password-link", 200, email="eve@example.com")
    assert not emails and Admin.query.count() == 0
    call(app, "post", "/login", 401, email=BOSS, password="no such admin")   # no password yet

    token = link(app, emails)
    call(app, "post", "/password-link", 200, email=BOSS)   # again too soon
    assert not emails
    set_password(app, token, "short", 400)
    set_password(app, "wrong", PASSWORD, 400)
    set_password(app, token, PASSWORD, 200)
    set_password(app, token, "another long password", 400)   # works once
    first = call(app, "post", "/login", 200, email=BOSS, password=PASSWORD)["access_token"]
    assert call(app, "get", "/overview", 200, first)["email"] == BOSS

    # A new password ends the earlier sign-in, and an old link does not work
    Admin.query.update({"link_sent_at": None})
    db.session.commit()
    token = link(app, emails)
    Admin.query.update({"link_sent_at": service._utcnow() - timedelta(minutes=61)})
    db.session.commit()
    set_password(app, token, PASSWORD, 400)
    token = link(app, emails)
    set_password(app, token, "another long password", 200)
    call(app, "get", "/overview", 401, first)

    second = call(app, "post", "/login", 200, email=BOSS, password="another long password")["access_token"]
    monkeypatch.setenv("ADMIN_EMAILS", "new@example.com")
    call(app, "get", "/overview", 401, second)
    call(app, "post", "/login", 401, email=BOSS, password="another long password")


def test_guessing_is_stopped(app, emails):   # noqa: F811
    sign_in(app, emails)
    for _ in range(10):
        call(app, "post", "/login", 401, email=BOSS, password="wrong")
    call(app, "post", "/login", 429, email=BOSS, password=PASSWORD)
    Admin.query.update({"link_sent_at": None})
    db.session.commit()
    sign_in(app, emails)   # the owner gets back in with a new link


def test_the_two_sides_stay_apart(app, emails):   # noqa: F811
    learner = account(app, "learner")
    boss = sign_in(app, emails)
    client = app.test_client()
    for path in ("/overview", "/people", "/people/x"):
        assert client.get(f"/api/admin{path}").status_code == 401
        assert learner("get", f"/api/admin{path}").status_code == 401
    me = User.query.one().id
    assert learner("patch", f"/api/admin/people/{me}", suspended=False).status_code == 401
    # An admin is not a learner or a mentor, and cannot sign in or sign up as one
    assert client.post("/auth/login", json={"email": BOSS, "password": PASSWORD}).status_code == 401
    assert client.post("/auth/register", json={"email": "x@example.com", "password": "p", "role": "admin"}).status_code == 400
    headers = {"Authorization": f"Bearer {boss}"}
    assert client.post("/api/create_profile", json={"name": "B"}, headers=headers).status_code in (401, 403, 404)


def test_watching_and_suspending(app, emails):   # noqa: F811
    mentor, learner = account(app, "mentor"), account(app, "learner")
    mentor("post", "/api/create_profile", name="Mia 100%")
    learner("post", "/api/create_profile", name="Ada")
    mia, ada = (User.query.filter_by(email=f"{r}@example.com").one().id for r in ("mentor", "learner"))
    assert learner("post", f"/api/mentor/{mia}/request").status_code == 200
    exercise = Exercise(title="Sum", description="d", level=LevelEnum.easy, xp_points=5, created_by=mia, language=LanguageEnum.PYTHON)
    db.session.add(exercise)
    db.session.flush()
    now = service._utcnow()
    db.session.add_all([
        Submit_Exercise(user_id=ada, exercise_id=exercise.id, answer="secret code", submitted_at=now - timedelta(days=8)),
        Submit_Exercise(user_id=ada, exercise_id=exercise.id, answer="x", is_completed=True, submitted_at=now, reviewed_at=now)])
    db.session.commit()

    boss = sign_in(app, emails)
    seen = call(app, "get", "/overview", 200, boss)
    assert (seen["learners"], seen["mentors"], seen["exercises"]) == (1, 1, 1)
    assert seen["week"] == {"new_people": 2, "active_learners": 1, "submissions": 1, "passed": 1}
    assert seen["waiting"] == {"reviews": 1, "requests": 1}
    assert [s["is_completed"] for s in seen["latest"]] == [True, False] and seen["latest"][0]["learner_name"] == "Ada"
    assert "secret code" not in str(seen)

    names = lambda query: [p["name"] for p in call(app, "get", f"/people{query}", 200, boss)["people"]]
    assert sorted(names("")) == ["Ada", "Mia 100%"]
    assert names("?role=mentor") == ["Mia 100%"] and names("?search=LEARNER@") == ["Ada"]
    assert names("?search=%25") == ["Mia 100%"] and names("?page=2") == [] and names("?page=-5&role=learner") == ["Ada"]
    assert all(p["last_active_at"] for p in call(app, "get", "/people", 200, boss)["people"])

    one = call(app, "get", f"/people/{mia}", 200, boss)
    assert one["exercises"] == 1 and one["submissions"] == {"total": 2, "passed": 1, "reviewed": 1}
    assert one["partners"] == [{**one["partners"][0], "id": ada, "name": "Ada", "status": "pending"}]
    assert call(app, "get", f"/people/{ada}", 200, boss)["partners"][0]["name"] == "Mia 100%"
    assert "password" not in str(one)
    call(app, "get", "/people/nobody", 404, boss)

    # Suspended: out at once, and not back in until an admin says so. The work stays.
    call(app, "patch", f"/people/{ada}", 400, boss, suspended="yes")
    assert call(app, "patch", f"/people/{ada}", 200, boss, suspended=True)["suspended_at"]
    assert learner("get", "/api/submit/my_submissions").status_code == 401
    details = {"email": "learner@example.com", "password": "some-password"}
    assert app.test_client().post("/auth/login", json=details).status_code == 403
    assert app.test_client().post("/auth/login", json={**details, "password": "wrong"}).status_code == 401
    assert names("?role=suspended") == ["Ada"]
    call(app, "patch", f"/people/{ada}", 200, boss, suspended=False)
    assert app.test_client().post("/auth/login", json=details).status_code == 200
    assert Submit_Exercise.query.count() == 2
