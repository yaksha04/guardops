"""Accounts created from the sign-in page.

Passwords are stored only as PBKDF2-HMAC-SHA256 hashes with a random salt per
user. The plaintext password is never stored or logged. Accounts live in the
same SQLite file as telemetry, so on a free Render disk they disappear when the
service redeploys or restarts.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
from pathlib import Path

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 256
_USERNAME = re.compile(r"^[A-Za-z0-9._-]{3,32}$")
_ITERATIONS = 240_000


class UserStore:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    username TEXT PRIMARY KEY,
                    salt TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    iterations INTEGER NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, check_same_thread=False)

    def exists(self, username: str) -> bool:
        with self._connect() as conn:
            row = conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()
        return row is not None

    def create(self, username: str, password: str, *, reserved: str = "") -> str | None:
        """Create an account. Returns an error message, or None on success."""
        username = username.strip()
        if not username:
            return "Enter a username."
        if not _USERNAME.match(username):
            return "Username must be 3 to 32 characters: letters, digits, dot, dash, or underscore."
        if len(password) < MIN_PASSWORD_LENGTH:
            return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
        if len(password) > MAX_PASSWORD_LENGTH:
            return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
        if reserved and username.lower() == reserved.strip().lower():
            return "That username is already taken."
        salt = secrets.token_bytes(16)
        digest = _hash(password, salt, _ITERATIONS)
        try:
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO users (username, salt, password_hash, iterations) VALUES (?, ?, ?, ?)",
                    (username, salt.hex(), digest, _ITERATIONS),
                )
        except sqlite3.IntegrityError:
            return "That username is already taken."
        return None

    def verify(self, username: str, password: str) -> bool:
        username = username.strip()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT salt, password_hash, iterations FROM users WHERE username = ?", (username,)
            ).fetchone()
        if row is None:
            # Spend similar work so a missing user is not obvious from timing.
            _hash(password[:MAX_PASSWORD_LENGTH], b"\x00" * 16, _ITERATIONS)
            return False
        salt_hex, expected, iterations = row
        given = _hash(password[:MAX_PASSWORD_LENGTH], bytes.fromhex(salt_hex), int(iterations))
        return hmac.compare_digest(given, expected)


def _hash(password: str, salt: bytes, iterations: int) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations).hex()
