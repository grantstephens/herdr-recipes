# Meetings

A meeting assistant in a side panel for the Herdr app. You click **Record** when a meeting starts. The mod records your microphone and the sound from your speakers, which is the other people on a Zoom call. It writes the speech down while the meeting runs. When you click **Stop**, it writes the notes as a markdown file: what happened, notes by topic, decisions, action items and open questions. A service can also start and stop the recording by itself for every Zoom call. In the list of past meetings you click **Ask about it** to open an omp agent that has read the meeting.

![Meetings](preview.png)

## What you see

One block in a stack, like the shipped Changes panel. It is a box with a 10 px radius, a 1 px `border` line, a `background` fill and 13 px `foreground` text. From top to bottom:

1. **Header.** 42 px high, 14 px side padding, 1 px `border` line below. At the left, "Meetings" in semibold. While a meeting records, the right side reads `<n> sentences, <n> words` in 12 px `dim` text.
2. **Control.** Centered, 18 px padding above and below, 14 px between the parts.
   - When no meeting is live: a text field, 32 px high and as wide as the panel, with a 1 px `border` line (`accent` while it has focus), an 8 px radius and the placeholder "Meeting name (optional)".
   - A circle button, 104 px wide, with a 2 px border. A 22 px shape sits above a 12 px label.
   - Under the button, the status.
3. **Latest.** Only while a meeting is live. Below a 1 px `border` line, 14 px side padding. The caption `LATEST` (11 px, semibold, `dim`) and up to 6 lines. Each line has a 34 px label (`You` in `accent`, `Them` in `done`) and the sentence in 12 px text. Before the first sentence: "Nothing written down yet."
4. **Auto row.** Below a 1 px `border` line. A switch (34 px by 18 px, 9 px radius, with a 14 px knob) and two lines of text: "Record Zoom calls automatically" (12 px) and a status (11 px). On: the switch is `accent` and the knob is `background` at the right. Off: the switch is `raised` and the knob is `dim` at the left.
5. **Past meetings.** Below a 1 px `border` line, scrolls, 8 px padding. The caption `PAST MEETINGS`. One row for each markdown file in the notes folder, newest first, at most 30. A row has a 76 px date column (`DD/MM HH:MM`, 11 px `dim`) and the title, taken from the file name, with the first letter in capitals. The selected row has a `selected` fill and shows three buttons under it (12 px text, 7 px radius, 10 px by 4 px padding): **Ask about it** (solid: `solid` fill, `solid_foreground` text), **Open notes** and **Transcript** (1 px `border`). With no files: "No meetings yet. Notes go to ~/meetings."

## How it behaves

**The button and the status**, by phase of the recorder:

| Phase | Button | Status |
|---|---|---|
| none, `done`, `error` | `accent`, a round shape, "Record" | After `done` with notes: "Notes saved" in `done`, and two buttons: **Open the notes** (`xdg-open` on the notes file) and **Ask about it** (solid). After `done` without notes: the warning "No speech was heard, so no notes were written." in `blocked`. After `error`: the error text in `ansi1`. |
| `recording` | `ansi1`, a square shape (4 px radius), "Stop" | The elapsed time as `hh:mm:ss` (20 px, semibold), and two level bars: `You` in `accent` and `Them` in `done`. A bar is 150 px by 6 px, 3 px radius, on a `raised` track. Its fill is `round(1.5 × percent)` px wide. Under the bars, a row with 8 px gaps: `Meeting <n> of this recording` in 11 px `dim` (only when `parts` is more than 1), and a **Next meeting** button (11 px text, 1 px `border`, 7 px radius, 10 px by 3 px padding, `hover` fill). |
| `finishing` | `dim`, "Finishing…" | "Writing down the rest: `<n>` sentence(s) left" in `blocked` |
| `writing` | `dim`, "Writing…" | "Writing the notes…" in `blocked` |

The button fill is the button color at 13 % opacity (hex `22`), and 20 % on hover (`33`). It reacts to a click only when idle or recording. A `warning` from the recorder shows in `blocked` (11 px).

**Record.** The panel deletes the stop file, runs `hc kill voice` (this stops the voice mod, if it runs), and then `hc run --bg --rm --no-parent --name meeting --cwd <home> -- <mod folder>/meeting.sh run [title]`. Then it waits up to 30 s for a state with phase `recording` and a `beat` less than 3 s old. If none comes, it shows: "The recorder did not start. To see why, run: `<mod folder>/meeting.sh run`".

