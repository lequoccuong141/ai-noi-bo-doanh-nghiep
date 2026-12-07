"""Xác thực mật khẩu (PBKDF2-SHA256), kiểm tra độ mạnh mật khẩu, chống dò mật khẩu và JWT HS256."""

from __future__ import annotations

import base64
from collections import deque
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from typing import Any

from app.config import settings

PBKDF2_ITERATIONS = 260_000

_WEAK_SECRET_PREFIXES = ("dev-only", "change-this", "secret", "test")


def is_weak_jwt_secret(secret: str) -> bool:
    s = (secret or "").strip()
    if len(s) < 32:
        return True
    low = s.lower()
    return any(low.startswith(p) for p in _WEAK_SECRET_PREFIXES)


def validate_password_strength(password: str) -> str | None:
    """Trả về thông báo lỗi tiếng Việt nếu mật khẩu yếu, ngược lại trả None."""
    if len(password) < 8:
        return "Mật khẩu phải có ít nhất 8 ký tự."
    if len(password) > 128:
        return "Mật khẩu không được vượt quá 128 ký tự."
    if not re.search(r"[A-Z]", password):
        return "Mật khẩu phải chứa ít nhất 1 chữ cái viết hoa (A-Z)."
    if not re.search(r"[a-z]", password):
        return "Mật khẩu phải chứa ít nhất 1 chữ cái viết thường (a-z)."
    if not re.search(r"[0-9]", password):
        return "Mật khẩu phải chứa ít nhất 1 chữ số (0-9)."
    return None


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, iter_str, salt, expected_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
        return hmac.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def create_access_token(payload: dict[str, Any], expires_minutes: int | None = None) -> str:
    now = int(time.time())
    exp = now + (expires_minutes or settings.JWT_EXPIRE_MINUTES) * 60
    header = {"alg": "HS256", "typ": "JWT"}
    body = {**payload, "iat": now, "exp": exp}

    header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    body_b64 = _b64url_encode(json.dumps(body, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{body_b64}".encode("ascii")

    sig = hmac.new(settings.JWT_SECRET_KEY.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{body_b64}.{_b64url_encode(sig)}"


def decode_access_token(token: str) -> dict[str, Any] | None:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        header_b64, body_b64, sig_b64 = parts
        signing_input = f"{header_b64}.{body_b64}".encode("ascii")
        expected_sig = hmac.new(settings.JWT_SECRET_KEY.encode("utf-8"), signing_input, hashlib.sha256).digest()
        provided_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, provided_sig):
            return None

        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        if header.get("alg") != "HS256":
            return None

        payload = json.loads(_b64url_decode(body_b64).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


class LoginRateLimiter:
    """Chống dò mật khẩu (brute-force & password spraying) theo (IP, username) và tổng theo IP."""

    def __init__(self, max_attempts: int = 5, lockout_seconds: int = 900) -> None:
        self.max_attempts = max(1, max_attempts)
        self.lockout_seconds = max(30, lockout_seconds)
        self.max_ip_attempts = self.max_attempts * 4
        self._lock = threading.Lock()
        self._pair_failures: dict[tuple[str, str], deque[float]] = {}
        self._ip_failures: dict[str, deque[float]] = {}

    def _prune(self, bucket: deque[float], now: float) -> None:
        cutoff = now - self.lockout_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

    def retry_after_seconds(self, client_ip: str, username: str) -> int:
        """Trả về số giây còn phải chờ nếu đang bị khóa, ngược lại trả 0."""
        now = time.monotonic()
        pair = (client_ip, username.strip().lower())
        with self._lock:
            wait = 0
            pair_q = self._pair_failures.get(pair)
            if pair_q is not None:
                self._prune(pair_q, now)
                if len(pair_q) >= self.max_attempts:
                    wait = max(wait, int(self.lockout_seconds - (now - pair_q[0])) + 1)

            ip_q = self._ip_failures.get(client_ip)
            if ip_q is not None:
                self._prune(ip_q, now)
                if len(ip_q) >= self.max_ip_attempts:
                    wait = max(wait, int(self.lockout_seconds - (now - ip_q[0])) + 1)
            return wait

    def record_failure(self, client_ip: str, username: str) -> None:
        now = time.monotonic()
        pair = (client_ip, username.strip().lower())
        with self._lock:
            pair_q = self._pair_failures.setdefault(pair, deque())
            self._prune(pair_q, now)
            pair_q.append(now)

            ip_q = self._ip_failures.setdefault(client_ip, deque())
            self._prune(ip_q, now)
            ip_q.append(now)

    def record_success(self, client_ip: str, username: str) -> None:
        pair = (client_ip, username.strip().lower())
        with self._lock:
            self._pair_failures.pop(pair, None)

    def reset(self) -> None:
        with self._lock:
            self._pair_failures.clear()
            self._ip_failures.clear()


login_rate_limiter = LoginRateLimiter(
    max_attempts=settings.LOGIN_MAX_ATTEMPTS,
    lockout_seconds=settings.LOGIN_LOCKOUT_SECONDS,
)
