#!/usr/bin/env bash
# Start the ScrapeGod backend.
set -euo pipefail
cd "$(dirname "$0")/backend"
source venv/bin/activate
echo "→ Backend starting on http://localhost:8000"
python run.py
