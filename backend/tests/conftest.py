"""Every test starts with fresh limits, so that one test's sign-ups never block another's."""
from importlib import import_module

import pytest

from app.services.limits import GuessLimit


@pytest.fixture(autouse=True)
def fresh_limits(monkeypatch):
    for name, limit in (("guesses", 10), ("account_guesses", 50), ("sign_ups", 30), ("reset_requests", 30)):
        monkeypatch.setattr(import_module("app.auth.routes"), name, GuessLimit(limit, 900))
    monkeypatch.setattr(import_module("app.routes.submit_route"), "submissions", GuessLimit(40, 3600))
