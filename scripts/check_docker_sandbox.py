"""Run one known-good dependency patch inside the networkless Docker sandbox.

Used by the CI job `docker-sandbox`. The check fails if the container is not
started with `--network=none` and a memory cap, or if the result did not come
from the Docker backend. If Docker is not installed or the daemon does not
answer, the check prints SKIP and exits 0 without running the local sandbox,
so a skipped run is never reported as a passed Docker run.

Exit codes: 0 passed or skipped, 1 failed.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.agent.fixers import unified_diff  # noqa: E402
from app.safety import load_contract  # noqa: E402
from app.sandbox import verifier  # noqa: E402

OLD = "fastapi==0.115.0\n"
NEW = "fastapi==0.115.0\nrequests\n"
COMMAND = "file-contains requirements.txt requests"


def docker_status() -> str | None:
    """None when Docker can run containers, otherwise the reason it cannot."""
    if shutil.which("docker") is None:
        return "the docker binary is not installed"
    try:
        probe = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"docker info failed: {type(exc).__name__}"
    if probe.returncode != 0:
        return "the docker daemon did not answer"
    return None


def main() -> int:
    reason = docker_status()
    if reason is not None:
        print(f"SKIP: Docker sandbox check not run because {reason}. The local sandbox was not used as a substitute.")
        return 0

    image = "python:3.11-alpine"
    pull = subprocess.run(["docker", "pull", image], capture_output=True, text=True, check=False)
    if pull.returncode != 0:
        print(f"FAIL: could not pull {image}: {pull.stderr.strip()[:300]}")
        return 1

    seen: list[list[str]] = []
    real_run = subprocess.run

    def recording_run(argv, *args, **kwargs):
        seen.append(list(argv))
        return real_run(argv, *args, **kwargs)

    verifier.subprocess.run = recording_run
    try:
        diff = unified_diff("requirements.txt", OLD, NEW)
        result = verifier.verify_fix(
            {"requirements.txt": OLD},
            diff,
            COMMAND,
            contract=load_contract(),
            use_docker=True,
            timeout_sec=60,
            memory="256m",
            docker_image=image,
        )
        rejected = verifier.verify_fix(
            {"requirements.txt": OLD},
            diff,
            "curl https://example.invalid",
            contract=load_contract(),
            use_docker=True,
            timeout_sec=60,
        )
    finally:
        verifier.subprocess.run = real_run

    failures = []
    docker_runs = [argv for argv in seen if argv[:2] == ["docker", "run"]]
    if result.backend != "docker":
        failures.append(f"backend was {result.backend}, expected docker")
    if not result.passed or result.exit_code != 0:
        failures.append(f"dependency patch did not pass: exit {result.exit_code}: {result.output[:300]}")
    if len(docker_runs) != 1:
        failures.append(f"expected one docker run, saw {len(docker_runs)}")
    for argv in docker_runs:
        if "--network=none" not in argv:
            failures.append("--network=none missing from docker run argv")
        if not any(flag.startswith("--memory=") for flag in argv):
            failures.append("--memory cap missing from docker run argv")
    if rejected.exit_code != 126 or rejected.backend != "rejected":
        failures.append(f"non-allowlisted command was not rejected: exit {rejected.exit_code} backend {rejected.backend}")
    if len(docker_runs) != len([argv for argv in seen if argv[:2] == ["docker", "run"]]):
        failures.append("non-allowlisted command reached docker run")

    if failures:
        for item in failures:
            print(f"FAIL: {item}")
        return 1
    print(
        "PASS: dependency patch passed inside docker run with --network=none and a memory cap. "
        "A non-allowlisted command returned exit 126 and never reached docker run."
    )
    print("docker argv: " + " ".join(docker_runs[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
