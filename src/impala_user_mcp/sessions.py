"""In-memory session store.

- The token handed to the user is random (256 bit); only its SHA-256 is stored.
- The password is kept Fernet-encrypted with a per-process key, never written to disk.
- Sessions expire after an absolute TTL and an idle timeout. A gateway restart logs everyone out.
"""

import hashlib
import secrets
import threading
import time
from dataclasses import dataclass

from cryptography.fernet import Fernet

TOKEN_PREFIX = "ius_"


@dataclass
class _Session:
    username: str
    password_enc: bytes | None  # None = SSO session, runs via Impala delegation
    created_at: float
    expires_at: float
    last_used: float


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class SessionStore:
    def __init__(self, ttl_seconds: int, idle_seconds: int) -> None:
        self.ttl = ttl_seconds
        self.idle = idle_seconds
        self._fernet = Fernet(Fernet.generate_key())
        self._sessions: dict[str, _Session] = {}
        self._lock = threading.Lock()

    def create(self, username: str, password: str) -> tuple[str, float]:
        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        now = time.time()
        s = _Session(username, self._fernet.encrypt(password.encode()), now, now + self.ttl, now)
        with self._lock:
            self._purge(now)
            self._sessions[_hash(token)] = s
        return token, s.expires_at

    def create_delegated(self, username: str, ttl_seconds: int) -> tuple[str, float]:
        """Session for a user already authenticated by CAI SSO. Holds no password."""
        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        now = time.time()
        with self._lock:
            self._purge(now)
            self._sessions[_hash(token)] = _Session(username, None, now, now + ttl_seconds, now)
        return token, now + ttl_seconds

    def resolve(self, token: str) -> tuple[str, str | None, float] | None:
        """Return (username, password, expires_at) or None if missing/expired. password None = delegated."""
        now = time.time()
        with self._lock:
            s = self._sessions.get(_hash(token or ""))
            if not s:
                return None
            if now > s.expires_at or now - s.last_used > self.idle:
                del self._sessions[_hash(token)]
                return None
            s.last_used = now
        password = self._fernet.decrypt(s.password_enc).decode() if s.password_enc else None
        return s.username, password, s.expires_at

    def revoke(self, token: str) -> bool:
        with self._lock:
            return self._sessions.pop(_hash(token or ""), None) is not None

    def revoke_user(self, username: str) -> int:
        with self._lock:
            keys = [k for k, s in self._sessions.items() if s.username == username]
            for k in keys:
                del self._sessions[k]
            return len(keys)

    def _purge(self, now: float) -> None:
        for k in [k for k, s in self._sessions.items() if now > s.expires_at or now - s.last_used > self.idle]:
            del self._sessions[k]


class LoginRateLimiter:
    """Max N failed logins per username within a window."""

    def __init__(self, max_failures: int = 5, window_seconds: int = 300) -> None:
        self.max = max_failures
        self.window = window_seconds
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def blocked(self, username: str) -> bool:
        now = time.time()
        with self._lock:
            recent = [t for t in self._fails.get(username, []) if now - t < self.window]
            self._fails[username] = recent
            return len(recent) >= self.max

    def fail(self, username: str) -> None:
        with self._lock:
            self._fails.setdefault(username, []).append(time.time())

    def reset(self, username: str) -> None:
        with self._lock:
            self._fails.pop(username, None)
