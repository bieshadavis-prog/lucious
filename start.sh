#!/usr/bin/env bash
# LUCIUS v6.0 Merged — one-command start (macOS/Linux)
# Starts the FastAPI backend on :8000 and the React frontend on :5173.
set -e
cd "$(dirname "$0")"

# Backend
cd backend
if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi
.venv/bin/uvicorn server:app --host 0.0.0.0 --port 8000 &
BACKEND_PID=$!
cd ..

# Frontend
cd frontend
if [ ! -d node_modules ]; then
  npm install
fi
trap "kill $BACKEND_PID 2>/dev/null || true" EXIT
echo "Mansa Musa backend:  http://localhost:8000  (health: http://localhost:8000/api/health)"
echo "Mansa Musa app:      http://localhost:5173"
npm run dev
