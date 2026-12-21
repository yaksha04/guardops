"""Evidence score for a diagnosis.

This is not a measured accuracy rate. It is a deterministic function of what
the pipeline actually observed: a named category, a citation that matches the
log, a retrieved incident in the same category, and a commit message that
shares tokens with the log. The critic and OPA read this number. The model
cannot raise it.
"""

from __future__ import annotations


def evidence_confidence(
    *,
    category: str,
    injection: bool,
    citation_ok: bool,
    rag_hit: bool,
    commit_overlap: bool,
) -> float:
    """Return a score in [0, 0.95]. Injection and unknown stay below the OPA gate."""
    if injection:
        return 0.15
    if category == "unknown":
        return 0.40
    score = 0.45 + 0.25
    if citation_ok:
        score += 0.15
    if rag_hit:
        score += 0.10
    if commit_overlap:
        score += 0.05
    return round(min(score, 0.95), 2)
