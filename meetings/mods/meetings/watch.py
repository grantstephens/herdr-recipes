#!/usr/bin/env python3
"""Starts the meeting recorder when a Zoom call starts, and stops it when the call ends.

A running Zoom app is not a call. While Zoom sits idle, it has no audio streams. During a
call it opens a microphone stream and a playback stream. So the watcher asks PipeWire every
2 s for audio streams of the zoom program in the "running" state. It runs as the systemd
user service herdr-meeting-watch.

Usage:
  watch.py          watch until stopped
  watch.py --check  print the Zoom audio streams that PipeWire reports now
"""

import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser("~")
STATE_DIR = os.path.join(os.environ.get("XDG_STATE_HOME", os.path.join(HOME, ".local", "state")), "herdr-meetings")
STATE = os.path.join(STATE_DIR, "state.json")  # written by meeting.py
STOP = os.path.join(STATE_DIR, "stop")  # meeting.py stops when this file exists
SPLIT = os.path.join(STATE_DIR, "split")  # meeting.py starts a new meeting at the time in this file
WATCH = os.path.join(STATE_DIR, "watch.json")  # for the panel
HC = shutil.which("hc") or os.path.join(HOME, ".local", "bin", "hc")
LAUNCHER = os.path.join(HERE, "meeting.sh")
POLL = 2
LIVE = ("recording", "finishing", "writing")

# settings.json in this folder overrides these. The file is read again on every poll.
DEFAULTS = {
    "auto_zoom": True,  # record every Zoom call
    "zoom_start_after": 5,  # seconds of Zoom audio before the recording starts, so a chime does not start it
    "zoom_end_after": 90,  # seconds without Zoom audio before the recording stops
    # Seconds without Zoom audio that, when Zoom audio comes back, mean the next call began
    # (back-to-back calls): the recording goes on, and the call before it gets its own notes.
    "zoom_split_after": 5,
}


def settings():
    cfg = dict(DEFAULTS)
    try:
        with open(os.path.join(HERE, "settings.json"), encoding="utf-8") as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


def zoom_streams():
    """The audio streams of the zoom program: [{"state", "class", "name"}]."""
    try:
        out = subprocess.run(["pw-dump"], capture_output=True, text=True, timeout=10)
        objects = json.loads(out.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    found = []
    for o in objects:
        info = o.get("info") or {}
        props = info.get("props") or {}
        if o.get("type") != "PipeWire:Interface:Node" or not str(props.get("media.class", "")).startswith("Stream/"):
            continue
        who = f"{props.get('application.process.binary', '')} {props.get('application.name', '')}".lower()
        if "zoom" in who:
            found.append({"state": info.get("state"), "class": props["media.class"], "name": props.get("application.name")})
    return found


def read_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def notify(title, body):
    subprocess.run(["notify-send", "--app-name=Herdr meetings", "--icon=audio-input-microphone", title, body],
                   capture_output=True, check=False)


def stop_voice_mode():
    # Voice mode would send what you say in the call to the agent.
    subprocess.run([HC, "kill", "voice"], capture_output=True, check=False)


def start_recording():
    stop_voice_mode()
    if os.path.exists(STOP):
        os.remove(STOP)
    out = subprocess.run([HC, "run", "--bg", "--rm", "--no-parent", "--name", "meeting", "--cwd", HOME, "--", LAUNCHER, "run"],
                         capture_output=True, text=True, timeout=30)
    return out.returncode == 0, (out.stderr or out.stdout).strip()


def announce(state):
    if state["phase"] == "error":
        notify("The meeting recorder failed", state.get("error") or "Unknown error.")
    elif state.get("notes"):
        with open(state["notes"], encoding="utf-8") as f:
            title = f.readline().lstrip("# ").strip()
        notify("Meeting notes saved", f"{title}\n{state['notes']}")
    else:
        notify("No speech was heard", "No notes were written.")


def write_watch(zoom, cfg):
    tmp = WATCH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"beat": time.time(), "zoom": zoom, "auto": cfg["auto_zoom"]}, f)
    os.replace(tmp, WATCH)


def watch():
    os.makedirs(STATE_DIR, exist_ok=True)
    on_since, off_since = None, time.time()  # when Zoom audio began to run, and when it stopped
    armed = True  # false from the start of a recording until its call ends, so one call starts one recording
    mine = None  # when this watcher started the recording that runs now
    while True:
        cfg = settings()
        zoom = any(s["state"] == "running" for s in zoom_streams())
        now = time.time()
        back_after = now - off_since if zoom and off_since is not None else None  # Zoom audio is back after this gap
        if not zoom and on_since is not None:
            print("Zoom audio stopped", flush=True)
        if back_after is not None:
            print(f"Zoom audio came back after {back_after:.0f} s", flush=True)
        gap_start = off_since
        on_since, off_since = (on_since or now, None) if zoom else (None, off_since or now)
        state = read_state()
        live = bool(state) and state.get("phase") in LIVE and now - state.get("beat", 0) < 5

        if cfg["auto_zoom"]:
            if zoom and armed and not live and now - on_since >= cfg["zoom_start_after"]:
                armed = False
                ok, error = start_recording()
                if ok:
                    mine = now
                    notify("Recording the Zoom call", "Click Stop in the Meetings panel of Herdr to end it early.")
                    print("Zoom call started: recording", flush=True)
                else:
                    notify("Could not start the meeting recorder", error)
                    print(f"Could not start the recorder: {error}", file=sys.stderr, flush=True)
            # Zoom has no audio streams between calls, so a short gap during a recording is the
            # change from one call to the next.
            if back_after is not None and back_after >= cfg["zoom_split_after"] and live and state["phase"] == "recording":
                with open(SPLIT, "w", encoding="utf-8") as f:
                    f.write(str(gap_start))
                notify("A new Zoom call", "The recording goes on. The call before it gets its own notes.")
                print(f"New Zoom call after a {back_after:.0f} s gap: new meeting in the recording", flush=True)
            if not zoom and off_since is not None and now - off_since >= cfg["zoom_end_after"]:
                armed = True
                if mine and live and state["phase"] == "recording" and state.get("started", 0) >= mine:
                    open(STOP, "w").close()
                    notify("The Zoom call ended", "Writing the notes.")
                    print("Zoom call ended: stopping the recording", flush=True)
        if mine and state and state.get("started", 0) >= mine and state.get("phase") in ("done", "error"):
            announce(state)
            mine = None
        write_watch(zoom, cfg)
        time.sleep(POLL)


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        streams = zoom_streams()
        for s in streams:
            print(s)
        print("In a Zoom call:", any(s["state"] == "running" for s in streams))
    elif len(sys.argv) == 1:
        watch()
    else:
        sys.exit("usage: watch.py [--check]")
