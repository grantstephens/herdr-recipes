# Voice mode

Talk to the omp agent of a Herdr space, and hear its replies. Click **Start** in the Voice panel. The microphone stays open. A voice detector finds the end of each sentence, Whisper writes it down, and the text goes to the agent as a message. The agent's replies are read aloud. Talk over a reply to stop it.

## What you need

- Linux with PipeWire: `pipewire`, `pw-cli`, `pw-play` and `arecord`
- The Herdr app with herdr-core (`hc` on your `PATH`)
- `omp`, the coding agent. Voice mode reads the session file of the agent in the shown space.
- `uv`, or `python3` with `venv`
- About 1 GB of disk space and 1 GB of memory

## Set up

```sh
./setup.sh
```

`setup.sh` makes a Python environment in `~/.local/share/herdr-voice/venv`. It downloads Whisper `small.en` (about 460 MB, into the Hugging Face cache) and the Kokoro voice files (about 350 MB, into `~/.local/share/herdr-voice/kokoro`).

Add the panel to a layout as a block: `{ "type": "block", "content": { "mod": "voice" } }`. Put it in a stack, like the shipped Changes panel.

## Use

1. Show a space that has an omp agent.
2. Open the Voice panel and click **Start**.
3. Talk. Only a pause of 2.4 s ends a message, however long you talk. A beep tells you that the agent has the message.
   - If you start to talk again within 4 s of the end of a message, voice mode treats it as more of the same message. If the message has not gone yet, it waits and sends both parts as one. If the agent has it already and has not answered, voice mode stops the agent, then sends the first part and the new part together. A cough or a short "um" does not stop the agent: that needs about a third of a second of speech.
4. Click **Skip**, or talk over a reply, to stop it.
5. Click **Stop** to leave voice mode.

On start, voice mode asks the agent to answer in short spoken sentences. On stop, it asks the agent to answer in text again. The reply to the start message is not read aloud.

## Settings

`settings.json` in this folder is optional. The helper reads it before each reply, so a change needs no restart.

| Key | Default | Meaning |
|---|---|---|
| `engine` | `"kokoro"` | `"kokoro"` or `"phonon"` (the `omp say` voice) |
| `voice` | `""` | Kokoro: an id such as `af_heart` or `bf_emma`, or a blend such as `"bf_emma:0.5+bm_lewis:0.5"`. The default is `af_heart`. Phonon: an id such as `harper`. |
| `speed` | `1.0` | Kokoro: 0.5 to 2.0. Phonon: 0.8 to 1.3. |
| `vocabulary` | `""` | Words that Whisper often gets wrong, such as tool names |
| `pause` | `2.4` | Seconds of silence that end a message |
| `rejoin` | `4.0` | Seconds after the end of a message in which more speech adds to that message (and stops the agent if it has the message). `0` turns this off. |

`voice.py` reloads itself when it changes on disk, so you can edit it while voice mode runs.

## What it touches

- **Programs it runs:** `hc`, `omp`, `pipewire`, `pw-cli`, `pw-play`, `arecord`.
- **Files it reads outside this folder:** the session file of the agent, and `~/.local/state/herdr-core/default/terminals.json`. That file is private to herdr-core and can change.
- **Files it writes:** `~/.local/state/herdr-voice/` and `~/.local/share/herdr-voice/`.
- **Network:** only the downloads in `setup.sh`. Speech recognition and speech synthesis run on your computer. What you say goes to your agent, like a message that you type.
- **Audio:** while voice mode runs, it starts a PipeWire client (`echo-cancel.conf`) that adds an echo-cancelled microphone. Your default microphone does not change.