**Stop.** Only while the phase is `recording`: the panel creates `~/.local/state/herdr-meetings/stop`.

**Next meeting.** Only while the phase is `recording`: the panel creates the empty file `~/.local/state/herdr-meetings/split`. The recording goes on, and the meeting before it gets its own notes.

**Polling.** Every 500 ms, and only while the panel shows (the `panel` block is not hidden and `panel-body` has this block active). It reads `~/.local/state/herdr-meetings/state.json` and `watch.json`. A live state (`recording`, `finishing` or `writing`) with a `beat` older than 5 s becomes an error: "The recorder stopped. The audio is in `<dir>`." A `watch.json` older than 10 s counts as no watcher. Every 10 s it reads `settings.json` and lists the notes folder with `ls -t`.

**The Auto row** shows the status of the watcher: "The watcher is not running." (`ansi1`) when `watch.json` is old or missing, "Off" (`dim`) when `auto_zoom` is false, "Zoom call detected" (`done`) while the watcher sees Zoom audio, and else "Waiting for a Zoom call" (`dim`). A click flips `auto_zoom` in `settings.json`. The default is true.

**Ask about it** (also in the row of a selected meeting). If a space named `Meeting: <title>` exists, the panel selects it (`space.select`). Otherwise it runs `space.new` with that `name`, `folder` the notes folder, `machine` empty, `argv ["omp"]` and a first message `task`: "I will ask you questions about one meeting that I recorded. Read the notes in `<notes path>` and the full transcript in `<folder>/transcripts/<same file name>`. Then say in one sentence that you are ready. In the transcript, "Me" is me and "Them" is everyone else on the call. Answer from the transcript, and give the time stamp when it helps. If the transcript does not say, tell me that. The transcript has speech recognition errors, so check a doubtful word against the context."

## Built from

The block is `{ "type": "block", "content": { "mod": "meetings" } }`. The mod uses `div` and `svg` from `gpui-kit`, `v_flex`, `h_flex`, `InputState` and `Input` from `gpui-base`, and `checking`, `exec`, `hc`, `home`, `layout`, `readTextFile`, `run`, `spaces`, `theme` and `writeTextFile` from `herdr`.

The folder `mods/meetings` has `mod.json` (`{ "place": "none", "title": "Meetings" }`), `main.js`, `meetings.svg`, `meeting.py`, `meeting.sh`, `watch.py`, `herdr-meeting-watch.service.in`, `setup.sh`, `README.md` and `.gitignore`. `README.md` lists what the mod needs and touches, and the settings. `meeting.sh` runs `meeting.py` with `~/.local/share/herdr-meetings/venv/bin/python`. `setup.sh` makes that environment with `faster-whisper==1.2.1` and downloads Whisper `small.en`. With `--watch` it writes `~/.config/systemd/user/herdr-meeting-watch.service` from the `.in` file (it replaces `@DIR@` with the mod folder) and enables it.

**The recorder, `meeting.py run [title]`:**

1. **Two streams.** `pw-record --rate 16000 --channels 1 --format s16 --latency 100ms -` for the microphone (`me`). For the speakers (`them`), add `-P '{ stream.capture.sink=true }'`. That records the monitor of the default output, and it follows a change of the default output. Both streams are also saved as raw PCM in `~/.local/share/herdr-meetings/recordings/<YYYYMMDD-HHMMSS>/me.pcm` and `them.pcm`.
2. **Sentences.** Silero VAD, as in the voice mod (512-sample frames, 64 samples of context, the file `silero_vad_v6.onnx` from `faster-whisper`). A sentence starts after 3 frames of at least 0.5, with 10 frames of pre-roll. It ends after 28 frames (0.9 s) under 0.35, or at 25 s. A sentence under 0.4 s is dropped.
3. **Transcription.** One worker thread loads Whisper `small.en` (CPU, int8, 6 threads) while the recording already runs. It transcribes each sentence in order (`language="en"`, `beam_size=1`, `condition_on_previous_text=False`, `without_timestamps=True`). It drops a segment with `no_speech_prob > 0.6` and `avg_logprob < -1`, and a result that is only `you` or `thanks for watching`. Each sentence goes to `transcript.jsonl` as `{who, start, end, text}`, with times in seconds from the start of the meeting.
4. **Echo.** Without headphones the microphone hears the speakers. `drop_echo` removes a `me` sentence when at least 60 % of its words appear, in order, in the joined text of the `them` sentences that overlap it within 1 s. The live list uses the same rule.
5. **Stop.** The recorder stops when `~/.local/state/herdr-meetings/stop` exists, or on SIGTERM, SIGHUP or SIGINT. It ends both `pw-record` processes, writes down the rest, and sets the phase `writing`.
6. **Next meeting.** Every 0.25 s the recorder also looks for `~/.local/state/herdr-meetings/split`. The file holds the time (seconds since the epoch) where the new meeting began, or nothing, which means now. The recorder deletes the file.
   - It ignores a split less than 60 s after the start or after the split before it.
   - It adds the split, in seconds from the start, to `splits` in `meta.json`, and sets `parts` in the state to the number of meetings.
   - A sentence belongs to the meeting in which it starts. The last meeting also takes every sentence after its start.
   - The meeting before the split gets its notes while the recording goes on. A thread waits until 27 s after the split (the longest sentence and 2 s), and then until no sentence that started before the split waits for Whisper. It writes the notes as in the next step, and shows the desktop notification "Meeting notes saved" with the title and the path.
