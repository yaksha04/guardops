"""Accounts created from the sign-in page.

Passwords are stored only as PBKDF2-HMAC-SHA256 hashes with a random salt per
user. The plaintext password is never stored or logged.

Accounts live in SQLite (the same file as telemetry) by default. When
`DATABASE_URL` points at PostgreSQL, accounts live there instead, so they
survive a redeploy or restart on a host whose disk is ephemeral, such as a free
Render web service.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qsl, unquote, urlsplit

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 256
_USERNAME = re.compile(r"^[A-Za-z0-9._-]{3,32}$")
_ITERATIONS = 240_000

_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY,
    salt TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    iterations INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""

_POSTGRES_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY,
    salt TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    iterations INTEGER NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
)
"""


def is_postgres_url(database_url: str | None) -> bool:
    """True when the URL names a PostgreSQL database."""
    url = (database_url or "").strip().lower()
    return url.startswith("postgres://") or url.startswith("postgresql://")


def postgres_connect_kwargs(database_url: str) -> dict[str, Any]:
    """Parse a `postgres://` or `postgresql://` URL into pg8000 connect arguments.

    Accepts both schemes (Render hands out `postgresql://`; some hosts still
    use `postgres://`). `sslmode=disable` turns TLS off; any other `sslmode`
    leaves pg8000's default. The result is only used to connect, never logged.
    """
    parts = urlsplit(database_url.strip())
    kwargs: dict[str, Any] = {
        "user": unquote(parts.username or ""),
        "host": parts.hostname or "localhost",
        "port": parts.port or 5432,
        "database": unquote(parts.path.lstrip("/")) or None,
    }
    if parts.password is not None:
        kwargs["password"] = unquote(parts.password)
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key == "sslmode" and value == "disable":
            kwargs["ssl_context"] = False
    return kwargs


class UserStore:
    def __init__(
        self,
        path: Path | str,
        database_url: str = "",
        *,
        pg_connect: Callable[[str], Any] | None = None,
    ):
        self.path = Path(path)
        self.database_url = (database_url or "").strip()
        self.backend = "postgresql" if is_postgres_url(self.database_url) else "sqlite"
        self._pg_connect = pg_connect
        if self.backend == "postgresql":
            with self._pg_cursor() as cursor:
                cursor.execute(_POSTGRES_SCHEMA)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(_SQLITE_SCHEMA)

    # -- SQLite -----------------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, check_same_thread=False)

    # -- PostgreSQL -------------------------------------------------------
    def _pg_connection(self) -> Any:
        if self._pg_connect is not None:
            return self._pg_connect(self.database_url)
        import pg8000.dbapi

        return pg8000.dbapi.connect(**postgres_connect_kwargs(self.database_url))

    def _pg_cursor(self) -> "_PgCursor":
        return _PgCursor(self._pg_connection())

    def _pg_query(self, sql: str, params: tuple = ()) -> list[tuple]:
        with self._pg_cursor() as cursor:
            cursor.execute(sql, params)
            return [tuple(row) for row in cursor.fetchall()]

    @staticmethod
    def _pg_integrity_errors() -> tuple[type[BaseException], ...]:
        try:
            import pg8000.exceptions

            # pg8000 raises DatabaseError (not IntegrityError) for server errors
            # such as a duplicate key; _is_unique_violation narrows it to 23505.
            return (pg8000.exceptions.DatabaseError,)
        except ImportError:
            return ()

    # -- public API -------------------------------------------------------
    def exists(self, username: str) -> bool:
        if self.backend == "postgresql":
            return bool(self._pg_query("SELECT 1 FROM users WHERE username = %s", (username,)))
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
        if self.backend == "postgresql":
            try:
                with self._pg_cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO users (username, salt, password_hash, iterations) VALUES (%s, %s, %s, %s)",
                        (username, salt.hex(), digest, _ITERATIONS),
                    )
            except self._pg_integrity_errors() as exc:
                if _is_unique_violation(exc):
                    return "That username is already taken."
                raise
            return None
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
        if self.backend == "postgresql":
            rows = self._pg_query(
                "SELECT salt, password_hash, iterations FROM users WHERE username = %s", (username,)
            )
            row = rows[0] if rows else None
        else:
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


class _PgCursor:
    """Open a cursor, commit on success, roll back on error, and always close."""

    def __init__(self, conn: Any):
        self._conn = conn

    def __enter__(self) -> Any:
        self._cursor = self._conn.cursor()
        return self._cursor

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        try:
            if exc_type is None:
                self._conn.commit()
            else:
                self._conn.rollback()
        finally:
            try:
                self._cursor.close()
            finally:
                self._conn.close()


def _is_unique_violation(exc: BaseException) -> bool:
    """PostgreSQL reports a duplicate primary key as SQLSTATE 23505."""
    for arg in exc.args:
        if isinstance(arg, dict) and arg.get("C") == "23505":
            return True
    text = str(exc)
    return "23505" in text or "duplicate key" in text.lower() or "unique" in text.lower()


def _hash(password: str, salt: bytes, iterations: int) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations).hex()
