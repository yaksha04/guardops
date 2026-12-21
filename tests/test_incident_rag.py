"""Incident memory stores verified fixes and returns the top 3."""

from pathlib import Path

from app.memory.incident_rag import IncidentMemory, bm25_scores


def test_seed_search_returns_a_kubernetes_oom_incident(tmp_path: Path) -> None:
    memory = IncidentMemory(tmp_path / "incidents.sqlite")
    assert memory.backend == "fts5"
    hits = memory.search("OOMKilled exit code 137 memory limit", limit=3)
    assert len(hits) <= 3
    assert hits
    assert hits[0].incident.category == "kubernetes"
    assert hits[0].incident.verified is True
    assert hits[0].incident.source == "synthetic"
    assert hits[0].score >= hits[-1].score


def test_store_then_retrieve_a_distinctive_signature(tmp_path: Path) -> None:
    memory = IncidentMemory(tmp_path / "incidents.sqlite")
    memory.store(
        title="Cache stampede",
        failure_signature="xylophone-cache-miss-4491 worker timeout",
        root_cause="A synthetic cache key expired during the demo.",
        fix_summary="Pin the cache key prefix.",
        patch="",
        category="resource",
        verified=True,
    )
    hits = memory.search("xylophone-cache-miss-4491", limit=3)
    assert hits[0].incident.title == "Cache stampede"
    assert len(hits) <= 3


def test_unverified_incidents_are_not_retrieved(tmp_path: Path) -> None:
    memory = IncidentMemory(tmp_path / "incidents.sqlite")
    memory.store(
        title="Hidden unverified",
        failure_signature="unique-unverified-zz9 should stay hidden",
        root_cause="Not verified.",
        fix_summary="Do not retrieve.",
        patch="",
        category="unknown",
        verified=False,
    )
    hits = memory.search("unique-unverified-zz9 hidden")
    assert all(hit.incident.title != "Hidden unverified" for hit in hits)


def test_top_three_cap(tmp_path: Path) -> None:
    memory = IncidentMemory(tmp_path / "incidents.sqlite")
    for index in range(5):
        memory.store(
            title=f"Module gap {index}",
            failure_signature="ModuleNotFoundError No module named requests requirements",
            root_cause="Missing dependency in a synthetic service.",
            fix_summary="Add the distribution.",
            patch="requests",
            category="dependency",
            verified=True,
        )
    hits = memory.search("ModuleNotFoundError requests requirements")
    assert len(hits) == 3


def test_python_bm25_ranks_the_overlapping_document_first() -> None:
    scores = bm25_scores(
        ["oomkilled", "memory"],
        [["checkout", "workflow"], ["oomkilled", "memory", "limit"], ["yaml", "tab"]],
    )
    assert scores[1] > scores[0]
    assert scores[1] > scores[2]


def test_empty_query_returns_nothing(tmp_path: Path) -> None:
    memory = IncidentMemory(tmp_path / "incidents.sqlite")
    assert memory.search("the and for") == []
