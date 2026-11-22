#!/bin/sh
# prep.py at background priority (macOS taskpolicy, else nice): frames, dedupe, OCR, screen packets, PD draft.
# Usage: prep.sh [prep.py args...]   e.g. prep.sh --recordings recordings --clone clone &
HERE=$(cd "$(dirname "$0")" && pwd)
PY=${PYTHON:-python3}
if command -v taskpolicy >/dev/null 2>&1; then
  exec taskpolicy -b nice -n 19 "$PY" "$HERE/prep.py" "$@"
fi
exec nice -n 19 "$PY" "$HERE/prep.py" "$@"
