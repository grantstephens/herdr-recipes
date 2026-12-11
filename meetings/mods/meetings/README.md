# Meetings

A meeting assistant for Herdr. Click **Record** when a meeting starts. The mod records your microphone and the sound from your speakers (the other people on a Zoom call), writes the speech down while the meeting runs, and when you click **Stop** it writes the notes. Each meeting becomes a markdown file with what happened, notes by topic, decisions, action items and open questions. The full transcript goes next to it. Click a past meeting and **Ask about it** to open an omp agent that has read it.

## What you need

- Linux with PipeWire: `pw-record`, `pw-dump` and `pw-play`
- The Herdr app with herdr-core (`hc` on your `PATH`)
- `omp`, the coding agent. It writes the notes and answers questions about a meeting.
- `uv`, or `python3` with `venv`
- About 1 GB of disk space and 1 GB of memory, and more disk space for the audio of the last 7 days

## Set up

```sh
./setup.sh           # the Python environment and the Whisper model (about 460 MB)
./setup.sh --watch   # also record every Zoom call by itself (optional, see below)
```

Add the panel to a layout as a block: `{ "type": "block", "content": { "mod": "meetings" } }`. Put it in a stack, like the shipped Changes panel.

## Use

1. Open the Meetings panel. Type a name if you want one, then click **Record**.
2. Click **Stop** when the meeting ends. The notes take about 10 s. If the next meeting starts while you record, click **Next meeting**: the recording goes on, and the meeting before it gets its own notes.
3. The notes are in `~/meetings` (the `folder` setting). The transcript is in `~/meetings/transcripts`.

A meeting where nobody spoke gets no file.

This mod has no link to other mods, with one exception. When a recording starts, it runs `hc kill voice`. That stops the voice mod, if you use it, because voice mode would send what you say in the meeting to your agent. Without the voice mod, the command does nothing.

## Record Zoom calls by itself

`./setup.sh --watch` installs a systemd user service, `herdr-meeting-watch`. Every 2 s it asks PipeWire for audio streams of the `zoom` program. An idle Zoom app has none. A call has a microphone stream and a playback stream. After 5 s of Zoom audio, the service starts a recording and shows a desktop notification. After 90 s without Zoom audio, it stops the recording and shows a notification when the notes are ready.

Back-to-back calls: when Zoom audio stops for 5 s or more and then comes back before the recording stops, the service takes that as the next call. The recording goes on, and the call before it gets its own notes. A Zoom audio drop of 5 s or more inside one call splits that call too. The service log (`journalctl --user -u herdr-meeting-watch`) shows each stop of Zoom audio and how long the gap was.

The switch in the panel turns this on and off. It sees only the Zoom desktop app. `python3 watch.py --check` prints the Zoom streams that it sees.

## Settings

`settings.json` in this folder is optional.

| Key | Default | Meaning |
|---|---|---|
| `folder` | `"~/meetings"` | Where the notes go |
| `me` | `"Me"` | How the notes name you |
| `notes_model` | `""` | The model that writes the notes. Empty means the default model of omp. |
| `notes_thinking` | `"low"` | The thinking level for the notes |
| `keep_audio_days` | `7` | The audio files of older meetings are deleted. Their transcripts stay. |
| `auto_zoom` | `true` | Record Zoom calls (needs `--watch`) |
| `zoom_start_after` | `5` | Seconds of Zoom audio before the recording starts |
| `zoom_end_after` | `90` | Seconds without Zoom audio before the recording stops |
| `zoom_split_after` | `5` | Seconds without Zoom audio that, when Zoom audio comes back, start the next meeting in the recording |

`python3 meeting.py notes <folder>` writes the notes again from the saved transcript of one recording. It replaces the notes that it wrote before. The folders are in `~/.local/share/herdr-meetings/recordings`.

`python3 meeting.py split <folder> 16:31 17:02:20` splits a recording that holds more than one meeting at those clock times, and writes the notes of each meeting again.

## Before you record

- **Tell people.** Many places require everyone on a call to agree to a recording.
- **It hears you when you are muted in Zoom.** It records the microphone, not the call.
- **It records everything the speakers play.** Pause your music.
- **Your transcript goes to a model.** `omp` sends it to the model that you set up in omp, to write the notes. Whisper runs on your computer.
- **"Them" is one voice.** The notes do not tell the other people apart.

## What it touches

- **Programs it runs:** `hc`, `omp`, `pw-record`, `pw-dump`, `notify-send` and `systemctl` (only with `--watch`).
- **Files it writes:** the notes folder, `~/.local/share/herdr-meetings/` and `~/.local/state/herdr-meetings/`.
- **Network:** the download in `setup.sh`, and the notes request that `omp` sends.