7. **Notes.** For each meeting, it joins the sentences into turns (same speaker, less than 2.5 s apart, at most 30 s long), with times from the start of that meeting. It writes them to `transcript.txt`, or `transcript-<n>.txt` when the recording has splits, with lines `[hh:mm:ss] <Name>: <text>`. `<Name>` is the `me` setting for the microphone and `Them` for the speakers. Then it runs `omp -p --no-session --no-tools --no-skills --no-rules --no-extensions --thinking <notes_thinking> [--model <notes_model>] --system-prompt <system>` in the home folder with a limit of 900 s. The prompt and the transcript go in on stdin. As an `@file` attachment, a long transcript was cut short, and the model then wrote tool calls instead of notes.
   - System prompt: "You write meeting notes from a machine transcript. Speech recognition made errors in it. Correct a word only when the context makes the right word clear. Never invent a fact, a name, a date or a decision. When something is unclear, say that it is unclear."
   - Prompt: asks for Markdown with exactly these parts, in this order: `# <A title of 3 to 8 words>`, `## What happened` (1 to 3 short paragraphs, in order), `## Notes` (bullet points under bold topic labels, keeping facts, numbers, names and reasons), `## Decisions` (a list, or "None."), `## Action items` (each starts with the owner in bold: the `me` name, **Them**, or a name from the transcript, or "None."), `## Open questions` (a list, or "None."). It says that the `me` name is the person who recorded the meeting, and that **Them** is everyone else. It ends with "Do not write a section about who spoke. Write only the Markdown." and "The transcript follows.", then a blank line and the transcript text.
   - If the model wraps its answer in a code fence, the recorder removes the fence. An answer that contains `<invoke` counts as a failure.
8. **Files.** The notes file is `<folder>/<YYYY-MM-DD-HHMM>-<slug>.md` (a second file of the same name gets `-2`). The date and time are the start of that meeting. The slug is the title in lower case, with every run of other characters replaced by `-`, at most 60 characters. The title is the name that you typed (only for the first meeting of a recording), or else the first line of the model's answer. The file starts with `# <title>` and the lines `- **Date:** <weekday day month year, HH:MM>`, `- **Length:** <n> min` and `- **Transcript:** [transcripts/<name>.md](transcripts/<name>.md)`, then the model's answer without its title. If the model call fails, the body is "Notes could not be written: `<error>`. The transcript is complete." The paths of all notes of a recording go to `notes` in `meta.json`. The transcript file `<folder>/transcripts/<name>.md` starts with `# Transcript: <title>` and has one paragraph `**[hh:mm:ss] <Name>:** <text>` for each turn. When nobody spoke, the recorder writes no file and sets the warning above.
9. **State.** `~/.local/state/herdr-meetings/state.json`, written every 0.5 s: `phase`, `title`, `started`, `elapsed`, `levels` (`me`, `them`, 0 to 1), `segments`, `words`, `pending`, `tail` (the last 6 of the last 12 sentences after `drop_echo`), `dir`, `notes` (the last notes file), `parts`, `error`, `warning`, `pid`, `beat`.
10. **Old audio.** At the start, the recorder deletes `me.pcm` and `them.pcm` of meetings older than `keep_audio_days`. Their transcripts stay.
11. **Exit.** `os._exit(0)` after the last write, because CTranslate2 aborts during normal interpreter teardown.
12. **Commands.** `meeting.py notes <recording folder>` writes the notes of every meeting in a recording again from `transcript.jsonl`, and deletes the notes in `notes` of `meta.json` first. `meeting.py split <recording folder> <HH:MM[:SS]>...` sets `splits` from clock times on the day of the recording, and then does the same. A time before the start of the recording is an error.

