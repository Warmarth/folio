"""Run from backend/ with: python -m pytest

Uses a temporary SQLite file. To run on Postgres, set TEST_DATABASE_URL to an empty database that
is used for nothing else, because every test clears it.
"""
import os
import re
import threading
from datetime import datetime, timedelta, timezone

import pytest

os.environ["KEEP_ALIVE"] = "off"
os.environ.setdefault("GROQ_API_KEY", "not-a-real-key")
os.environ["JWT_SECRET_KEY"] = os.environ["SECRET_KEY"] = "test-secret-that-is-at-least-32-characters"

from app import create_app
from app.database import db
from app.models import PasswordReset
from app.services import password_reset_service as service

EMAIL, OLD, NEW = "Ada@example.com", "old-password", "new-password"


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", os.getenv("TEST_DATABASE_URL") or f"sqlite:///{tmp_path}/test.db")
    monkeypatch.setenv("BREVO_API_KEY", "key")
    monkeypatch.setenv("EMAIL_FROM", "Folio <hello@example.com>")
    monkeypatch.setenv("FRONTEND_URL", "https://folio.example/")
    app = create_app()
    with app.app_context():
        db.drop_all()
        db.create_all()
        yield app
        db.session.remove()
        db.engine.dispose()


@pytest.fixture
def sent(monkeypatch):
    emails = []
    monkeypatch.setattr(service, "send_email", lambda to, subject, text: emails.append((to, text)))
    return emails


def post(app, path, body, want):
    response = app.test_client().post(path, json=body)
    assert response.status_code == want, response.get_json()
    return response.get_json()


def wait_for_background():
    for thread in threading.enumerate():
        if thread is not threading.current_thread() and thread.daemon:
            thread.join(5)


def ask(app, email, want=200):
    body = post(app, "/auth/forgot-password", {"email": email}, want)
    wait_for_background()
    return body


def token(sent):
    return re.search(r"https://folio\.example/reset-password#(\S+)", sent[-1][1]).group(1)


def register(app):
    post(app, "/auth/register", {"email": EMAIL, "password": OLD, "role": "learner"}, 201)


def login(app, password, want):
    return post(app, "/auth/login", {"email": EMAIL, "password": password}, want)


def test_reset(app, sent):
    register(app)
    # The answer does not reveal who has an account
    assert ask(app, "nobody@example.com") == ask(app, "ada@EXAMPLE.com")
    assert len(sent) == 1 and sent[0][0] == EMAIL.lower()
    first = token(sent)
    assert first not in {r.token_hash for r in PasswordReset.query.all()}
    ask(app, EMAIL)
    second = token(sent)

    reset = lambda t, p, want: post(app, "/auth/reset-password", {"token": t, "password": p}, want)
    reset("wrong", NEW, 400)
    reset(first, "short", 400)
    reset(first, "é" * 40, 400)   # over 72 bytes
    login(app, OLD, 200)
    reset(first, NEW, 200)
    login(app, OLD, 401)
    login(app, NEW, 200)
    reset(first, "another-password", 400)    # used
    reset(second, "another-password", 400)   # the other link stopped working too
    login(app, NEW, 200)


def test_link_expires(app, sent):
    register(app)
    ask(app, EMAIL)
    PasswordReset.query.update({"expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)})
    db.session.commit()
    post(app, "/auth/reset-password", {"token": token(sent), "password": NEW}, 400)
    login(app, OLD, 200)


def test_at_most_three_links_an_hour(app, sent):
    register(app)
    for _ in range(5):
        ask(app, EMAIL)
    assert len(sent) == 3
    PasswordReset.query.update({"created_at": datetime.now(timezone.utc) - timedelta(minutes=61)})
    db.session.commit()
    ask(app, EMAIL)
    assert len(sent) == 4


def test_needs_settings_and_input(app, sent, monkeypatch):
    for body in ({}, [], {"email": ""}, {"email": 5}):
        post(app, "/auth/forgot-password", body, 400)
    for body in ({}, [], {"token": "x"}, {"token": 1, "password": NEW}):
        post(app, "/auth/reset-password", body, 400)
    monkeypatch.delenv("BREVO_API_KEY")
    ask(app, EMAIL, 503)


def test_health_is_public(app):
    assert app.test_client().get("/health").status_code == 200


def test_too_long_text_is_not_a_crash(app):
    register(app)
    headers = {"Authorization": "Bearer " + login(app, OLD, 200)["access_token"]}
    client = app.test_client()
    long = client.post("/api/create_profile", json={"name": "Ada", "bio": "x" * 501}, headers=headers)
    assert long.status_code == (400 if db.engine.dialect.name == "postgresql" else 201)
    if long.status_code == 400:
        assert client.post("/api/create_profile", json={"name": "Ada"}, headers=headers).status_code == 201
