#!/bin/bash
# ------------------------------------------------------------------
#  BBF NGO Accounts — one-command start (macOS / Linux)
#  First run: creates a virtual environment, installs Django,
#  builds the database, loads the chart of accounts + demo data.
#  Next runs: just starts the server.
# ------------------------------------------------------------------
set -e
cd "$(dirname "$0")"
PORT="${PORT:-8000}"

c_ok(){ printf "\033[32m✔\033[0m %s\n" "$1"; }
c_info(){ printf "\033[33m➜\033[0m %s\n" "$1"; }

PY=""
for cand in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$cand" >/dev/null 2>&1; then PY="$cand"; break; fi
done
if [ -z "$PY" ]; then
  echo "Python 3 was not found. Install it from https://www.python.org/downloads/ (or run: xcode-select --install) and run this again."
  exit 1
fi
PYV=$("$PY" -c 'import sys;print(f"{sys.version_info[0]}.{sys.version_info[1]}")')
c_info "Using $PY (Python $PYV)"

if [ ! -d ".venv" ]; then
  c_info "Creating virtual environment (first run only)…"
  "$PY" -m venv .venv
fi
source .venv/bin/activate

if [ ! -f ".venv/.installed" ]; then
  c_info "Installing requirements (first run only, needs internet)…"
  python -m pip install --upgrade pip -q
  if python -c 'import sys;sys.exit(0 if sys.version_info>=(3,10) else 1)'; then
    pip install -q "Django>=5.1,<6" "openpyxl>=3.1"
  else
    pip install -q "Django>=4.2,<5" "openpyxl>=3.1"
  fi
  touch .venv/.installed
  c_ok "Requirements installed"
fi

python manage.py migrate --noinput -v0
if [ ! -f ".venv/.seeded" ]; then
  if [ "$1" == "--no-demo" ]; then
    python manage.py setup_ngo --no-demo
  else
    python manage.py setup_ngo
  fi
  touch .venv/.seeded
fi

# Free the port if an old copy is still running
if command -v lsof >/dev/null 2>&1; then
  OLD=$(lsof -ti tcp:$PORT 2>/dev/null || true)
  [ -n "$OLD" ] && kill $OLD 2>/dev/null || true
fi

echo ""
c_ok "BBF NGO Accounts is running →  http://127.0.0.1:$PORT"
echo "   Login:  admin / admin123   (change it after first login)"
echo "   Demo users: accountant/accountant123 · dataentry/entry123 · hr/hr12345 · auditor/audit123"
echo "   Stop the server with Ctrl + C"
echo ""
( sleep 2; (command -v open >/dev/null && open "http://127.0.0.1:$PORT") || (command -v xdg-open >/dev/null && xdg-open "http://127.0.0.1:$PORT") ) >/dev/null 2>&1 &
python manage.py runserver 127.0.0.1:$PORT
