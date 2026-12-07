"""Signature check of Resend webhooks (Svix scheme).

Resend signs every webhook with the endpoint's secret (``whsec_<base64>``):
``v1,<base64 HMAC-SHA256 of "{svix-id}.{svix-timestamp}.{raw body}">``. A
request is accepted only with a valid signature and a timestamp within five
minutes, so a captured request cannot be replayed later.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import time

#: How far the signed timestamp may be from now, in seconds.
TOLERANCE_SECONDS = 300
_SECRET_PREFIX = "whsec_"


class WebhookSignatureError(Exception):
    pass


def _secret_bytes(secret: str) -> bytes:
    value = secret.strip()
    if value.startswith(_SECRET_PREFIX):
        value = value[len(_SECRET_PREFIX) :]
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        raise WebhookSignatureError("The webhook secret is not valid base64.") from None


def sign(secret: str, message_id: str, timestamp: str, body: bytes) -> str:
    """The ``v1,<signature>`` value for a payload (also used by tests)."""
    signed = f"{message_id}.{timestamp}.".encode("utf-8") + body
    digest = hmac.new(_secret_bytes(secret), signed, hashlib.sha256).digest()
    return "v1," + base64.b64encode(digest).decode("ascii")


def verify(
    secret: str,
    *,
    message_id: str | None,
    timestamp: str | None,
    signature_header: str | None,
    body: bytes,
    now: float | None = None,
) -> None:
    """Raise ``WebhookSignatureError`` unless the request is authentic and fresh."""
    if not (message_id and timestamp and signature_header):
        raise WebhookSignatureError("Missing signature headers.")
    try:
        sent_at = int(timestamp)
    except ValueError:
        raise WebhookSignatureError("Bad timestamp.") from None
    if abs((now if now is not None else time.time()) - sent_at) > TOLERANCE_SECONDS:
        raise WebhookSignatureError("Timestamp outside the tolerance.")
    expected = sign(secret, message_id, timestamp, body).encode("ascii")
    for candidate in signature_header.split():
        if candidate.startswith("v1,") and hmac.compare_digest(candidate.encode("ascii", "ignore"), expected):
            return
    raise WebhookSignatureError("No matching signature.")
