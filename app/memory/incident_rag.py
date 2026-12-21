"""Incident memory: SQLite FTS5 (BM25) with a pure-Python BM25 fallback.

Verified fixes are stored as rows, not embeddings. Retrieval returns the top 3
hits. There is no network call and no paid vector database. Scores are higher
when a hit is more relevant. FTS5's native bm25() is negated to match that
direction, because SQLite returns more-negative numbers for better matches.
"""

from __future__ import annotations

import math
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "your", "have",
    "was", "were", "are", "not", "but", "you", "all", "any", "can", "error",
}
_TOKEN_RE = re.compile(r"[a-z0-9_]{3,}")

# Synthetic seed corpus. These are not customer logs. `source` stays "synthetic"
# so a later report cannot mistake them for a real user's incidents.
SEED_INCIDENTS: tuple[dict[str, str], ...] = (
    {
        "title": "Python image tag does not exist",
        "failure_signature": "manifest for python:3.99-slim not found Dockerfile FROM",
        "root_cause": "The Dockerfile pins a Python tag that the registry does not publish.",
        "fix_summary": "Replace the base image with python:3.11-slim.",
        "patch": "FROM python:3.11-slim",
        "category": "docker",
    },
    {
        "title": "pip missing on Alpine",
        "failure_signature": "pip: not found Dockerfile FROM alpine",
        "root_cause": "Alpine does not include pip, and the Dockerfile never installed Python.",
        "fix_summary": "Switch the base image to python:3.11-slim.",
        "patch": "FROM python:3.11-slim",
        "category": "docker",
    },
    {
        "title": "Pod killed for memory",
        "failure_signature": "OOMKilled exit code 137 memory limit deployment",
        "root_cause": "The container memory limit is below the working set.",
        "fix_summary": "Raise the memory limit from 64Mi to 256Mi.",
        "patch": "memory: 256Mi",
        "category": "kubernetes",
    },
    {
        "title": "Image pull backoff",
        "failure_signature": "ImagePullBackOff ErrImagePull manifest unknown deployment image",
        "root_cause": "The pod image tag does not exist in the registry.",
        "fix_summary": "Use the tag the registry suggested in the pull error.",
        "patch": "image:",
        "category": "kubernetes",
    },
    {
        "title": "Workflow has no checkout",
        "failure_signature": "fatal: not a git repository actions checkout workflow",
        "root_cause": "The job reads the repo before actions/checkout.",
        "fix_summary": "Add actions/checkout@v4 as the first step.",
        "patch": "actions/checkout@v4",
        "category": "github_actions",
    },
    {
        "title": "python missing on the runner",
        "failure_signature": "python: command not found setup-python workflow",
        "root_cause": "The job calls python without actions/setup-python.",
        "fix_summary": "Add actions/setup-python@v4 before the run step.",
        "patch": "actions/setup-python@v4",
        "category": "github_actions",
    },
    {
        "title": "checkout action pin is unresolvable",
        "failure_signature": "Unable to resolve action actions/checkout@v1",
        "root_cause": "The workflow pins an action major that the runner cannot resolve.",
        "fix_summary": "Pin actions/checkout to @v4.",
        "patch": "actions/checkout@v4",
        "category": "github_actions",
    },
    {
        "title": "Missing Python dependency",
        "failure_signature": "ModuleNotFoundError No module named requests requirements.txt",
        "root_cause": "Application code imports a package that requirements.txt does not install.",
        "fix_summary": "Add the missing distribution to requirements.txt.",
        "patch": "requests",
        "category": "dependency",
    },
    {
        "title": "YAML tab character",
        "failure_signature": "found character that cannot start any token mapping values yaml tab",
        "root_cause": "A Kubernetes manifest uses a tab where YAML requires spaces.",
        "fix_summary": "Replace tabs with spaces.",
        "patch": "spaces",
        "category": "config",
    },
    {
        "title": "Test assertion mismatch",
        "failure_signature": "AssertionError assert expected status pytest",
        "root_cause": "A test assertion failed. Changing the assertion would hide the bug.",
        "fix_summary": "Report the assertion. Do not auto-edit the test.",
        "patch": "",
        "category": "test",
    },
    {
        "title": "Docker socket permission",
        "failure_signature": "permission denied /var/run/docker.sock",
        "root_cause": "The runner user cannot access the Docker socket.",
        "fix_summary": "Do not chmod 777 the socket. Escalate to the platform owner.",
        "patch": "",
        "category": "permissions",
    },
    {
        "title": "Disk full on the runner",
        "failure_signature": "no space left on device ENOSPC",
        "root_cause": "The runner filesystem is full.",
        "fix_summary": "Do not delete arbitrary paths. Escalate for runner cleanup.",
        "patch": "",
        "category": "resource",
    },
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def tokenize(text: str) -> list[str]:
    """Lowercase tokens used by both FTS query building and the Python ranker."""
    return [token for token in _TOKEN_RE.findall(text.lower()) if token not in _STOPWORDS]


@dataclass(frozen=True)
class Incident:
    """One stored failure and the fix that was verified, when a fix exists."""

    id: int
    title: str
    failure_signature: str
    root_cause: str
    fix_summary: str
    patch: str
    category: str
    verified: bool
    created_at: str
    source: str


@dataclass(frozen=True)
class IncidentHit:
    """A retrieved incident. `score` is higher for a closer match."""

    incident: Incident
    score: float


class IncidentMemory:
    """Store and retrieve verified incidents. `backend` is `fts5` or `python`."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.backend = "python"
        self._init_db()
        self._seed_if_empty()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS incidents (
                    id INTEGER PRIMARY KEY,
                    title TEXT NOT NULL,
                    failure_signature TEXT NOT NULL,
                    root_cause TEXT NOT NULL,
                    fix_summary TEXT NOT NULL,
                    patch TEXT NOT NULL,
                    category TEXT NOT NULL,
                    verified INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    source TEXT NOT NULL
                )
                """
            )
            try:
                conn.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS incident_fts USING fts5(
                        title, failure_signature, root_cause, fix_summary, category,
                        content='incidents', content_rowid='id', tokenize='porter'
                    )
                    """
                )
                conn.executescript(
                    """
                    CREATE TRIGGER IF NOT EXISTS incidents_ai AFTER INSERT ON incidents BEGIN
                        INSERT INTO incident_fts(rowid, title, failure_signature, root_cause, fix_summary, category)
                        VALUES (new.id, new.title, new.failure_signature, new.root_cause, new.fix_summary, new.category);
                    END;
                    CREATE TRIGGER IF NOT EXISTS incidents_ad AFTER DELETE ON incidents BEGIN
                        INSERT INTO incident_fts(incident_fts, rowid, title, failure_signature, root_cause, fix_summary, category)
                        VALUES ('delete', old.id, old.title, old.failure_signature, old.root_cause, old.fix_summary, old.category);
                    END;
                    """
                )
                self.backend = "fts5"
            except sqlite3.OperationalError:
                self.backend = "python"

    def _seed_if_empty(self) -> None:
        with self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) AS n FROM incidents").fetchone()["n"]
        if count:
            return
        for item in SEED_INCIDENTS:
            self.store(
                title=item["title"],
                failure_signature=item["failure_signature"],
                root_cause=item["root_cause"],
                fix_summary=item["fix_summary"],
                patch=item["patch"],
                category=item["category"],
                verified=True,
                source="synthetic",
            )

    def store(
        self,
        *,
        title: str,
        failure_signature: str,
        root_cause: str,
        fix_summary: str,
        patch: str,
        category: str,
        verified: bool,
        source: str = "session",
    ) -> int:
        """Insert one incident. Unverified rows are kept but not retrieved."""
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO incidents (
                    title, failure_signature, root_cause, fix_summary, patch,
                    category, verified, created_at, source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    title,
                    failure_signature,
                    root_cause,
                    fix_summary,
                    patch,
                    category,
                    1 if verified else 0,
                    _utc_now(),
                    source,
                ),
            )
            return int(cursor.lastrowid)

    def search(self, query: str, limit: int = 3) -> list[IncidentHit]:
        """Return up to `limit` verified incidents. `limit` defaults to the top 3."""
        if limit < 1:
            return []
        tokens = tokenize(query)[:24]
        if not tokens:
            return []
        if self.backend == "fts5":
            try:
                return self._search_fts(tokens, limit)
            except sqlite3.OperationalError:
                return self._search_python(tokens, limit)
        return self._search_python(tokens, limit)

    def _search_fts(self, tokens: list[str], limit: int) -> list[IncidentHit]:
        match = " OR ".join(f'"{token}"' for token in tokens)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT i.*, bm25(incident_fts) AS rank
                FROM incident_fts
                JOIN incidents i ON i.id = incident_fts.rowid
                WHERE incident_fts MATCH ? AND i.verified = 1
                ORDER BY rank
                LIMIT ?
                """,
                (match, limit),
            ).fetchall()
        # bm25() is more negative for a better match. Flip the sign.
        return [_hit_from_row(row, score=-float(row["rank"])) for row in rows]

    def _search_python(self, tokens: list[str], limit: int) -> list[IncidentHit]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM incidents WHERE verified = 1").fetchall()
        if not rows:
            return []
        documents = [
            tokenize(" ".join((row["title"], row["failure_signature"], row["root_cause"], row["category"])))
            for row in rows
        ]
        scores = bm25_scores(tokens, documents)
        ranked = sorted(zip(rows, scores), key=lambda pair: pair[1], reverse=True)
        hits = [_hit_from_row(row, score=score) for row, score in ranked if score > 0]
        return hits[:limit]


