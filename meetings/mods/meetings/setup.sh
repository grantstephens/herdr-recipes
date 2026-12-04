#!/usr/bin/env bash
# Sets up the meetings mod: a Python environment, the Whisper model, and (with --watch) the
# systemd user service that records Zoom calls by itself.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
data=$HOME/.local/share/herdr-meetings
mkdir -p "$data"

if [ ! -x "$data/venv/bin/python" ]; then
  if command -v uv >/dev/null; then uv venv -q --python 3.12 "$data/venv"; else python3 -m venv "$data/venv"; fi
fi
if command -v uv >/dev/null; then
  uv pip install -q --python "$data/venv/bin/python" faster-whisper==1.2.1
else
  "$data/venv/bin/python" -m pip install -q faster-whisper==1.2.1
fi
# Whisper small.en, in the Hugging Face cache (about 460 MB the first time).
"$data/venv/bin/python" -c 'from faster_whisper import download_model; download_model("small.en")' >/dev/null

if [ "${1:-}" = "--watch" ]; then
  unit=$HOME/.config/systemd/user/herdr-meeting-watch.service
  mkdir -p "$(dirname "$unit")"
  sed "s|@DIR@|$here|" "$here/herdr-meeting-watch.service.in" >"$unit"
  systemctl --user daemon-reload
  systemctl --user enable --now herdr-meeting-watch.service
fi
echo "The meetings mod is ready."
