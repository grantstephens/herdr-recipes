# Voice mode

A side panel for the Herdr app. You click **Start**, and you talk to the omp agent of the space that you look at. The microphone stays open. When you stop talking, your words go to the agent as a message. The agent's replies are read aloud. You can talk over a reply to stop it.

![Voice mode](preview.png)

## What you see

One block in a stack, like the shipped Changes panel. It is a box with a 10 px radius, a 1 px `border` line, a `background` fill and 13 px `foreground` text. It has three regions from top to bottom.

1. **Header.** 42 px high, 14 px side padding, 1 px `border` line below. At the left, "Voice" in semibold. At the right, the name of the shown space in 12 px `dim` text, cut off with an ellipsis if it is long. While voice mode runs for another space, it reads `on for <space name>`.
2. **Control.** Centered, 20 px padding above and below, 14 px between the parts.
   - A circle button, 132 px wide, with a 2 px border. The microphone icon (`voice.svg`, 36 px) sits above a 12 px label.
   - A status line in 13 px text. Under it, a level bar that is 160 px wide, 4 px high and rounded, on a `raised` track.
   - While the agent speaks, a **Skip** button: 12 px text, 1 px `border`, 7 px radius, 12 px by 4 px padding.
   - Small 11 px lines for a note, an error, or the echo-cancel warning.
3. **Log.** Below a 1 px `border` line. It scrolls and has 12 px side padding, with 8 px between entries. The newest entry is first. Each entry has a caption (11 px, semibold) and its text (12 px). Captions: `YOU` in `accent`, `AGENT` in `dim`, and `AGENT · CUT OFF` in `dim`. While you talk, the first entry is `YOU · LIVE` in `accent`, with the words so far in italic `dim` text. An empty log reads "Start voice mode, then talk. A pause ends each message. Go on talking within a few seconds to add to it. Talk over the agent to stop it."

When the shown space has no agent and voice mode is off, the panel has only the header and this text in `dim`: "This space has no agent. Show a space with an omp agent to talk to it."

## How it behaves

**The button.** Off: `border` line, `raised` fill, `foreground` icon, `dim` label "Start". On: the line, the icon and the label take the color of the phase. The fill is that color at 13 % opacity (hex `22`) and 20 % on hover (`33`). The label reads "Stop". While a click works, the label reads "…".

**The phases.** The status text and its color come from the phase that the helper reports:

| Phase | Status text | Color |
|---|---|---|
| `off` | Voice mode is off | `dim` |
| `loading` | Loading the speech model… | `dim` |
| `listening` | Listening. Talk when you are ready. | `done` |
| `hearing` | Hearing you… | `accent` |
| `transcribing` | Writing down what you said… | `accent` |
| `waiting` | The agent is working… | `blocked` |
| `speaking` | The agent is talking… | `accent` |
| `error` | Voice mode stopped, and the error text below | `ansi1` |

The level bar is `round(1.6 × level)` px wide, where `level` is 0 to 100. The color is the color of the phase.

**Start.** The target is the focused agent of the shown local space, or else the first agent of that space. With no target, nothing happens. The panel runs `hc kill voice` and then `hc run --bg --rm --no-parent --name voice --cwd <home> -- <venv python> <mod folder>/voice.py <terminal address of the agent>`. A failure shows its text under the status line in `ansi1`. **Stop** runs `hc kill voice`. **Skip** creates the file `~/.local/state/herdr-voice/skip`.

**Polling.** Every 500 ms, and only while the panel shows (the `panel` block is not hidden and `panel-body` has this block active). The panel reads `~/.local/state/herdr-voice/state.json`. A state counts only when its phase is `off` or `error`, or when its `beat` (seconds since the epoch) is less than 5 s old. Otherwise the panel shows "Voice mode is off".

**Echo-cancel warning.** While on, if the state has `echo_cancel: false`, the panel shows "Echo cancel is not available. The mic pauses while the agent talks. Use Skip to stop it."

## Built from

The block is `{ "type": "block", "content": { "mod": "voice" } }`. The mod uses `div` and `svg` from `gpui-kit`, `v_flex` and `h_flex` from `gpui-base`, and `agents`, `checking`, `exec`, `hc`, `home`, `layout`, `readTextFile`, `spaces` and `theme` from `herdr`. It starts its timer only when `checking()` is false.

