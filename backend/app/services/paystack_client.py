"""Talks to Paystack, which takes the payments. Folio never sees a card number.

Needs one setting: PAYSTACK_SECRET_KEY, which starts with sk_test_ or sk_live_.
"""
import json
import logging
import os
import urllib.error
import urllib.request
from urllib.parse import quote, urlencode

PAYSTACK_URL = "https://api.paystack.co"


class PaystackError(Exception):
    """`status` is what Paystack answered, or None if it could not be reached."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def is_configured():
    return bool(os.getenv("PAYSTACK_SECRET_KEY", "").strip())


def _call(method, path, body=None):
    request = urllib.request.Request(
        os.getenv("PAYSTACK_URL", PAYSTACK_URL).rstrip("/") + path,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        headers={
            "Authorization": "Bearer " + os.getenv("PAYSTACK_SECRET_KEY", "").strip(),
            "Content-Type": "application/json",
            "User-Agent": "Folio/1.0",   # Python's default name is often refused
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)["data"]
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", "replace")[:300]
        logging.error("paystack: %s %s answered %s: %s", method, path.split("?")[0], err.code, detail)
        raise PaystackError("Paystack did not accept this. Try again later.", err.code)
    except (OSError, ValueError, KeyError, TypeError) as err:
        logging.error("paystack: %s %s failed: %s", method, path.split("?")[0], err)
        raise PaystackError("Could not reach Paystack. Try again in a minute.")


def start(email, naira, reference, return_to, subaccount=None, folio_kobo=None):
    """Returns the address of Paystack's payment page."""
    body = {"email": email, "amount": naira * 100, "currency": "NGN", "reference": reference, "callback_url": return_to}
    if subaccount:
        # Folio keeps this many kobo and the mentor gets the rest. Paystack's own fee comes out of Folio's part.
        body.update(subaccount=subaccount, transaction_charge=folio_kobo, bearer="account")
    return _call("POST", "/transaction/initialize", body)["authorization_url"]


def look_up(reference):
    """What happened to a payment: {status, amount (in kobo), currency, ...}"""
    return _call("GET", f"/transaction/verify/{quote(reference, safe='')}")


def banks():
    found = _call("GET", "/bank?" + urlencode({"country": "nigeria", "currency": "NGN", "perPage": 100}))
    names = {b["code"]: b["name"] for b in found if b.get("active", True)}
    return [{"code": code, "name": name} for code, name in sorted(names.items(), key=lambda b: b[1].lower())]


def account_name(bank_code, number):
    return _call("GET", "/bank/resolve?" + urlencode({"account_number": number, "bank_code": bank_code}))["account_name"]


def save_subaccount(code, name, bank_code, number, folio_percent):
    """Makes the account that a mentor's share goes to, or changes it. Returns its code."""
    body = {"business_name": name, "settlement_bank": bank_code, "account_number": number,
            "percentage_charge": folio_percent}
    if code:
        try:
            return _call("PUT", f"/subaccount/{quote(code, safe='')}", body)["subaccount_code"]
        except PaystackError as err:
            if err.status != 404:   # unknown after moving from test keys to live ones: make it again
                raise
    return _call("POST", "/subaccount", body)["subaccount_code"]
