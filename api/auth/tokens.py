import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

_hasher = PasswordHasher()


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + padding).encode("ascii"))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        return bool(_hasher.verify(stored_hash, password))
    except (VerifyMismatchError, InvalidHashError):
        return False


def hash_service_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_service_token() -> str:
    return f"kv_svc_{secrets.token_urlsafe(32)}"


def create_access_token(
    subject: str,
    role: str,
    ttl_seconds: int,
    secret: str,
) -> str:
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": subject,
        "role": role,
        "iat": now,
        "exp": now + ttl_seconds,
    }
    encoded_header = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    encoded_payload = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
    signature = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{encoded_header}.{encoded_payload}.{_b64url_encode(signature)}"


def decode_access_token(token: str, secret: str) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Invalid token format")
    encoded_header, encoded_payload, encoded_sig = parts
    signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
    expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    try:
        actual_sig = _b64url_decode(encoded_sig)
        header = json.loads(_b64url_decode(encoded_header).decode("utf-8"))
        payload = json.loads(_b64url_decode(encoded_payload).decode("utf-8"))
    except Exception as exc:
        raise ValueError("Malformed token encoding") from exc

    if header.get("alg") != "HS256" or not hmac.compare_digest(expected_sig, actual_sig):
        raise ValueError("Invalid token signature")
    exp = payload.get("exp")
    if not isinstance(exp, int) or int(time.time()) >= exp:
        raise ValueError("Token expired")
    if not isinstance(payload.get("sub"), str) or not isinstance(payload.get("role"), str):
        raise ValueError("Missing subject or role claims")
    return dict(payload)


def sign_evidence_token(
    opaque_key: str,
    actor: str,
    ttl_seconds: int,
    secret: str,
) -> str:
    capped_ttl = min(max(ttl_seconds, 1), 300)
    exp = int(time.time()) + capped_ttl
    payload = {"k": opaque_key, "a": actor, "exp": exp}
    encoded = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).digest()
    return f"{encoded}.{_b64url_encode(sig)}"


def verify_evidence_token(token: str, opaque_key: str, secret: str) -> str:
    parts = token.split(".")
    if len(parts) != 2:
        raise ValueError("Invalid evidence token")
    encoded, encoded_sig = parts
    expected_sig = hmac.new(
        secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256
    ).digest()
    try:
        actual_sig = _b64url_decode(encoded_sig)
        payload = json.loads(_b64url_decode(encoded).decode("utf-8"))
    except Exception as exc:
        raise ValueError("Malformed evidence token") from exc
    if not hmac.compare_digest(expected_sig, actual_sig):
        raise ValueError("Invalid evidence token signature")
    if payload.get("k") != opaque_key:
        raise ValueError("Evidence key mismatch")
    exp = payload.get("exp")
    if not isinstance(exp, int) or int(time.time()) >= exp:
        raise ValueError("Evidence link expired")
    actor = payload.get("a")
    if not isinstance(actor, str):
        raise ValueError("Invalid actor claim")
    return actor
