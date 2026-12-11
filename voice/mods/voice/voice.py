#!/usr/bin/env python3
"""Voice mode for one omp agent, for the voice Herdr mod.

The mic stays open. Silero VAD finds where each utterance starts and ends, Whisper
transcribes it, and `hc send` types it into the agent's terminal. Each final reply in
the agent's omp session is spoken with `omp say`. While voice mode runs, a PipeWire
echo canceller removes that speech from the mic, so the person can talk over the agent
to stop it. Without the canceller the mic is ignored while the agent speaks.

Usage: voice.py <terminal>. The panel reads the state file; `hc kill voice` stops it.
"""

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

HOME = os.path.expanduser("~")
STATE_DIR = os.path.join(os.environ.get("XDG_STATE_HOME", os.path.join(HOME, ".local", "state")), "herdr-voice")
STATE = os.path.join(STATE_DIR, "state.json")
CORE_TERMINALS = os.path.join(os.path.dirname(STATE_DIR), "herdr-core", "default", "terminals.json")
DATA = os.path.join(HOME, ".local", "share", "herdr-voice")
HC = shutil.which("hc") or os.path.join(HOME, ".local", "bin", "hc")
OMP = shutil.which("omp") or os.path.join(HOME, ".local", "bin", "omp")

RATE, FRAME, CONTEXT = 16000, 512, 64  # Silero takes 512-sample frames plus 64 samples of context.
START_FRAMES, PREROLL = 3, 10  # 96 ms of speech starts an utterance. settings.json "pause" ends it.
REJOIN_FRAMES = 8  # 256 ms more speech after the start (about 350 ms in all), not a cough, stops the agent
MIN_SPEECH, MAX_SPEECH = 0.4, 30.0
BARGE_FRAMES, BARGE_PROB = 3, 0.45  # talking over the agent needs 96 ms of speech
MUTE_TAIL = 0.6  # without echo cancel: seconds the mic stays ignored after the speaker stops
EC_CONF = os.path.join(os.path.dirname(os.path.abspath(__file__)), "echo-cancel.conf")
MIC_NODE = "herdr-voice-mic"
SKIP = os.path.join(STATE_DIR, "skip")  # the panel's Skip button creates it
# settings.json in this folder overrides these defaults. It is read again before each reply, so a
# change needs no restart. Kokoro takes speed 0.5-2.0 and voices such as af_heart or bf_emma, or a
# blend such as "bf_emma:0.5+bm_lewis:0.5". Phonon (omp say) clamps speed to 0.8-1.3 and takes
# voices such as harper. "vocabulary" lists words that Whisper often gets wrong, such as tool names.
# "pause" is the seconds of silence that end a message. Talk again within "rejoin" seconds after it
# went, before the agent answers, and the agent stops: the new words go with the old ones.
SETTINGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.json")
DEFAULTS = {"engine": "kokoro", "voice": "", "speed": 1.0, "vocabulary": "", "pause": 2.4, "rejoin": 4.0}
KOKORO = os.path.join(DATA, "kokoro")
REPLY_WAV = os.path.join(STATE_DIR, "reply.wav")
JUNK = {"", "you", "thank you", "thanks for watching", "bye", "okay", "uh", "um"}


def read_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            return {**DEFAULTS, **json.load(f)}
    except (OSError, ValueError):
        return dict(DEFAULTS)


BEEP = os.path.join(STATE_DIR, "beep.wav")


