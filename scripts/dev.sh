#!/usr/bin/env bash
# Start OPA (:8181), the API (:8000), and the Vite dashboard (:5173) together.
# Vite starts only after http://127.0.0.1:8000/health reports "opa": "reachable".
# When this script exits (Ctrl-C included), all three processes are stopped.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

OPA_BIN="${OPA_BIN:-opa}"
PYTHON_BIN="${PYTHON_BIN:-python}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  PYTHON_BIN=python3
fi

for port in 8181 8000 5173; do
  if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
    echo "Port $port is already in use. Stop the process that holds it, then run this script again." >&2
    exit 1
  fi
done

if ! command -v "$OPA_BIN" >/dev/null 2>&1; then
  echo "OPA binary '$OPA_BIN' not found. Install OPA or set OPA_BIN. Nothing was started." >&2
  exit 1
fi

PIDS=()
descendants() {
  local child
  for child in $(pgrep -P "$1" 2>/dev/null); do
    descendants "$child"
    echo "$child"
  done
}

cleanup() {
  trap - EXIT INT TERM
  echo "Stopping OPA, the API, and the dashboard..."
  for pid in "${PIDS[@]:-}"; do
    if [ -n "$pid" ]; then
      # Stop the whole tree (npm -> sh -> vite).
      for child in $(descendants "$pid"); do
        kill -TERM "$child" 2>/dev/null || true
      done
      kill -TERM "$pid" 2>/dev/null || true
    fi
  done
  wait 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT TERM

echo "Starting OPA on :8181"
"$OPA_BIN" run --server --addr 127.0.0.1:8181 policy/ &
OPA_PID=$!
PIDS+=("$OPA_PID")

opa_ok=""
for _ in $(seq 1 50); do
  if ! kill -0 "$OPA_PID" 2>/dev/null; then
    break
  fi
  if curl -fsS "http://127.0.0.1:8181/health" >/dev/null 2>&1; then
    opa_ok=yes
    break
  fi
  sleep 0.2
done
if [ -z "$opa_ok" ]; then
  echo "OPA did not become healthy on :8181. Stopping. The API was not started, so writes stay denied." >&2
  exit 1
fi

echo "Starting the API on :8000"
"$PYTHON_BIN" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 &
API_PID=$!
PIDS+=("$API_PID")

api_ok=""
for _ in $(seq 1 100); do
  if ! kill -0 "$API_PID" 2>/dev/null; then
    break
  fi
  body="$(curl -fsS "http://127.0.0.1:8000/health" 2>/dev/null || true)"
  if printf '%s' "$body" | grep -Eq '"opa":[[:space:]]*"reachable"'; then
    api_ok=yes
    break
  fi
  sleep 0.3
done
if [ -z "$api_ok" ]; then
  echo "The API did not report opa: reachable on :8000/health. Stopping. Vite was not started." >&2
  exit 1
fi

if [ ! -d dashboard/node_modules ]; then
  echo "Installing dashboard dependencies"
  (cd dashboard && npm install) || exit 1
fi

echo "Starting the dashboard on :5173"
(cd dashboard && exec npm run dev -- --host 127.0.0.1 --port 5173 --strictPort) &
WEB_PID=$!
PIDS+=("$WEB_PID")

echo "GuardOps is up: open http://127.0.0.1:5173 and sign in with the demo user. Press Ctrl-C to stop all three."

# Exit if any of the three dies, so a crashed OPA does not leave a half-running desk.
while true; do
  for pid in "$OPA_PID" "$API_PID" "$WEB_PID"; do
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "A GuardOps process (pid $pid) stopped. Shutting down the rest." >&2
      exit 1
    fi
  done
  sleep 1
done
