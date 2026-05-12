#!/usr/bin/env bash
#
# One-command installer for the ScrapeGod Python backend.
#
# Usage (teammate runs this once after unzipping the bundle):
#     ./install-backend.sh
#
# What it does:
#   1. Verifies Python 3.11+ is installed
#   2. Unzips scrapegod-backend-*.zip if not already unzipped
#   3. Creates a Python virtual environment
#   4. Installs all Python dependencies
#   5. Creates a .env from .env.example (Ollama-only by default)
#   6. Checks if Ollama is installed; warns if not
#   7. Pulls the recommended LLM model via Ollama (if installed)
#   8. Tells the user how to start the server
#
# After this script: just `./start-backend.sh` (also generated below) to run.
#
set -euo pipefail

cd "$(dirname "$0")"

GREEN='\033[0;32m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; NC='\033[0m'
ok()   { echo -e "${GREEN}✓${NC} $*"; }
warn() { echo -e "${YELLOW}⚠${NC} $*"; }
err()  { echo -e "${RED}✗${NC} $*"; }
step() { echo; echo -e "→ $*"; }

echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  ScrapeGod Backend Installer"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# ─── 1. Python check ─────────────────────────────────────────────────────
step "Checking Python…"
if ! command -v python3 >/dev/null 2>&1; then
  err "Python 3 not found. Install Python 3.11+ from https://python.org/downloads/"
  exit 1
fi
PY_VER=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
PY_MAJOR=$(python3 -c 'import sys; print(sys.version_info.major)')
PY_MINOR=$(python3 -c 'import sys; print(sys.version_info.minor)')
if [ "$PY_MAJOR" -lt 3 ] || { [ "$PY_MAJOR" -eq 3 ] && [ "$PY_MINOR" -lt 11 ]; }; then
  err "Python $PY_VER too old. Need 3.11+. Install from https://python.org/downloads/"
  exit 1
fi
ok "Python $PY_VER"

# ─── 2. Unzip backend if needed ──────────────────────────────────────────
step "Unzipping backend…"
if [ ! -d "backend" ]; then
  BACKEND_ZIP=$(ls scrapegod-backend-*.zip 2>/dev/null | head -1 || true)
  if [ -z "$BACKEND_ZIP" ]; then
    err "No scrapegod-backend-*.zip found in this folder."
    exit 1
  fi
  unzip -q "$BACKEND_ZIP"
  ok "Unzipped $BACKEND_ZIP"
else
  ok "backend/ already exists, skipping unzip"
fi

cd backend

# ─── 3. Virtual environment ──────────────────────────────────────────────
step "Creating virtual environment…"
if [ ! -d "venv" ]; then
  python3 -m venv venv
  ok "Created venv/"
else
  ok "venv/ already exists, skipping"
fi

# Activate venv for the rest of this script
# shellcheck source=/dev/null
source venv/bin/activate

# ─── 4. Install dependencies ─────────────────────────────────────────────
step "Installing Python dependencies (this takes ~30 seconds)…"
pip install --quiet --upgrade pip
pip install --quiet -r requirements.txt
ok "Dependencies installed"

# ─── 5. .env setup ────────────────────────────────────────────────────────
step "Configuring .env…"
if [ ! -f ".env" ]; then
  cp .env.example .env
  ok "Created .env from .env.example (Ollama-only mode)"
else
  ok ".env already exists, leaving unchanged"
fi

# ─── 6. Ollama check ──────────────────────────────────────────────────────
step "Checking Ollama (local LLM)…"
if command -v ollama >/dev/null 2>&1; then
  ok "Ollama is installed ($(ollama --version | head -1))"

  step "Pulling LLM model (qwen2.5-coder:3b, ~2 GB — one time)…"
  if ollama list 2>/dev/null | grep -q "qwen2.5-coder:3b"; then
    ok "Model already pulled"
  else
    ollama pull qwen2.5-coder:3b
    ok "Model ready"
  fi
else
  warn "Ollama not installed."
  echo "       Install it from: https://ollama.ai/download"
  echo "       Then run:        ollama pull qwen2.5-coder:3b"
  echo
  echo "       (Or skip this step if you have an NVIDIA NIM / DashScope key —"
  echo "        edit backend/.env to add it.)"
fi

# ─── 7. start-backend.sh sibling script ──────────────────────────────────
cd ..
cat > start-backend.sh <<'STARTSH'
#!/usr/bin/env bash
# Start the ScrapeGod backend.
set -euo pipefail
cd "$(dirname "$0")/backend"
source venv/bin/activate
echo "→ Backend starting on http://localhost:8000"
python run.py
STARTSH
chmod +x start-backend.sh
ok "Created start-backend.sh"

# ─── Done ────────────────────────────────────────────────────────────────
echo
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  ✅ Backend installed successfully"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo
echo "Next steps:"
echo "  1. Start the backend:    ./start-backend.sh"
echo "  2. Install the Chrome extension (see SETUP.md Part 1)"
echo "  3. Verify it works:      curl http://localhost:8000/api/v1/health"
echo
echo "The backend only needs to be running for the Capture tab."
echo "The Marketplace tab works without the backend."
