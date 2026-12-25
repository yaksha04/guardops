"""UserStore backends: SQLite fallback, DATABASE_URL parsing, and PostgreSQL logic.

The PostgreSQL tests run against a small in-memory fake that speaks just enough
of the DB-API, so the suite stays offline and fast. One optional test uses a real
local PostgreSQL when GUARDOPS_TEST_POSTGRES_URL is set.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest

from app.config import ROOT, load_settings
from app.users import UserStore, is_postgres_url, postgres_connect_kwargs

SRC = ROOT / "dashboard" / "src"


class FakeIntegrityError(Exception):
    pass


class FakePostgres:
    """In-memory stand-in for a PostgreSQL database shared by fake connections."""

    def __init__(self) -> None:
        self.rows: dict[str, tuple[str, str, int]] = {}
        self.statements: list[str] = []
        self.connections = 0
        self.closed = 0


class _FakeCursor:
    def __init__(self, db: FakePostgres) -> None:
        self.db = db
        self.description = None
        self._result: list[tuple] = []

    def execute(self, sql: str, params: tuple = ()) -> None:
        text = " ".join(sql.split())
        self.db.statements.append(text)
        upper = text.upper()
        if upper.startswith("CREATE TABLE IF NOT EXISTS USERS"):
            return
        if upper.startswith("INSERT INTO USERS"):
            username, salt, digest, iterations = params
            if username in self.db.rows:
                import pg8000.exceptions

                raise pg8000.exceptions.DatabaseError(
                    {"S": "ERROR", "C": "23505", "M": 'duplicate key value violates unique constraint "users_pkey"'}
                )
            self.db.rows[username] = (salt, digest, iterations)
            return
        if upper.startswith("SELECT 1 FROM USERS"):
            self.description = [("?column?",)]
            self._result = [(1,)] if params[0] in self.db.rows else []
            return
        if upper.startswith("SELECT SALT, PASSWORD_HASH, ITERATIONS FROM USERS"):
            self.description = [("salt",), ("password_hash",), ("iterations",)]
            row = self.db.rows.get(params[0])
            self._result = [row] if row else []
            return
        raise AssertionError(f"unexpected SQL: {text}")

    def fetchall(self) -> list[tuple]:
        return list(self._result)

    def close(self) -> None:
        pass


class _FakeConnection:
    def __init__(self, db: FakePostgres) -> None:
        self.db = db
        db.connections += 1

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self.db)

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        self.db.closed += 1


@pytest.fixture
def fake_pg(monkeypatch: pytest.MonkeyPatch) -> FakePostgres:
    db = FakePostgres()
    import pg8000.exceptions

    monkeypatch.setattr(
        UserStore, "_pg_integrity_errors", staticmethod(lambda: (FakeIntegrityError, pg8000.exceptions.DatabaseError))
    )
    return db


def _pg_store(db: FakePostgres, tmp_path: Path, url: str = "postgresql://user:pw@db.internal:5432/guardops") -> UserStore:
    return UserStore(tmp_path / "unused.sqlite", url, pg_connect=lambda _url: _FakeConnection(db))


# -- SQLite fallback ---------------------------------------------------------


def test_sqlite_fallback_when_database_url_is_empty(tmp_path: Path) -> None:
    store = UserStore(tmp_path / "users.sqlite", "")
    assert store.backend == "sqlite"
    assert store.create("alice", "correct-horse") is None
    assert store.verify("alice", "correct-horse")
    assert not store.verify("alice", "wrong-password")
    assert store.exists("alice")
    assert store.create("alice", "another-password") == "That username is already taken."
    with sqlite3.connect(tmp_path / "users.sqlite") as conn:
        stored = conn.execute("SELECT password_hash FROM users WHERE username = 'alice'").fetchone()[0]
    assert "correct-horse" not in stored


def test_default_constructor_still_uses_sqlite(tmp_path: Path) -> None:
    store = UserStore(tmp_path / "legacy.sqlite")
    assert store.backend == "sqlite"
    assert store.create("bob", "long-enough-pw") is None
    assert UserStore(tmp_path / "legacy.sqlite").verify("bob", "long-enough-pw")


# -- DATABASE_URL parsing ----------------------------------------------------


def test_database_url_config_is_read_and_stripped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert load_settings().database_url == ""
    monkeypatch.setenv("DATABASE_URL", "  postgresql://user:pw@db.internal:5432/guardops  ")
    assert load_settings().database_url == "postgresql://user:pw@db.internal:5432/guardops"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("postgres://u:p@h/db", True),
        ("postgresql://u:p@h/db", True),
        ("  POSTGRESQL://u:p@h/db", True),
        ("", False),
        ("sqlite:///data/guardops.sqlite", False),
    ],
)
def test_is_postgres_url(url: str, expected: bool) -> None:
    assert is_postgres_url(url) is expected


def test_postgres_connect_kwargs_parse_both_schemes() -> None:
    for scheme in ("postgres", "postgresql"):
        kwargs = postgres_connect_kwargs(f"{scheme}://guard%40user:p%40ss@dpg-host:5433/guardops_db")
        assert kwargs == {
            "user": "guard@user",
            "password": "p@ss",
            "host": "dpg-host",
            "port": 5433,
            "database": "guardops_db",
        }
    assert postgres_connect_kwargs("postgresql://u:p@h/db?sslmode=disable")["ssl_context"] is False
    assert "ssl_context" not in postgres_connect_kwargs("postgresql://u:p@h/db?sslmode=require")


# -- PostgreSQL backend ------------------------------------------------------


def test_postgres_backend_creates_table_and_round_trips(fake_pg: FakePostgres, tmp_path: Path) -> None:
    store = _pg_store(fake_pg, tmp_path, "postgres://user:pw@db.internal/guardops")
    assert store.backend == "postgresql"
    assert any(s.upper().startswith("CREATE TABLE IF NOT EXISTS USERS") for s in fake_pg.statements)
    assert any("TIMESTAMPTZ DEFAULT NOW()" in s for s in fake_pg.statements)
    assert not (tmp_path / "unused.sqlite").exists()

    assert store.create("carol", "correct-horse") is None
    assert store.exists("carol")
    assert store.verify("carol", "correct-horse")
    assert not store.verify("carol", "wrong-password")
    assert not store.verify("nobody", "correct-horse")
    assert "correct-horse" not in fake_pg.rows["carol"][1]
    # Every statement uses %s placeholders, never interpolated values.
    assert all("carol" not in s for s in fake_pg.statements)
    # Connections are closed after each operation.
    assert fake_pg.connections == fake_pg.closed


def test_postgres_duplicate_username_is_reported_cleanly(fake_pg: FakePostgres, tmp_path: Path) -> None:
    store = _pg_store(fake_pg, tmp_path)
    assert store.create("dave", "long-enough-pw") is None
    assert store.create(" dave ", "another-long-pw") == "That username is already taken."
    assert store.verify("dave", "long-enough-pw")


def test_postgres_backend_keeps_validation_rules(fake_pg: FakePostgres, tmp_path: Path) -> None:
    store = _pg_store(fake_pg, tmp_path)
    assert store.create("", "long-enough-pw") == "Enter a username."
    assert store.create("erin", "short") is not None
    assert store.create("demo", "long-enough-pw", reserved="demo") == "That username is already taken."
    assert fake_pg.rows == {}


def test_accounts_survive_a_new_store_on_the_same_postgres(fake_pg: FakePostgres, tmp_path: Path) -> None:
    assert _pg_store(fake_pg, tmp_path).create("frank", "long-enough-pw") is None
    # A restart builds a new UserStore; the PostgreSQL rows are still there.
    assert _pg_store(fake_pg, tmp_path).verify("frank", "long-enough-pw")


@pytest.mark.skipif(not os.environ.get("GUARDOPS_TEST_POSTGRES_URL"), reason="no local PostgreSQL configured")
def test_real_postgres_round_trip(tmp_path: Path) -> None:
    url = os.environ["GUARDOPS_TEST_POSTGRES_URL"]
    store = UserStore(tmp_path / "unused.sqlite", url)
    name = "guardops_pg_test_user"
    import pg8000.dbapi

    from app.users import postgres_connect_kwargs as kwargs

    def cleanup() -> None:
        conn = pg8000.dbapi.connect(**kwargs(url))
        cur = conn.cursor()
        cur.execute("DELETE FROM users WHERE username = %s", (name,))
        conn.commit()
        conn.close()

    cleanup()
    try:
        assert store.create(name, "long-enough-pw") is None
        assert store.create(name, "another-long-pw") == "That username is already taken."
        assert UserStore(tmp_path / "unused.sqlite", url).verify(name, "long-enough-pw")
    finally:
        cleanup()


# -- Browser password saving -------------------------------------------------


def test_login_view_supports_browser_password_saving() -> None:
    view = (SRC / "components" / "LoginView.jsx").read_text(encoding="utf-8")
    assert 'method="post"' in view
    assert 'action={isNew ? "/api/signup" : "/api/login"}' in view
    assert 'autoComplete="on"' in view
    assert "onSubmit={handleSubmit}" in view
    assert 'name="username"' in view
    assert 'autoComplete="username"' in view
    assert 'name="password"' in view
    assert 'autoComplete={isNew ? "new-password" : "current-password"}' in view
    assert '"PasswordCredential" in window' in view
    assert "navigator.credentials?.store" in view
    assert "new window.PasswordCredential({ id: username.trim(), password })" in view
    assert "await rememberCredentials(username, password);" in view
