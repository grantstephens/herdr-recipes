#!/usr/bin/env bash
# Sets up the voice mod: a Python environment, the Whisper model, and the Kokoro voice files.
set -euo pipefail

data=$HOME/.local/share/herdr-voice
mkdir -p "$data/kokoro"

if [ ! -x "$data/venv/bin/python" ]; then
  if command -v uv >/dev/null; then uv venv -q --python 3.12 "$data/venv"; else python3 -m venv "$data/venv"; fi
fi
if command -v uv >/dev/null; then
  uv pip install -q --python "$data/venv/bin/python" faster-whisper==1.2.1 kokoro-onnx==0.6.1
else
  "$data/venv/bin/python" -m pip install -q faster-whisper==1.2.1 kokoro-onnx==0.6.1
fi
# Whisper small.en, in the Hugging Face cache (about 460 MB the first time).
"$data/venv/bin/python" -c 'from faster_whisper import download_model; download_model("small.en")' >/dev/null

# The Kokoro voices (about 350 MB the first time).
base=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
for f in kokoro-v1.0.onnx voices-v1.0.bin; do
  [ -s "$data/kokoro/$f" ] || curl -fsSL -o "$data/kokoro/$f" "$base/$f"
done
echo "The voice mod is ready."
