#!/usr/bin/env python3
"""Meeting recorder for the meetings Herdr mod.

It records two audio streams: the microphone ("me") and whatever the speakers play ("them",
the other people on a call such as Zoom). Silero VAD cuts each stream into sentences, and
Whisper writes them down while the meeting runs. When the person stops the recording, one
omp call writes the notes. The notes go to the meetings folder as a markdown file, and the
full transcript goes next to it in transcripts/. It needs only this folder, omp, and the
Python environment that setup.sh makes.

Usage:
  meeting.py run [title]      record until the stop file appears (the panel's Stop button)
  meeting.py notes <folder>   write the notes again from the saved transcript of one meeting
"""

import datetime
import difflib
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

import numpy as np
import onnxruntime
import faster_whisper
from faster_whisper import WhisperModel

HERE = os.path.dirname(os.path.abspath(__file__))

HOME = os.path.expanduser("~")
STATE_DIR = os.path.join(os.environ.get("XDG_STATE_HOME", os.path.join(HOME, ".local", "state")), "herdr-meetings")
STATE = os.path.join(STATE_DIR, "state.json")
STOP = os.path.join(STATE_DIR, "stop")  # the panel's Stop button creates it
DATA = os.path.join(HOME, ".local", "share", "herdr-meetings", "recordings")  # raw audio and transcript of each meeting
OMP = shutil.which("omp") or os.path.join(HOME, ".local", "bin", "omp")

# settings.json in this folder overrides these.
DEFAULTS = {
    "folder": "~/meetings",  # where the notes go
    "me": "Me",  # how the notes name the person who records
    "notes_model": "",  # empty: the default model of omp
    "notes_thinking": "low",
    "keep_audio_days": 7,  # the transcript stays, the audio files go
}

START_FRAMES, END_FRAMES, PREROLL = 3, 28, 10  # 96 ms of speech starts a sentence, 0.9 s of silence ends it
MIN_SEGMENT, MAX_SEGMENT = 0.4, 25.0  # Whisper reads 30 s at most
NOT_SPEECH = {"", "you", "thanks for watching"}  # what Whisper writes for noise

RATE, FRAME, CONTEXT = 16000, 512, 64  # Silero VAD takes 512-sample frames plus 64 samples of context


class Vad:
    """Silero voice activity detection, with the model that faster-whisper ships."""

    def __init__(self):
        path = os.path.join(os.path.dirname(faster_whisper.__file__), "assets", "silero_vad_v6.onnx")
        opts = onnxruntime.SessionOptions()
        opts.inter_op_num_threads = opts.intra_op_num_threads = 1
        opts.log_severity_level = 4
        self.session = onnxruntime.InferenceSession(path, providers=["CPUExecutionProvider"], sess_options=opts)
        self.reset()

    def reset(self):
        self.h = np.zeros((1, 1, 128), dtype=np.float32)
        self.c = np.zeros((1, 1, 128), dtype=np.float32)
        self.context = np.zeros(CONTEXT, dtype=np.float32)

    def __call__(self, frame):
        batch = np.concatenate([self.context, frame])[None, :]
        self.context = frame[-CONTEXT:]
        prob, self.h, self.c = self.session.run(None, {"input": batch, "h": self.h, "c": self.c})
        return float(np.asarray(prob).reshape(-1)[0])


SYSTEM = (
    "You write meeting notes from a machine transcript. Speech recognition made errors in it. "
    "Correct a word only when the context makes the right word clear. "
    "Never invent a fact, a name, a date or a decision. When something is unclear, say that it is unclear."
)
PROMPT = """Write the notes of the meeting in the attached transcript, in Markdown. \
"{me}" is the person who recorded the meeting. "Them" is everyone else on the call, and the \
transcript does not say which of them speaks. Use exactly this structure:

# <A title of 3 to 8 words>

## What happened
<1 to 3 short paragraphs that tell the meeting in order: what it was about, what was discussed, and how it ended.>

## Notes
<Bullet points under bold topic labels. Keep the facts, numbers, names and reasons.>

## Decisions
<Bullet list, or "None.">

## Action items
<Bullet list. Start each item with the owner in bold: **{me}**, **Them**, or a name if the transcript gives one. Write "None." if there are none.>

## Open questions
<Bullet list, or "None.">

Do not write a section about who spoke. Write only the Markdown.

Transcript: @{path}"""


