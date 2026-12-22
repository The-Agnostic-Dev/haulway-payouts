import hashlib
import hmac
import time


def sign(secret: str, body: bytes, algorithm: str = "sha256") -> str:
    return hmac.new(secret.encode(), body, getattr(hashlib, algorithm)).hexdigest()


def matches(expected: str, given: str | None) -> bool:
    return given is not None and hmac.compare_digest(expected.encode(), given.strip().encode())


def service_headers(secret: str, body: bytes, now: float | None = None) -> dict[str, str]:
    """Same scheme as merchant webhooks: HMAC over "<timestamp>.<body>"."""
    timestamp = str(int(now if now is not None else time.time()))
    return {
        "x-haulway-timestamp": timestamp,
        "x-haulway-signature": sign(secret, timestamp.encode() + b"." + body),
    }