The folder `mods/voice` has `mod.json` (`{ "place": "none", "title": "Voice" }`), `main.js`, `voice.svg`, `voice.py`, `echo-cancel.conf`, `setup.sh`, `README.md` and `.gitignore`. `README.md` lists what the mod needs and touches, and the settings. `setup.sh` makes a Python environment in `~/.local/share/herdr-voice/venv` with `faster-whisper==1.2.1` and `kokoro-onnx==0.6.1`. It downloads Whisper `small.en` into the Hugging Face cache and the Kokoro files `kokoro-v1.0.onnx` and `voices-v1.0.bin` (from the kokoro-onnx release `model-files-v1.0`) into `~/.local/share/herdr-voice/kokoro`.

**The helper, `voice.py <terminal>`**, runs as the terminal `voice`:

1. **Start.** It loads Whisper `small.en` (CPU, int8, 8 threads, 2 workers). It starts the echo canceller. It reads the agent's session to the end, so old replies stay silent. It sends the start message with `hc send`. The phase becomes `listening`.
   - Start message: "Voice mode is on. I talk to you through a microphone and hear your replies through a speaker. Until I turn voice mode off, answer in 1 to 3 short spoken sentences. Do not use code, tables, lists, file paths or markdown in replies. Do the work as usual, then say what you did. Do not use the ask tool. Ask your question in the reply. My messages come from speech to text, so expect transcription errors."
   - Stop message: "Voice mode is off. Answer in text as usual."
2. **Echo canceller.** `pipewire -c echo-cancel.conf` runs the module `libpipewire-module-echo-cancel` with `library.name = aec/libspa-aec-webrtc`, `monitor.mode = true`, 48000 Hz, one channel (`MONO`), and WebRTC `gain_control`, `noise_suppression`, `extended_filter` and `delay_agnostic` set to true. It makes the capture node `herdr-voice-capture` (passive) and the source `herdr-voice-mic` with the description "Voice mode mic (echo cancelled)". The source has `priority.session = 0` and `priority.driver = 0`, so the default microphone does not change. The helper waits up to 6 s for the source in `pw-cli ls Node`. Without it, the mic is ignored while the agent speaks, and for 0.6 s after.
3. **Capture.** `arecord -q -f S16_LE -r 16000 -c 1 -t raw`. With the echo canceller, add `-D pipewire` and the environment `PIPEWIRE_NODE=herdr-voice-mic`. Frames have 512 samples. Silero VAD (the file `silero_vad_v6.onnx` in the `assets` folder of `faster-whisper`) scores each frame, with 64 samples of context and the hidden state `h` and `c` of shape `(1, 1, 128)`.
4. **Sentences.** A sentence starts after 3 frames with a score of at least 0.5, with 10 frames of pre-roll. While the agent speaks, it starts after 3 frames of at least 0.45, and it stops the agent. Only silence ends a message: `pause` seconds (default 2.4 s, so 75 frames) under 0.35. A sentence under 0.4 s is dropped.
   - Whisper takes 30 s at a time, so a long talk goes to Whisper in parts. After 25 s, a part ends at the next frame under 0.35, and at 30 s at the latest. The words of each part are kept, and the message goes only at the pause.
5. **Transcription.** Whisper with `language="en"`, `beam_size=1`, `condition_on_previous_text=False`, `without_timestamps=True`, and the `vocabulary` setting as the initial prompt. It drops a segment with `no_speech_prob > 0.6` and `avg_logprob < -1`. It drops an utterance under 1.5 s that is only `you`, `thank you`, `thanks for watching`, `bye`, `okay`, `uh` or `um`. While you talk, the second worker transcribes the sentence so far about every 0.7 s (at least 0.6 s of speech). `partial` is the kept parts and those words.
6. **More of the same message.** Speech that starts within `rejoin` seconds (default 4 s) of the end of a message goes on with that message. `rejoin: 0` turns this off.
   - If the message has not gone yet, because Whisper still works on it, it waits. Both parts then go as one message.
   - If the agent has the message and has not answered, the helper waits for 8 more frames of at least 0.5, so a cough does not count. Then it runs `hc interrupt <terminal> --timeout 5`. When you stop talking, it sends the old text and the new text as one message.
   - If the speech after that stop gives no words, the helper sends the old text again, so the request is not lost.