def settings():
    cfg = dict(DEFAULTS)
    try:
        with open(os.path.join(HERE, "settings.json"), encoding="utf-8") as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    cfg["folder"] = os.path.expanduser(cfg["folder"])
    return cfg


def hms(seconds):
    s = int(seconds)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "meeting"


def words(text):
    return re.findall(r"[a-z0-9']+", text.lower())


def coverage(a, b):
    """The share of the words of a that also appear, in order, in b."""
    a, b = words(a), words(b)
    if not a:
        return 0.0
    blocks = difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()
    return sum(block.size for block in blocks) / len(a)


def drop_echo(segments):
    """Without headphones the mic hears the speakers, so a sentence of "them" also appears as "me".
    A "me" sentence that repeats what "them" said at the same time is that echo."""
    them = [s for s in segments if s["who"] == "them"]
    kept = []
    for s in segments:
        if s["who"] == "me":
            near = [t["text"] for t in them if t["start"] - 1 < s["end"] and t["end"] + 1 > s["start"]]
            if near and coverage(s["text"], " ".join(near)) >= 0.6:
                continue
        kept.append(s)
    return kept


def turns(segments):
    """Joins the sentences of one speaker that follow each other closely, up to 30 s per turn."""
    out = []
    for s in segments:
        last = out[-1] if out else None
        if last and last["who"] == s["who"] and s["start"] - last["end"] < 2.5 and s["end"] - last["start"] < 30:
            out[-1] = {**last, "end": s["end"], "text": last["text"] + " " + s["text"]}
        else:
            out.append(dict(s))
    return out


def omp_notes(cfg, transcript):
    prompt = PROMPT.format(me=cfg["me"], path=transcript)
    cmd = [OMP, "-p", "--no-session", "--no-tools", "--no-skills", "--no-rules", "--no-extensions",
           "--thinking", cfg["notes_thinking"], "--system-prompt", SYSTEM]
    if cfg["notes_model"]:
        cmd += ["--model", cfg["notes_model"]]
    out = subprocess.run(cmd + [prompt], capture_output=True, text=True, timeout=900, cwd=HOME)
    text = re.sub(r"^```(?:markdown)?\n|\n```\s*$", "", out.stdout.strip())
    if out.returncode != 0 or not text:
        raise RuntimeError((out.stderr or "omp wrote nothing").strip()[-300:])
    return text


