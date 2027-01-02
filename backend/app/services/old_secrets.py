"""Warns when a secret is still in use although it was once saved in this public repository.

Only fingerprints are kept here. Deleting a file does not remove it from the code's history, so the
only cure for such a secret is a new one.
"""
import hashlib
import logging
import os

OLD = {
    "GROQ_API_KEY": {
        "32336c6e95fc56e171f5f6cff4840e6f4741539828ea1a395d61d556de3e135c",
    },
    "JWT_SECRET_KEY": {
        "9016ad77c288a38b96acf98c7adb604e825ce44dcc7e06c5039ae9f00c56420b",
        "f44ef9e360834c4e49dc3cc321d8fa6f9750212362e90166e0c4bcd99d87e81a",
    },
    "R2_SECRET_ACCESS_KEY": {
        "2d58848b1ac5f768737f00e4a23573059ed037738fbbe589ba4cb320b54c078f",
    },
    "SECRET_KEY": {
        "2bb80d537b1da3e38bd30361aa855686bde0eacd7162fef6a25fe97bf527a25b",
    },
}


def warn():
    for name, fingerprints in OLD.items():
        value = os.getenv(name, "").strip()
        if value and hashlib.sha256(value.encode("utf-8")).hexdigest() in fingerprints:
            logging.error("SECURITY: %s can be read in the history of the public code. Replace it now.", name)
    if len(os.getenv("JWT_SECRET_KEY", "")) < 32:
        logging.error("SECURITY: JWT_SECRET_KEY is too short, so sign-ins could be forged. Use 32 characters or more.")
