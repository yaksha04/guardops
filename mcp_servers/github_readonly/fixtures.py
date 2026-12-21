"""Synthetic GitHub data for fixture mode. Nothing here is a real customer log."""

from __future__ import annotations

SAMPLE_LOG = """\
2026-04-02T12:00:01Z ##[group]Run pytest
2026-04-02T12:00:02Z Collecting tests
2026-04-02T12:00:03Z ImportError: cannot import requests
2026-04-02T12:00:03Z ModuleNotFoundError: No module named 'requests'
2026-04-02T12:00:04Z ##[error]Process completed with exit code 1
"""

SAMPLE_COMMITS = (
    {
        "sha": "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678",
        "message": "Add health check that imports requests",
    },
    {
        "sha": "b2c3d4e5f60718293a4b5c6d7e8f9012345678ab",
        "message": "Bump CI runner image",
    },
)

SAMPLE_WORKFLOW = """\
name: ci
on: [push]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: test
        run: pytest
"""

SAMPLE_ISSUES = (
    {
        "number": 42,
        "title": "CI fails importing requests",
        "body": "ModuleNotFoundError: No module named 'requests' on the demo service.",
        "state": "open",
    },
)
