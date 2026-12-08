#!/bin/bash
set -e
cd "$(dirname "$0")"
.venv/bin/python manage.py start
if curl -fsS --max-time 2 http://127.0.0.1:8551/_stcore/health >/dev/null 2>&1; then
  echo 'Olist demo is already running: http://127.0.0.1:8551'
  exit 0
fi
echo 'Open http://127.0.0.1:8551 in your browser. Keep this window open.'
exec .venv/bin/python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8551 --server.headless true
