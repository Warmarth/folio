import json

import pytest

from app.services import email_client


@pytest.fixture
def requests(monkeypatch):
    sent = []

    class Answer:
        __enter__ = lambda self: self
        __exit__ = lambda self, *_: None

    monkeypatch.setattr(email_client.urllib.request, "urlopen", lambda request, timeout: sent.append(request) or Answer())
    monkeypatch.setenv("BREVO_API_KEY", " key\n")
    monkeypatch.setenv("EMAIL_FROM", "Folio <hello@example.com>")
    return sent


def test_what_brevo_receives(requests):
    email_client.send_email("ada@example.com", "Subject", "Text")
    request = requests[0]
    assert request.full_url == "https://api.brevo.com/v3/smtp/email"
    assert request.get_header("Api-key") == "key"
    assert request.get_header("User-agent") == "Folio/1.0"
    assert json.loads(request.data) == {
        "sender": {"name": "Folio", "email": "hello@example.com"},
        "to": [{"email": "ada@example.com"}],
        "subject": "Subject",
        "textContent": "Text",
    }


@pytest.mark.parametrize("value, ready", [
    ("Folio <a@example.com>", True),
    ('"Folio <a@example.com>"', True),
    ("a@example.com", True),
    ("Folio", False),
    ("Folio a@example.com", False),
    ("", False),
])
def test_sender_setting(requests, monkeypatch, value, ready):
    monkeypatch.setenv("EMAIL_FROM", value)
    assert email_client.is_configured() is ready