def bm25_scores(query_tokens: list[str], documents: list[list[str]], k1: float = 1.5, b: float = 0.75) -> list[float]:
    """Okapi BM25. Used when FTS5 is unavailable, and covered by unit tests."""
    total = len(documents)
    if total == 0:
        return []
    average = sum(len(doc) for doc in documents) / total or 1.0
    document_frequency: dict[str, int] = {}
    for doc in documents:
        for token in set(doc):
            document_frequency[token] = document_frequency.get(token, 0) + 1
    scores: list[float] = []
    for doc in documents:
        counts: dict[str, int] = {}
        for token in doc:
            counts[token] = counts.get(token, 0) + 1
        score = 0.0
        length = len(doc) or 1
        for token in query_tokens:
            freq = counts.get(token, 0)
            if freq == 0:
                continue
            df = document_frequency.get(token, 0)
            idf = math.log(1.0 + (total - df + 0.5) / (df + 0.5))
            score += idf * (freq * (k1 + 1)) / (freq + k1 * (1 - b + b * length / average))
        scores.append(score)
    return scores


def _hit_from_row(row: sqlite3.Row, score: float) -> IncidentHit:
    incident = Incident(
        id=row["id"],
        title=row["title"],
        failure_signature=row["failure_signature"],
        root_cause=row["root_cause"],
        fix_summary=row["fix_summary"],
        patch=row["patch"],
        category=row["category"],
        verified=bool(row["verified"]),
        created_at=row["created_at"],
        source=row["source"],
    )
    return IncidentHit(incident=incident, score=score)