7. **Send.** `hc send <terminal> <text>`. Then a beep with `pw-play`: 880 Hz and 1320 Hz, 70 ms each, 48 kHz mono, 8 ms fades, at 7 % of full scale. The phase becomes `waiting`. Replies that wait to be spoken are dropped, because they answer an older message.
8. **Replies.** The helper finds the session file in `~/.local/state/herdr-core/default/terminals.json`: the live terminal with the address, then its resume record `argv`. The path is an argument that ends in `.jsonl`, or the argument after `--resume` or `--restore`. It checks again every 5 s and reads the new lines. A final reply is a line with `type: "message"`, `message.role: "assistant"` and `message.stopReason: "stop"`. Its text is the text parts joined with a newline.
9. **Speaking.** The text becomes speech like this: code blocks become "I put some code on screen.", table lines are dropped, links keep their text, URLs become "a link", the marks `` ` * _ # > `` and bullets go, and spaces collapse. Over 700 characters, it cuts at the last ". " (if after character 200) and adds " The rest is on screen." Rules:
   - The reply to the start message is not spoken.
   - Nothing is spoken while you talk, while a sentence waits for Whisper, or while a message waits for its rest.
   - Kokoro writes a WAV (`REPLY_WAV`) that `pw-play` plays. Phonon runs `omp say`. The player is killed on Skip or when you talk over it. The rest of that batch stays on screen, and the log entry gets `cut: true`. Each reply entry also keeps `peak`, the highest VAD score while it spoke.
   - A blend of Kokoro voices such as `bf_emma:0.5+bm_lewis:0.5` mixes the style vectors with those weights. A voice that starts with `b` uses `en-gb`, and others use `en-us`.
10. **State file.** `~/.local/state/herdr-voice/state.json` is written about every 0.2 s: `terminal`, `phase`, `level` (0 to 1), `log` (the last 30 entries `{who, text, at}` with `cut` and `peak`), `partial`, `error`, `pid`, `beat`, `echo_cancel`.
11. **Stop.** On SIGTERM, SIGHUP or SIGINT it ends the player, the microphone and the canceller. It sends the stop message and writes the phase `off`. It then calls `os._exit(0)`, because CTranslate2 aborts during normal interpreter teardown.
12. **Self reload.** When `voice.py` changes on disk and compiles, the helper stops its children between two messages, and not while a message waits for its rest. It saves the session path and read position in the state, and starts again with `os.execv(..., "--resume")`. A resumed helper keeps the log, sends no start message and speaks replies at once.

## Watch out

- Write `mod.json` (with `"place": "none"`) before `main.js`. Otherwise Herdr docks a copy of the mod into the root of the shown layout.
- The panel assumes the mod folder is `~/.config/herdr-app/mods/voice`.
- `terminals.json` is private to herdr-core and can change. If the session path cannot be found, no reply is spoken.
- Only one voice session runs at a time, because the terminal is named `voice` and there is one microphone.
- The helper transcribes English only (`language="en"`, Whisper `small.en`).
- The hf-xet download of Whisper can stall. `HF_HUB_DISABLE_XET=1` finishes it.
- Kokoro takes speed 0.5 to 2.0. Phonon (`omp say`) clamps it to 0.8 to 1.3.
- Without headphones and without the echo canceller, the microphone hears the agent. That is why the helper then mutes the microphone while the agent speaks.

## Done when

- `herdr-app check mods/voice` passes, and `./setup.sh` runs twice without an error.
- Click **Start** in a space with an omp agent. The status changes to "Listening. Talk when you are ready.", and `pw-cli ls Node` lists `herdr-voice-mic`.
- Say a sentence. The log shows `YOU` with your words. The agent's terminal receives them, and a short beep plays.
- Talk for more than 40 s without a pause of 2.4 s. The log shows one `YOU` entry with all of it, and the agent gets one message.
- Say a sentence, and start again within 2 s of the beep. The agent stops, and the log shows one `YOU` entry with both parts.
- Say a sentence, pause for 2.5 s, and go on before the beep. The agent gets one message with both parts and is not stopped.
- The agent's reply is read aloud, and the log shows `AGENT`.
- Talk over a reply. The sound stops, and the entry reads `AGENT · CUT OFF`.
- Click **Skip** while a reply plays. The sound stops.
- Click **Stop**. The phase is `off`, the agent's terminal gets the stop message, and `pgrep -f voice.py` and `pgrep -f echo-cancel.conf` find nothing.
- Edit `voice.py` (touch it) while the helper runs. The phase returns to `listening` with a fresh `beat`, and no start message appears in the agent's terminal.
