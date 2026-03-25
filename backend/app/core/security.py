from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time


class TokenError(Exception):
    pass


def hash_password(password: str, *, iterations: int = 200_000) -> str:
    """
    PBKDF2 password hashing (no external deps).
    Stored format: pbkdf2_sha256$iterations$salt_b64$hash_b64
    """
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return "pbkdf2_sha256$" + "$".join(
        [
            str(iterations),
            base64.b64encode(salt).decode("ascii"),
            base64.b64encode(dk).decode("ascii"),
        ]
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations_s, salt_b64, hash_b64 = stored.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iterations_s)
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def create_access_token(subject: str, *, secret: str, expire_minutes: int) -> str:
    """
    Dependency-free signed token for local MVP.
    Format: base64url(payload_json).hex_hmac_sha256(secret, payload_json)
    """
    now = int(time.time())
    exp = now + int(expire_minutes) * 60
    payload = {"sub": subject, "iat": now, "exp": exp}
    data = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")

    b64 = base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")
    sig = hmac.new(secret.encode("utf-8"), data, hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_access_token(token: str, *, secret: str) -> dict:
    try:
        b64, sig = token.split(".", 1)
    except ValueError as e:
        raise TokenError("Invalid token format") from e

    # Restore padding for base64url decode.
    padding = "=" * (-len(b64) % 4)
    data = base64.urlsafe_b64decode(b64 + padding)

    expected_sig = hmac.new(secret.encode("utf-8"), data, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_sig, sig):
        raise TokenError("Invalid token signature")

    payload = json.loads(data.decode("utf-8"))
    exp = int(payload.get("exp", 0))
    now = int(time.time())
    if now >= exp:
        raise TokenError("Token expired")

    return payload

