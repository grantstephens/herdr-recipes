# Herdr recipes

Mods for the [Herdr](https://herdr.dev) app, built with omp. Each folder is one mod, laid out like a Herdr home. It has a `RECIPE.md` (the brief to build the mod from scratch) and a `preview.png`.

| Mod | What it does |
|---|---|
| [`voice`](voice) | Talk to the omp agent of a space, and hear its replies. Talk over a reply to stop it. |
| [`meetings`](meetings) | Record a meeting (your microphone and the speakers), and get notes. It can record Zoom calls by itself. |

Both mods are for Linux with PipeWire. Both need `hc` (herdr-core) and `omp`. Each mod stands alone.

## Add a mod

Ask your agent: "Add the mod from https://github.com/grantstephens/herdr-recipes/tree/main/voice". Or do it yourself:

1. Copy `voice/mods/voice` to `~/.config/herdr-app/mods/voice`.
2. Run `~/.config/herdr-app/mods/voice/setup.sh`.
3. Add the block `{ "type": "block", "content": { "mod": "voice" } }` to a stack in a layout.
4. Run `herdr-app check ~/.config/herdr-app/mods/voice`.

Read the README in the mod folder first. Both mods run programs, read files outside their own folder, and use the microphone. The README describes each one.

## Licence

MIT. See [LICENSE](LICENSE).