def write_beep():
    """Two short rising tones, played when the agent gets a message."""
    import wave
    rate = 48000
    tones = [np.sin(2 * np.pi * hz * np.arange(int(rate * 0.07)) / rate) for hz in (880, 1320)]
    sound = np.concatenate(tones)
    fade = np.minimum(1, np.minimum(np.arange(len(sound)), np.arange(len(sound))[::-1]) / (rate * 0.008))
    with wave.open(BEEP, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((sound * fade * 0.07 * 32767).astype(np.int16).tobytes())


START_MESSAGE = (
    "Voice mode is on. I talk to you through a microphone and hear your replies through a speaker. "
    "Until I turn voice mode off, answer in 1 to 3 short spoken sentences. Do not use code, tables, "
    "lists, file paths or markdown in replies. Do the work as usual, then say what you did. "
    "Do not use the ask tool. Ask your question in the reply. My messages come from speech to text, "
    "so expect transcription errors."
)
STOP_MESSAGE = "Voice mode is off. Answer in text as usual."


def session_of(terminal):
    try:
        with open(CORE_TERMINALS, encoding="utf-8") as f:
            entry = json.load(f).get("terminals", {})
    except (OSError, ValueError):
        return None
    for t in entry.values():
        if t.get("address") != terminal or t.get("state") != "live":
            continue
        for word in (((t.get("resume") or {}).get("words")) or {}).values():
            argv = (word.get("record") or {}).get("argv") or []
            for i, arg in enumerate(argv):
                if arg.endswith(".jsonl"):
                    return arg.split("=", 1)[-1]
                if arg in ("--resume", "--restore") and i + 1 < len(argv):
                    return argv[i + 1]
    return None


def speakable(text):
    """Turn a markdown reply into sentences a voice can read."""
    text = re.sub(r"```.*?```", " I put some code on screen. ", text, flags=re.S)
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("|"))
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"[`*_#>]+", "", text)
    text = re.sub(r"^\s*[-+]\s+", "", text, flags=re.M)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > 700:
        cut = text.rfind(". ", 0, 700)
        text = text[: cut + 1 if cut > 200 else 700] + " The rest is on screen."
    return text


class Vad:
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