def build(meeting_dir):
    """Writes the notes and the transcript of one recorded meeting. Returns the path of the notes,
    or None when nobody said anything."""
    cfg = settings()
    with open(os.path.join(meeting_dir, "meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    with open(os.path.join(meeting_dir, "transcript.jsonl"), encoding="utf-8") as f:
        segments = [json.loads(line) for line in f if line.strip()]
    segments = turns(drop_echo(sorted(segments, key=lambda s: s["start"])))
    names = {"me": cfg["me"], "them": "Them"}
    lines = [(f"[{hms(t['start'])}]", names[t["who"]], t["text"]) for t in segments]
    if not lines:
        return None
    plain = os.path.join(meeting_dir, "transcript.txt")
    with open(plain, "w", encoding="utf-8") as f:
        f.write("\n".join(f"{when} {who}: {text}" for when, who, text in lines) + "\n")

    notes, error = None, None
    try:
        notes = omp_notes(cfg, plain)
    except Exception as e:
        error = str(e)
    title, body = None, f"Notes could not be written: {error}. The transcript is complete.\n"
    if notes:
        first, _, rest = notes.partition("\n")
        title, body = (first[2:].strip(), rest.strip()) if first.startswith("# ") else (None, notes)
    title = meta.get("title") or title or "Meeting"

    started = datetime.datetime.fromtimestamp(meta["started"])
    duration = meta.get("duration") or (segments[-1]["end"] if segments else 0)
    os.makedirs(os.path.join(cfg["folder"], "transcripts"), exist_ok=True)
    stem, n = f"{started:%Y-%m-%d-%H%M}-{slug(title)}", 1
    while os.path.exists(os.path.join(cfg["folder"], f"{stem}.md")):
        n += 1
        stem = f"{started:%Y-%m-%d-%H%M}-{slug(title)}-{n}"
    with open(os.path.join(cfg["folder"], "transcripts", f"{stem}.md"), "w", encoding="utf-8") as f:
        f.write(f"# Transcript: {title}\n\n" + "\n\n".join(f"**{when} {who}:** {text}" for when, who, text in lines) + "\n")
    path = os.path.join(cfg["folder"], f"{stem}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"# {title}\n\n- **Date:** {started:%A %-d %B %Y, %H:%M}\n- **Length:** {round(duration / 60)} min\n"
                f"- **Transcript:** [transcripts/{stem}.md](transcripts/{stem}.md)\n\n{body}\n")
    return path


def forget_old_audio(cfg):
    """Deletes the audio of meetings older than keep_audio_days. Their transcripts stay."""
    if not os.path.isdir(DATA):
        return
    cutoff = time.time() - cfg["keep_audio_days"] * 86400
    for name in os.listdir(DATA):
        folder = os.path.join(DATA, name)
        if os.path.isdir(folder) and os.path.getmtime(folder) < cutoff:
            for audio in ("me.pcm", "them.pcm"):
                if os.path.exists(os.path.join(folder, audio)):
                    os.remove(os.path.join(folder, audio))


class Meeting:
    def __init__(self, title):
        self.cfg = settings()
        self.title = title
        self.started = time.time()
        self.dir = os.path.join(DATA, datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
        self.lock = threading.Lock()
        self.jobs = queue.Queue()
        self.segments = []
        self.words = 0
        self.procs = []
        self.busy = False
        self.level = {"me": 0.0, "them": 0.0}
        self.stopping = threading.Event()
        self.captured = threading.Event()
        self.exit = threading.Event()
        self.state = {"phase": "recording", "title": title, "started": self.started, "elapsed": 0.0, "levels": self.level,
                      "segments": 0, "words": 0, "pending": 0, "tail": [], "dir": self.dir, "notes": None,
                      "error": None, "warning": None, "pid": os.getpid()}

    # The panel reads this file. A `beat` older than 5 s means the recorder is gone.
    def write(self):
        with self.lock:
            now = time.time()
            self.state.update(beat=now, pending=self.jobs.qsize() + (1 if self.busy else 0))
            if self.state["phase"] == "recording":
                self.state["elapsed"] = now - self.started
            data = json.dumps(self.state)
        tmp = STATE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(data)
        os.replace(tmp, STATE)

    def heartbeat(self):
        while not self.exit.is_set():
            self.write()
            time.sleep(0.5)

    def warn(self, text):
        with self.lock:
            self.state["warning"] = text

    def cut(self, who, start, frames, quiet):
        audio = np.concatenate(frames[: len(frames) - max(0, quiet - 6)])
        if len(audio) / RATE >= MIN_SEGMENT:
            self.jobs.put((who, start, audio))

    # One stream: pw-record gives raw 16 kHz mono, which is also kept on disk.
    def capture(self, who, props):
        cmd = ["pw-record", "--rate", str(RATE), "--channels", "1", "--format", "s16", "--latency", "100ms"]
        if props:
            cmd += ["-P", props]
        proc = subprocess.Popen(cmd + ["-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.procs.append(proc)
        vad, n, offset = Vad(), 0, 0.0
        recent, speech, voiced, quiet, begin = [], [], 0, 0, 0
        with open(os.path.join(self.dir, f"{who}.pcm"), "wb") as raw_file:
            while True:
                raw = proc.stdout.read(FRAME * 2)
                if len(raw) < FRAME * 2:
                    break
                if n == 0:
                    offset = time.time() - self.started
                n += 1
                raw_file.write(raw)
                frame = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768
                self.level[who] = min(1.0, float(np.sqrt(np.mean(frame ** 2))) * 8)
                prob = vad(frame)
                if not speech:
                    recent = (recent + [frame])[-PREROLL:]
                    voiced = voiced + 1 if prob >= 0.5 else 0
                    if voiced >= START_FRAMES:
                        speech, quiet, begin = list(recent), 0, n - len(recent)
                    continue
                speech.append(frame)
                quiet = quiet + 1 if prob < 0.35 else 0
                if quiet >= END_FRAMES or len(speech) * FRAME / RATE >= MAX_SEGMENT:
                    self.cut(who, offset + begin * FRAME / RATE, speech, quiet)
                    recent, speech, voiced, quiet = [], [], 0, 0
                    vad.reset()
        if speech:
            self.cut(who, offset + begin * FRAME / RATE, speech, quiet)
        if not self.stopping.is_set():
            self.warn(f"The {who} recording stopped.")

    def transcribe_loop(self):
        try:
            model = WhisperModel("small.en", device="cpu", compute_type="int8", cpu_threads=6)
        except Exception as e:
            self.warn(f"Whisper did not load: {e}. The audio is saved in {self.dir}.")
            return
        with open(os.path.join(self.dir, "transcript.jsonl"), "a", encoding="utf-8") as out:
            while True:
                try:
                    who, start, audio = self.jobs.get(timeout=0.5)
                except queue.Empty:
                    if self.captured.is_set():
                        return
                    continue
                self.busy = True
                try:
                    found, _ = model.transcribe(audio, language="en", beam_size=1, condition_on_previous_text=False,
                                                without_timestamps=True)
                    text = " ".join(s.text.strip() for s in found if not (s.no_speech_prob > 0.6 and s.avg_logprob < -1)).strip()
                    if re.sub(r"[^a-z ]", "", text.lower()).strip() in NOT_SPEECH:
                        continue
                    segment = {"who": who, "start": round(start, 2), "end": round(start + len(audio) / RATE, 2), "text": text}
                    out.write(json.dumps(segment) + "\n")
                    out.flush()
                    with self.lock:
                        self.segments.append(segment)
                        self.words += len(text.split())
                        recent = drop_echo(self.segments[-12:])[-6:]
                        self.state.update(segments=len(self.segments), words=self.words,
                                          tail=[{"who": s["who"], "start": s["start"], "text": s["text"]} for s in recent])
                except Exception as e:
                    self.warn(f"One sentence was not written down: {e}")
                finally:
                    self.busy = False

    def run(self):
        os.makedirs(STATE_DIR, exist_ok=True)
        os.makedirs(self.dir)
        if os.path.exists(STOP):
            os.remove(STOP)
        with open(os.path.join(self.dir, "meta.json"), "w", encoding="utf-8") as f:
            json.dump({"title": self.title, "started": self.started}, f)
        forget_old_audio(self.cfg)
        threading.Thread(target=self.heartbeat, daemon=True).start()
        captures = [threading.Thread(target=self.capture, args=("me", None), daemon=True),
                    threading.Thread(target=self.capture, args=("them", "{ stream.capture.sink=true }"), daemon=True)]
        worker = threading.Thread(target=self.transcribe_loop, daemon=True)
        for t in (*captures, worker):
            t.start()
        while not self.stopping.is_set():
            if os.path.exists(STOP):
                self.stopping.set()
            time.sleep(0.25)
        duration = time.time() - self.started
        with self.lock:
            self.state.update(phase="finishing", elapsed=duration)
        for proc in self.procs:
            proc.terminate()
        for t in captures:
            t.join()
        self.captured.set()
        worker.join()
        with open(os.path.join(self.dir, "meta.json"), "w", encoding="utf-8") as f:
            json.dump({"title": self.title, "started": self.started, "duration": duration}, f)
        with self.lock:
            self.state["phase"] = "writing"
        path = build(self.dir)
        with self.lock:
            self.state.update(phase="done", notes=path)
            if path is None:
                self.state["warning"] = "No speech was heard, so no notes were written."
        if os.path.exists(STOP):
            os.remove(STOP)
        self.exit.set()
        self.write()


def main():
    args = sys.argv[1:]
    if args[:1] == ["run"]:
        meeting = Meeting(" ".join(args[1:]).strip())
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(sig, lambda *_: meeting.stopping.set())
        try:
            meeting.run()
        except Exception as e:  # The panel shows the failure. The audio stays on disk.
            with meeting.lock:
                meeting.state.update(phase="error", error=f"{e}. The audio is in {meeting.dir}.")
            meeting.write()
            os._exit(1)
        # CTranslate2 aborts during normal interpreter teardown, so skip it.
        os._exit(0)
    elif args[:1] == ["notes"] and len(args) == 2:
        print(build(args[1]) or "No speech was heard in this meeting.")
    else:
        sys.exit("usage: meeting.py run [title] | meeting.py notes <meeting folder>")


if __name__ == "__main__":
    main()
