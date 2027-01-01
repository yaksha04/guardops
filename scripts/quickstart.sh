#!/usr/bin/env bash
# GuardOps one-command demo start (make demo).
#
# Checks prerequisites with plain-English errors, creates .venv and .env if
# missing, installs dependencies, gets OPA if it is not installed, builds the
# portal, and starts OPA + the API. Open http://127.0.0.1:8000 when it says ready.
# Ctrl-C stops everything. Nothing here needs Docker, sudo, or paid services.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PORT="${GUARDOPS_PORT:-8000}"
OPA_PORT=8181
OPA_VERSION="0.70.0"
VENV="$ROOT/.venv"

say()  { printf '%s\n' "$*"; }
fail() { printf '\nGuardOps could not start: %s\n' "$*" >&2; exit 1; }

say "GuardOps quickstart: checking prerequisites..."

# --- Python 3.11+ -----------------------------------------------------------
PYTHON_BIN=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1; then
    if "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
      PYTHON_BIN="$candidate"
      break
    fi
  fi
done
if [ -z "$PYTHON_BIN" ]; then
  if command -v python3 >/dev/null 2>&1; then
    fail "Python 3.11 or newer is required, but $(python3 --version 2>&1) was found. Install a newer Python from https://www.python.org/downloads/ and run this again."
  fi
  fail "Python 3 was not found. Install Python 3.11 or newer from https://www.python.org/downloads/ and run this again."
fi
say "  Python: $("$PYTHON_BIN" --version 2>&1)"

# --- Node.js (builds the portal) ---------------------------------------------
if ! command -v npm >/dev/null 2>&1; then
  fail "Node.js with npm was not found. The portal needs Node.js 20 or newer. Install it from https://nodejs.org/ and run this again."
fi
NODE_MAJOR="$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0)"
if [ "$NODE_MAJOR" -lt 18 ] 2>/dev/null; then
  fail "Node.js 18 or newer is required (20 recommended), but $(node --version) was found. Update Node.js from https://nodejs.org/."
fi
say "  Node.js: $(node --version)"

# --- Ports --------------------------------------------------------------------
port_busy() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }
if port_busy "$PORT"; then
  fail "Port $PORT is already in use. Stop the program using it, or start GuardOps on another port: GUARDOPS_PORT=8010 make demo"
fi
if port_busy "$OPA_PORT"; then
  fail "Port $OPA_PORT (used by the OPA policy engine) is already in use. Stop the program using it, then run this again."
fi

# --- Python environment -------------------------------------------------------
if [ ! -x "$VENV/bin/python" ]; then
  say "Creating the Python environment in .venv ..."
  "$PYTHON_BIN" -m venv "$VENV" || fail "Could not create .venv. On Debian/Ubuntu install it with: sudo apt-get install python3-venv"
fi
if ! "$VENV/bin/python" -c 'import fastapi, uvicorn, httpx' >/dev/null 2>&1; then
  say "Installing Python dependencies (first run only) ..."
  "$VENV/bin/python" -m pip install -q -r requirements.txt || fail "pip install failed. Check your internet connection and run this again."
fi

# --- Configuration ------------------------------------------------------------
if [ ! -f .env ]; then
  cp .env.example .env
  say "Created .env from .env.example (demo mode, no secrets needed)."
fi