**The watcher, `watch.py`**, runs as the systemd user service `herdr-meeting-watch` (`Restart=on-failure`, `RestartSec=5`, `WantedBy=default.target`, `ExecStart=/usr/bin/python3 <mod folder>/watch.py`). It uses only the Python standard library. Every 2 s it runs `pw-dump` and looks for nodes of the class `Stream/…` whose `application.process.binary` or `application.name` contains "zoom". An idle Zoom app has none. A call has a microphone stream and a playback stream.
- After `zoom_start_after` seconds (5) in which one such stream is `running`, and when the setting `auto_zoom` is true, no recording runs and no earlier recording of the same call exists, it runs `hc kill voice` and `hc run` like the panel does. It shows a desktop notification: "Recording the Zoom call".
- After `zoom_end_after` seconds (90) without a running Zoom stream, it creates the stop file (only for a recording that it started) and shows "The Zoom call ended".
- When that recording is `done`, it shows "Meeting notes saved" with the title and the path, or "No speech was heard", or "The meeting recorder failed". One call starts one recording, and a new one starts only after a call ended.
- Back-to-back calls: when a running Zoom stream comes back after `zoom_split_after` seconds (5) or more without one, while a recording is `recording`, it writes the time that the gap began to the split file. It shows "A new Zoom call" with "The recording goes on. The call before it gets its own notes." A gap of 5 s or more inside one call splits that call too.
- It prints "Zoom audio stopped" and "Zoom audio came back after `<n>` s" to the service log, so `journalctl --user -u herdr-meeting-watch` shows each gap.
- It writes `~/.local/state/herdr-meetings/watch.json` with `beat`, `zoom` and `auto`. `watch.py --check` prints the Zoom streams.

## Watch out

- Write `mod.json` (with `"place": "none"`) before `main.js`. Otherwise Herdr docks a copy of the mod into the root of the shown layout.
- The panel assumes the mod folder is `~/.config/herdr-app/mods/meetings`.
- The mod records everything the speakers play, and it hears the microphone when Zoom shows you as muted. Say this in the README, and keep the warning.
- The speakers are one voice, `Them`. The notes cannot tell the other people apart.
- Nobody has tested the watcher in a real Zoom call. In a test with a stand-in stream that has Zoom's names, it started the recorder after about 6 s and stopped it after the end delay. A browser call has the streams of the browser, so the watcher does not see it.
- If another program plays sound during the meeting, Whisper may write it down. A video that played on the speakers during a test was transcribed instead of the test speech.
- The first Whisper download can stall with hf-xet. `HF_HUB_DISABLE_XET=1` finishes it.
- The transcript goes to the model that omp uses. Only Whisper runs on your computer.

## Done when

- `herdr-app check mods/meetings` passes, and `./setup.sh` makes `~/.local/share/herdr-meetings/venv` and caches Whisper.
- Click **Record**. Within 30 s the button turns `ansi1`, and the timer runs. Play a short speech through the speakers. A `Them` line appears under `LATEST`.
- Click **Stop**. The status shows "Writing down the rest…" and then "Writing the notes…", and ends with "Notes saved". The folder has `<date>-<title>.md` with the sections above, and `transcripts/<same name>`.
- Record for more than 2 min, and click **Next meeting** after the first minute. The row reads `Meeting 2 of this recording`. About 30 s later a notification "Meeting notes saved" names the notes of the first meeting. Click **Stop**. The folder has one notes file for each meeting.
- Run `meeting.py split <recording folder> <HH:MM>` with a time in the middle of that recording. The command prints one notes path for each meeting, and the notes that it wrote before are gone.
- Click **Record** and **Stop** in a quiet room. The status shows "No speech was heard, so no notes were written.", and no file appears.
- Click the meeting in the list, and then **Ask about it**. A space `Meeting: <title>` opens with an omp agent that reads both files and says that it is ready.
- Click the switch. `auto_zoom` in `settings.json` flips. `./setup.sh --watch` makes `systemctl --user is-active herdr-meeting-watch` print `active`, and the Auto row reads "Waiting for a Zoom call".
- Start a program that plays audio as `application.name="ZOOM VoiceEngine"` and `application.process.binary=zoom` (for example `pw-record -P '{ application.name="ZOOM VoiceEngine" application.process.binary=zoom }' - >/dev/null`). After about 6 s a recording starts, and the row reads "Zoom call detected". End that program. After the end delay, the recording stops.
