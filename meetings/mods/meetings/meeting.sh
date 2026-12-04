#!/usr/bin/env bash
# Runs meeting.py with the Python environment that setup.sh made.
py=$HOME/.local/share/herdr-meetings/venv/bin/python
here=$(dirname "$(readlink -f "$0")")
[ -x "$py" ] || { echo "Run $here/setup.sh first." >&2; exit 1; }
exec "$py" "$here/meeting.py" "$@"