class Voice:
    def __init__(self, terminal):
        self.terminal = terminal
        self.lock = threading.Lock()
        self.state = {"terminal": terminal, "phase": "loading", "level": 0.0, "log": [], "error": None, "pid": os.getpid()}
        self.utterances = queue.Queue()
        self.hearing = self.transcribing = self.speaking = False
        self.waiting = False
        self.mute_until = 0.0
        self.echo_cancel = False
        self.echo = None
        self.barged = False
        self.peak = 0.0
        self.kokoro = None
        self.running = True
        self.started = False
        self.mic = None
        self.say = None
        self.session = None
        self.offset = 0
        self.partial = b""
        self.live = None  # the frames of the utterance in progress, for the live transcript
        self.checked = 0.0
        self.written = 0.0
        self.sent_text = ""
        self.rejoined = False  # the agent was stopped, so the next message goes with the last one
        self.parts = []  # the words of the message so far: a long talk, or one that the person goes on with
        self.ended_at = 0.0  # when the person last stopped talking
        self.continuing = False  # the talk in progress started soon after the last one ended

    # The panel polls this file. `beat` tells it the helper is alive.
    def write(self, force=False):
        now = time.time()
        if not force and now - self.written < 0.2:
            return
        self.written = now
        with self.lock:
            phase = ("error" if self.state["error"] else "off" if self.state["phase"] == "off" else "speaking" if self.speaking
                     else "transcribing" if self.transcribing else "hearing" if self.hearing else "waiting" if self.waiting
                     else "loading" if self.state["phase"] == "loading" else "listening")
            self.state.update(phase=phase, beat=now)
            data = json.dumps(self.state)
        tmp = STATE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(data)
        os.replace(tmp, STATE)

    def log(self, who, text):
        with self.lock:
            self.state["log"] = (self.state["log"] + [{"who": who, "text": text, "at": time.time()}])[-30:]
        self.write(True)

    def send(self, text):
        out = subprocess.run([HC, "send", self.terminal, text], capture_output=True, text=True, timeout=120)
        if out.returncode != 0:
            raise RuntimeError(f"hc send to {self.terminal} failed: {(out.stderr or out.stdout).strip()}")

    # A separate PipeWire client adds the echo-cancelled mic only while voice mode runs.
    def start_echo_cancel(self):
        if not shutil.which("pipewire") or not os.path.exists(EC_CONF):
            return False
        subprocess.run(["pkill", "-f", f"pipewire -c {EC_CONF}"], check=False)
        self.echo = subprocess.Popen(["pipewire", "-c", EC_CONF], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(30):
            nodes = subprocess.run(["pw-cli", "ls", "Node"], capture_output=True, text=True).stdout
            if f'node.name = "{MIC_NODE}"' in nodes:
                return True
            if self.echo.poll() is not None:
                break
            time.sleep(0.2)
        self.echo.terminate()
        self.echo = None
        return False

    # Stops the agent's speech because the person started to talk.
    def barge(self):
        self.barged = True
        if self.say and self.say.poll() is None:
            self.say.terminate()

    # The person goes on with the message that the agent has already: stop the agent before it does
    # much with half of it. The run loop then sends the whole message again.
    def interrupt(self):
        self.rejoined = True
        subprocess.run([HC, "interrupt", self.terminal, "--timeout", "5"], capture_output=True, timeout=30)

    # Puts (audio or None, final) on self.utterances. Only a pause ends a message (final). Whisper
    # takes 30 s at a time, so a longer talk goes in parts, cut at a gap between words.
    def capture(self):
        vad = Vad()
        cmd = ["arecord", "-q", "-f", "S16_LE", "-r", str(RATE), "-c", "1", "-t", "raw"]
        env = dict(os.environ)
        if self.echo_cancel:
            cmd[2:2] = ["-D", "pipewire"]
            env["PIPEWIRE_NODE"] = MIC_NODE
        self.mic = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
        recent, speech, voiced, quiet, said, end_frames = [], [], 0, 0, 0, 50
        talking = chunked = False
        while self.running:
            raw = self.mic.stdout.read(FRAME * 2)
            if len(raw) < FRAME * 2:
                if self.running:
                    with self.lock:
                        self.state["error"] = "The microphone stopped (arecord exited)."
                    self.running = False
                return
            frame = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768
            with self.lock:
                self.state["level"] = min(1.0, float(np.sqrt(np.mean(frame ** 2))) * 8)
            if (self.speaking and not self.echo_cancel) or time.time() < self.mute_until:
                if talking or recent:
                    vad.reset()
                    recent, speech, voiced, quiet, talking, self.hearing = [], [], 0, 0, False, False
                    self.live = None
                continue
            prob = vad(frame)
            if self.speaking:
                self.peak = max(self.peak, prob)
            if not talking:
                recent = (recent + [frame])[-PREROLL:]
                frames, threshold = (BARGE_FRAMES, BARGE_PROB) if self.speaking else (START_FRAMES, 0.5)
                voiced = voiced + 1 if prob >= threshold else 0
                if voiced >= frames:
                    speech, quiet, said, talking, chunked, self.hearing = list(recent), 0, 0, True, False, True
                    self.live = speech
                    prefs = read_settings()
                    end_frames = max(10, round(float(prefs["pause"]) * RATE / FRAME))
                    # Talk that starts soon after the last message ended goes on with it.
                    self.continuing = time.time() - self.ended_at < float(prefs["rejoin"])
                    if self.speaking:
                        self.barge()
                continue
            speech.append(frame)
            quiet = quiet + 1 if prob < 0.35 else 0
            said += prob >= 0.5
            # The agent has the last message already: stop it once this is clearly speech.
            if self.continuing and said == REJOIN_FRAMES and self.waiting and not self.speaking:
                threading.Thread(target=self.interrupt, daemon=True).start()
            seconds = len(speech) * FRAME / RATE
            if quiet >= end_frames:
                kept = speech[: max(0, len(speech) - max(0, quiet - 8))]
                audio = np.concatenate(kept) if kept else None
                real = audio is not None and len(audio) / RATE >= MIN_SPEECH
                # A message that waits for this one needs its end, even after a short sound.
                if real or chunked or self.continuing:
                    self.utterances.put((audio if real or chunked else None, True))
                if real or chunked:
                    self.ended_at = time.time()
                recent, speech, voiced, quiet, talking, self.hearing = [], [], 0, 0, False, False
                self.live = None
                vad.reset()
            elif seconds >= MAX_SPEECH or (seconds >= MAX_SPEECH - 5 and prob < 0.35):
                self.utterances.put((np.concatenate(speech), False))
                speech, chunked = [], True
                self.live = speech

    def transcribe(self, model, audio):
        self.transcribing = True
        self.write(True)
        try:
            segments, _ = model.transcribe(audio, language="en", beam_size=1, condition_on_previous_text=False,
                                           without_timestamps=True, initial_prompt=read_settings()["vocabulary"] or None)
            kept = [s.text.strip() for s in segments if not (s.no_speech_prob > 0.6 and s.avg_logprob < -1)]
        finally:
            self.transcribing = False
        text = " ".join(kept).strip()
        if re.sub(r"[^a-z ]", "", text.lower()).strip() in JUNK and len(audio) / RATE < 1.5:
            return ""
        return text

    # Writes the words of the utterance in progress for the panel, about every 0.7 s. It runs
    # on the second Whisper worker, so the final transcription does not wait for it.
    def live_transcribe(self, model):
        while self.running:
            time.sleep(0.7)
            frames = self.live
            if not frames or len(frames) * FRAME / RATE < 0.6:
                continue
            segments, _ = model.transcribe(np.concatenate(frames[:]), language="en", beam_size=1,
                                           condition_on_previous_text=False, without_timestamps=True,
                                           initial_prompt=read_settings()["vocabulary"] or None)
            text = " ".join(s.text.strip() for s in segments).strip()
            if self.live is frames:
                with self.lock:
                    self.state["partial"] = " ".join(self.parts + [text])
                self.write(True)

    # Reads the agent's omp session from where it was when voice mode began, and returns
    # the text of each final reply. omp writes one JSON line per entry.
    def replies(self):
        now = time.time()
        if now - self.checked >= 5:
            self.checked = now
            path = session_of(self.terminal)
            if path and path != self.session:
                self.session, self.partial = path, b""
                self.offset = os.path.getsize(path) if os.path.exists(path) else 0
        if not self.session:
            return []
        try:
            with open(self.session, "rb") as f:
                f.seek(self.offset)
                data = f.read()
        except OSError:
            return []
        self.offset += len(data)
        *lines, self.partial = (self.partial + data).split(b"\n")
        found = []
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            msg = entry.get("message") or {}
            if entry.get("type") != "message" or msg.get("role") != "assistant" or msg.get("stopReason") != "stop":
                continue
            text = "\n".join(c.get("text", "") for c in msg.get("content") or [] if c.get("type") == "text").strip()
            if text:
                found.append(text)
        return found

    def synthesize(self, text, prefs):
        """Writes the reply as speech to REPLY_WAV with Kokoro and returns the player command."""
        import wave
        if self.kokoro is None:
            from kokoro_onnx import Kokoro
            self.kokoro = Kokoro(os.path.join(KOKORO, "kokoro-v1.0.onnx"), os.path.join(KOKORO, "voices-v1.0.bin"))
        voice = prefs.get("voice") or "af_heart"
        # "bf_emma:0.5+bm_lewis:0.5" mixes the voice styles, which gives a more neutral voice.
        style = voice
        if "+" in voice:
            parts = [p.split(":") for p in voice.split("+")]
            style = sum(float(w) * self.kokoro.get_voice_style(name) for name, w in parts)
        samples, rate = self.kokoro.create(text, voice=style, speed=float(prefs.get("speed") or 1.0),
                                           lang="en-gb" if voice.startswith("b") else "en-us")
        with wave.open(REPLY_WAV, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes((np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes())
        return ["pw-play", REPLY_WAV]

    def speak(self, text):
        spoken = speakable(text)
        if not spoken:
            return
        self.log("agent", spoken)
        if os.path.exists(SKIP):
            os.remove(SKIP)
        prefs = read_settings()
        if prefs.get("engine") == "kokoro":
            cmd = self.synthesize(spoken, prefs)
        else:
            cmd = [OMP, "say", spoken]
            if prefs.get("voice"):
                cmd.append(f"--voice={prefs['voice']}")
            if prefs.get("speed"):
                cmd.append(f"--speed={prefs['speed']}")
        # The person may start to talk while Kokoro works. The reply then stays on screen only.
        if self.hearing or not self.utterances.empty():
            return
        self.peak = 0.0
        self.speaking = True
        self.write(True)
        try:
            self.say = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            while self.running and self.say.poll() is None and not self.barged:
                if os.path.exists(SKIP):
                    os.remove(SKIP)
                    self.barged = True
                time.sleep(0.1)
                self.write()
            if self.say.poll() is None:
                self.say.terminate()
        finally:
            self.say = None
            self.speaking = False
            if not self.echo_cancel:
                self.mute_until = time.time() + MUTE_TAIL
        with self.lock:
            # The highest VAD score heard during the reply, to tune BARGE_PROB.
            self.state["log"][-1]["peak"] = round(self.peak, 2)
            if self.barged:
                self.state["log"][-1]["cut"] = True

    def stop(self, *_):
        self.running = False
        for proc in (self.mic, self.say, self.echo):
            if proc and proc.poll() is None:
                proc.terminate()

    # When voice.py changes on disk and compiles, the helper starts its new code in the same
    # process (os.execv), between utterances. It sends no start or stop message, and it keeps the
    # transcript, so the conversation goes on without a Stop and Start.
    def reload_if_changed(self):
        mtime = os.path.getmtime(__file__)
        if mtime == self.mtime or self.hearing or self.speaking or self.parts or not self.utterances.empty():
            return
        self.mtime = mtime
        if subprocess.run([sys.executable, "-m", "py_compile", __file__], capture_output=True).returncode != 0:
            return
        for proc in (self.mic, self.say, self.echo):
            if proc and proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)
        with self.lock:
            # The new code reads the session from here, so no reply is lost during the reload.
            self.state["resume"] = {"session": self.session, "offset": self.offset - len(self.partial)}
        self.write(True)
        os.execv(sys.executable, [sys.executable, os.path.abspath(__file__), self.terminal, "--resume"])

    def run(self, resume=False):
        os.makedirs(STATE_DIR, exist_ok=True)
        self.mtime = os.path.getmtime(__file__)
        if resume:
            try:
                with open(STATE, encoding="utf-8") as f:
                    old = json.load(f)
                self.state["log"] = old.get("log", [])
                self.session = (old.get("resume") or {}).get("session")
                self.offset = (old.get("resume") or {}).get("offset") or 0
            except (OSError, ValueError):
                pass
        write_beep()
        self.write(True)
        model = WhisperModel("small.en", device="cpu", compute_type="int8", cpu_threads=8, num_workers=2)
        self.echo_cancel = self.start_echo_cancel()
        with self.lock:
            self.state["echo_cancel"] = self.echo_cancel
        if not resume:
            # Starts reading the session at its end. A reload keeps its saved offset instead, so
            # replies written while the new code loads are still spoken.
            self.replies()
            self.send(START_MESSAGE)
        self.started = True
        with self.lock:
            self.state["phase"] = "listening"
        threading.Thread(target=self.capture, daemon=True).start()
        threading.Thread(target=self.live_transcribe, args=(model,), daemon=True).start()
        # After a reload the conversation is already going, so replies are spoken at once.
        heard, pending = resume, []
        while self.running:
            try:
                item = self.utterances.get(timeout=0.3)
            except queue.Empty:
                item = None
            if item is not None:
                audio, final = item
                text = self.transcribe(model, audio) if audio is not None else ""
                if text:
                    self.parts.append(text)
                with self.lock:
                    self.state["partial"] = " ".join(self.parts) or None
                # When the person already goes on with it, the message waits for the rest.
                if final and not (self.hearing and self.continuing):
                    message, self.parts = " ".join(self.parts), []
                    if self.rejoined:
                        # The agent was stopped for this: the new words finish the last message.
                        self.rejoined = False
                        message = f"{self.sent_text} {message}".strip()
                    with self.lock:
                        self.state["partial"] = None
                    if message:
                        self.log("you", message)
                        self.send(message)
                        self.sent_text = message
                        subprocess.Popen(["pw-play", BEEP], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        self.waiting = heard = True
                        # A reply that arrived before this message answers an older one.
                        pending = []
            # The reply to the start message stays silent: voice mode opens listening.
            fresh = self.replies()
            if fresh:
                self.waiting = False
                if heard:
                    pending += fresh
            # Never talk while the person talks, or while their words wait to be written down.
            if pending and not self.hearing and self.utterances.empty():
                self.barged = False
                for reply in pending:
                    # After the person cuts in, the rest of the replies stay on screen only.
                    if not self.barged:
                        self.speak(reply)
                pending = []
            self.write()
            self.reload_if_changed()


def main():
    if len(sys.argv) not in (2, 3) or sys.argv[2:] not in ([], ["--resume"]):
        sys.exit("usage: voice.py <terminal> [--resume]")
    voice = Voice(sys.argv[1])
    signal.signal(signal.SIGTERM, voice.stop)
    signal.signal(signal.SIGHUP, voice.stop)
    signal.signal(signal.SIGINT, voice.stop)
    try:
        voice.run(resume=sys.argv[2:] == ["--resume"])
    except Exception as e:  # The panel shows the failure instead of a silent stop.
        with voice.lock:
            voice.state["error"] = str(e)
        voice.write(True)
        voice.stop()
        sys.exit(1)
    finally:
        if voice.started:
            try:
                voice.send(STOP_MESSAGE)
            except Exception:
                pass
    with voice.lock:
        voice.state["phase"] = "off"
    voice.write(True)
    # The live transcript thread can be inside CTranslate2. Normal interpreter teardown then
    # aborts with "terminate called without an active exception", so skip it.
    os._exit(0)


if __name__ == "__main__":
    main()
