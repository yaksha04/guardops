#!/bin/sh
# One process tree: OPA in the background, then the API on $PORT.
set -eu
opa run --server --addr 127.0.0.1:8181 /srv/policy >/tmp/opa.log 2>&1 &
python - <<'PY'
import time
import urllib.request

for _ in range(50):
    try:
        urllib.request.urlopen("http://127.0.0.1:8181/health", timeout=0.5)
        break
    except Exception:
        time.sleep(0.2)
else:
    raise SystemExit("OPA did not become healthy")
PY
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
