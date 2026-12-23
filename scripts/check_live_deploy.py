"""Check that the live Render deploy is healthy and serves this commit's dashboard.

Render auto-deploys ``main``. This script does not start a deploy. It waits for
``/health`` to report ok, then compares the dashboard asset names served by the
live site with the asset names in the local ``dashboard/dist`` build of the
commit being checked. A mismatch means the live site still serves another commit.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ASSET = re.compile(r"/assets/[A-Za-z0-9_.-]+\.(?:js|css)")


def fetch(url: str, timeout: float = 30) -> tuple[int, str]:
    request = urllib.request.Request(url, headers={"User-Agent": "guardops-deploy-check"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0, ""


def local_assets(dist: Path) -> set[str]:
    index = dist / "index.html"
    if not index.is_file():
        raise SystemExit(f"::error::{index} is missing. Run npm run build in dashboard/ first.")
    return set(ASSET.findall(index.read_text(encoding="utf-8")))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="https://guardops-yaksha04.onrender.com")
    parser.add_argument("--dist", default="dashboard/dist")
    parser.add_argument("--timeout-seconds", type=int, default=900)
    parser.add_argument("--interval-seconds", type=int, default=20)
    args = parser.parse_args()
    base = args.url.rstrip("/")
    expected = local_assets(Path(args.dist))
    deadline = time.time() + args.timeout_seconds
    last = "no check ran"
    while True:
        status, body = fetch(base + "/health")
        healthy = False
        if status == 200:
            try:
                healthy = json.loads(body).get("status") == "ok"
            except ValueError:
                healthy = False
        if not healthy:
            last = f"/health returned HTTP {status}"
        else:
            page_status, html = fetch(base + "/")
            live = set(ASSET.findall(html))
            if page_status == 200 and live == expected:
                signin_status, _ = fetch(base + "/signin")
                app_status, _ = fetch(base + "/app")
                if signin_status == 200 and app_status == 200:
                    print(f"Live deploy is healthy and serves this commit's dashboard: {sorted(expected)}")
                    return 0
                last = f"/signin returned HTTP {signin_status}, /app returned HTTP {app_status}"
            else:
                last = (
                    f"live dashboard assets {sorted(live)} do not match this commit {sorted(expected)} "
                    f"(GET / returned HTTP {page_status})"
                )
        print(f"waiting: {last}", flush=True)
        if time.time() >= deadline:
            print(
                f"::error::Live deploy check failed after {args.timeout_seconds}s: {last}. "
                "If the live site still serves an older commit, Render did not deploy this push."
            )
            return 1
        time.sleep(args.interval_seconds)


if __name__ == "__main__":
    sys.exit(main())
