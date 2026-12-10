import os
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit


def redact_rtsp_url(url: str) -> str:
    """Replace embedded username/password in RTSP/HTTP URLs before logging."""
    parts = urlsplit(url)
    if parts.username is None and parts.password is None:
        return url
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port is not None else ""
    netloc = f"***:***@{host}{port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def resolve_rtsp_secret(secret_ref: str) -> str:
    value = os.getenv(secret_ref, "").strip()
    if not value:
        raise RuntimeError(f"RTSP secret reference not set in environment: {secret_ref}")
    return value


@dataclass
class ReconnectPolicy:
    base_delay: float = 1.0
    max_delay: float = 30.0
    factor: float = 2.0
    max_attempts: int | None = None
    attempts: int = 0

    def next_delay(self) -> float | None:
        if self.max_attempts is not None and self.attempts >= self.max_attempts:
            return None
        delay = min(self.base_delay * (self.factor**self.attempts), self.max_delay)
        self.attempts += 1
        return delay

    def reset(self) -> None:
        self.attempts = 0