# --- OPA ----------------------------------------------------------------------
OPA_BIN="${OPA_BIN:-}"
if [ -z "$OPA_BIN" ]; then
  if command -v opa >/dev/null 2>&1; then
    OPA_BIN="$(command -v opa)"
  elif [ -x "$ROOT/.tools/opa" ]; then
    OPA_BIN="$ROOT/.tools/opa"
  else
    OS="$(uname -s)"; ARCH="$(uname -m)"
    case "$OS/$ARCH" in
      Linux/x86_64)  OPA_FILE="opa_linux_amd64_static" ;;
      Linux/aarch64|Linux/arm64) OPA_FILE="opa_linux_arm64_static" ;;
      Darwin/x86_64) OPA_FILE="opa_darwin_amd64" ;;
      Darwin/arm64)  OPA_FILE="opa_darwin_arm64" ;;
      *) OPA_FILE="" ;;
    esac
    if [ -z "$OPA_FILE" ]; then
      fail "OPA is not installed and there is no automatic download for $OS/$ARCH. Install OPA $OPA_VERSION from https://www.openpolicyagent.org/docs/latest/#running-opa and run this again."
    fi
    command -v curl >/dev/null 2>&1 || fail "OPA is not installed and curl is missing, so it cannot be downloaded. Install curl or OPA $OPA_VERSION."
    say "Downloading OPA $OPA_VERSION into .tools/ (no sudo needed) ..."
    mkdir -p "$ROOT/.tools"
    curl -fsSL -o "$ROOT/.tools/opa" "https://openpolicyagent.org/downloads/v${OPA_VERSION}/${OPA_FILE}" \
      || fail "Could not download OPA. Check your internet connection, or install OPA manually."
    chmod +x "$ROOT/.tools/opa"
    OPA_BIN="$ROOT/.tools/opa"
  fi
fi
say "  OPA: $("$OPA_BIN" version 2>/dev/null | head -1)"

# --- Portal build -------------------------------------------------------------
if [ ! -d dashboard/node_modules ]; then
  say "Installing portal dependencies (first run only) ..."
  (cd dashboard && npm install --no-fund --no-audit >/dev/null) || fail "npm install failed in dashboard/. Check your internet connection."
fi
if [ ! -f dashboard/dist/index.html ] || [ -n "$(find dashboard/src -newer dashboard/dist/index.html -print -quit 2>/dev/null)" ]; then
  say "Building the portal ..."
  (cd dashboard && npm run build >/dev/null) || fail "The portal build failed. Run: cd dashboard && npm run build"
fi

# --- Start ---
mkdir -p "$ROOT/.tools"
PIDS=()
cleanup() {
  trap - EXIT INT TERM
  say ""
  say "Stopping GuardOps ..."
  for pid in "${PIDS[@]:-}"; do
    [ -n "$pid" ] && kill -TERM "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT TERM

"$OPA_BIN" run --server --addr "127.0.0.1:$OPA_PORT" policy/ > "$ROOT/.tools/opa-quickstart.log" 2>&1 &
PIDS+=("$!")

"$VENV/bin/python" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" > "$ROOT/.tools/api-quickstart.log" 2>&1 &
API_PID=$!
PIDS+=("$API_PID")

READY=""
for _ in $(seq 1 120); do
  if ! kill -0 "$API_PID" 2>/dev/null; then break; fi
  body="$(curl -fsS "http://127.0.0.1:$PORT/health" 2>/dev/null || true)"
  if printf '%s' "$body" | grep -Eq '"opa":[[:space:]]*"reachable"'; then READY=yes; break; fi
  sleep 0.5
done
if [ -z "$READY" ]; then
  say "--- API log ---" >&2
  tail -20 "$ROOT/.tools/api-quickstart.log" >&2 || true
  fail "GuardOps did not become healthy on port $PORT. The log above usually says why."
fi

say ""
say "GuardOps is ready:  http://127.0.0.1:$PORT"
say ""
say "First steps:"
say "  1. Open the link above. Choose 'New user' to create an account, or 'Existing user'"
say "     to sign in with the demo account (DEMO_USERNAME and DEMO_PASSWORD in your .env)."
say "  2. Go to Incident Triage, pick a sample incident, and run the diagnosis."
say "  3. Check for 'Before: FAIL -> After: PASS', then Approve to see a simulated Draft PR."
say ""
say "Check your setup any time:  make doctor"
say "Connect your own repository: docs/GETTING_STARTED.md"
say "Press Ctrl-C to stop GuardOps."
say ""

while kill -0 "$API_PID" 2>/dev/null; do sleep 1; done
say "The GuardOps API stopped. See .tools/api-quickstart.log" >&2
exit 1
