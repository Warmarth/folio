"""Sends emails through Brevo's HTTPS API, because Render's free plan blocks normal email (SMTP).

Needs two settings: BREVO_API_KEY, and EMAIL_FROM, a sender verified in Brevo, such as
    Folio <hello@example.com>
"""
import json
import os
import urllib.request
from email.utils import parseaddr

BREVO_URL = "https://api.brevo.com"


def _settings():
    name, address = parseaddr(os.getenv("EMAIL_FROM", "").strip().strip("'\""))
    return os.getenv("BREVO_API_KEY", "").strip(), name or "Folio", address


def is_configured():
    key, _, address = _settings()
    return bool(key and "@" in address and " " not in address)


def send_email(to, subject, text):
    """Raises an exception if Brevo does not accept the email."""
    key, name, address = _settings()
    request = urllib.request.Request(
        os.getenv("BREVO_URL", BREVO_URL).rstrip("/") + "/v3/smtp/email",
        data=json.dumps({
            "sender": {"name": name, "email": address},
            "to": [{"email": to}],
            "subject": subject,
            "textContent": text,
        }).encode("utf-8"),
        headers={
            "api-key": key,
            "Content-Type": "application/json",
            "Accept": "application/json",
            # Cloudflare, which Brevo uses, often refuses Python's default name with error 1010.
            "User-Agent": "Folio/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=15):
        pass
