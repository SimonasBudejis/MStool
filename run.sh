#!/bin/sh
# Linux. First run installs everything into .venv.
cd "$(dirname "$0")" || exit 1
if [ ! -f .venv/.ready ]; then
  python3 -m venv .venv &&
  .venv/bin/pip install -q -r requirements.txt &&
  .venv/bin/playwright install chromium &&
  touch .venv/.ready || exit 1
fi
exec .venv/bin/python -m mstool "$@"
