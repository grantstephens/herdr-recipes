// The Meetings side panel: a meeting assistant. Record starts meeting.py as the hc terminal
// "meeting". It records the microphone and the speakers (the other people on a Zoom call),
// writes the speech down while the meeting runs, and on Stop writes the notes into the
// meetings folder as a markdown file. Voice mode stops when a meeting starts, because voice
// mode would send what you say in the meeting to the agent.

import { View, div, svg } from "gpui-kit";
import { v_flex, h_flex, InputState, Input } from "gpui-base";
import { checking, exec, hc, home, layout, readTextFile, run, spaces, theme, writeTextFile } from "herdr";

const LAUNCHER = () => `${home()}/.config/herdr-app/mods/meetings/meeting.sh`;
const SETTINGS = () => `${home()}/.config/herdr-app/mods/meetings/settings.json`;
const STATE = () => `${home()}/.local/state/herdr-meetings/state.json`;
const STOP = () => `${home()}/.local/state/herdr-meetings/stop`;
const SPLIT = () => `${home()}/.local/state/herdr-meetings/split`;
const WATCH = () => `${home()}/.local/state/herdr-meetings/watch.json`;
const LIVE = ["recording", "finishing", "writing"];

const clock = (seconds) => {
  const s = Math.floor(seconds ?? 0);
  return [Math.floor(s / 3600), Math.floor(s % 3600 / 60), s % 60].map((n) => String(n).padStart(2, "0")).join(":");
};

function find(node, id) {
  if (node?.id === id) return node;
  for (const child of node?.children ?? []) {
    const found = find(child, id);
    if (found) return found;
  }
  return null;
}

function shown() {
  const root = layout(), panel = find(root, "panel");
  return Boolean(panel) && !panel.hidden && find(root, "panel-body")?.active === "meetings";
}

// "2026-12-04-1030-sprint-planning.md" -> a date and a title for the list.
function describe(name) {
  const m = /^(\d{4})-(\d{2})-(\d{2})-(\d{2})(\d{2})-(.*)\.md$/.exec(name);
  if (!m) return { when: "", title: name.replace(/\.md$/, "") };
  const title = m[6].replace(/-/g, " ");
  return { when: `${m[3]}/${m[2]} ${m[4]}:${m[5]}`, title: title.charAt(0).toUpperCase() + title.slice(1) };
}

export default class Meetings extends View {
  init(_props, cx) {
    this.state = null; this.files = []; this.folder = null; this.busy = false; this.note = null; this.typing = false;
    this.listed = 0; this.selected = null;
    this.input = InputState.new({ placeholder: "Meeting name (optional)" });
    this.input.on("focus", (_e, cx) => { this.typing = true; cx.notify(); });
    this.input.on("blur", (_e, cx) => { this.typing = false; cx.notify(); });
    if (checking()) return;
    cx.timer.every(500, (cx) => this.poll(cx));
  }

  poll(cx) {
    if (this.reading || !shown()) return;
    this.reading = true;
    cx.spawn(async (cx) => {
      try {
        const raw = await readTextFile(STATE());
        const s = raw ? JSON.parse(raw) : null;
        // A recorder that stopped beating is gone. Its audio stays on disk.
        this.state = s && LIVE.includes(s.phase) && Date.now() / 1000 - s.beat > 5
          ? { ...s, phase: "error", error: `The recorder stopped. The audio is in ${s.dir}.` } : s;
        const w = JSON.parse((await readTextFile(WATCH())) ?? "null");
        this.watch = w && Date.now() / 1000 - w.beat < 10 ? w : null;
        if (Date.now() - this.listed > 10_000) {
          this.listed = Date.now();
          const cfg = JSON.parse((await readTextFile(SETTINGS())) ?? "{}");
          this.cfg = cfg;
          this.folder = (cfg.folder ?? "~/meetings").replace(/^~/, home());
          const ls = await exec("ls", ["-t", this.folder]);
          this.files = ls.code === 0 ? ls.stdout.split("\n").filter((f) => f.endsWith(".md")).slice(0, 30) : [];
        }
      } catch { this.state = null; }
      finally { this.reading = false; cx.notify(); }
    });
  }

  live() { return Boolean(this.state) && LIVE.includes(this.state.phase); }

  start(cx) {
    if (this.busy || this.live()) return;
    const title = this.input.value().trim();
    this.busy = true; this.note = null;
    cx.notify();
    cx.spawn(async (cx) => {
      try {
        await exec("rm", ["-f", STOP()]);
        await hc(["kill", "voice"]);
        const args = ["run", "--bg", "--rm", "--no-parent", "--name", "meeting", "--cwd", home(), "--", LAUNCHER(), "run"];
        const out = await hc(title ? [...args, title] : args);
        if (out.code !== 0) throw new Error((out.stderr || out.stdout).trim());
        // The recorder runs under --rm, so a crash leaves no log. Wait for its first state instead.
        let up = false;
        for (let i = 0; i < 60 && !up; i++) {
          await exec("sleep", ["0.5"]);
          const raw = await readTextFile(STATE());
          const s = raw ? JSON.parse(raw) : null;
          up = Boolean(s) && s.phase === "recording" && Date.now() / 1000 - s.beat < 3;
        }
        if (!up) throw new Error(`The recorder did not start. To see why, run: ${LAUNCHER()} run`);
        this.input.set_value("");
      } catch (e) { this.note = String(e?.message ?? e); }
      finally { this.busy = false; cx.notify(); }
    });
  }

  stop() { if (this.state?.phase === "recording") exec("touch", [STOP()]); }

  // The next meeting began in the same recording: the one before it gets its own notes.
  split() { if (this.state?.phase === "recording") exec("touch", [SPLIT()]); }

  // The watcher service reads settings.json on every poll, so the change applies within seconds.
  toggleAuto(cx) {
    cx.spawn(async (cx) => {
      try {
        const raw = (await readTextFile(SETTINGS())) ?? "{}";
        const cfg = JSON.parse(raw);
        cfg.auto_zoom = !(cfg.auto_zoom ?? true);
        await writeTextFile(SETTINGS(), JSON.stringify(cfg, null, 2) + "\n", raw);
        this.cfg = cfg;
      } catch (e) { this.note = String(e?.message ?? e); }
      cx.notify();
    });
  }

  // Opens an omp agent in its own space, with the notes and the transcript of one meeting to
  // read. Then you can ask it about the meeting by typing, or with voice mode.
  ask(path) {
    const base = path.split("/").pop(), dir = path.slice(0, -base.length - 1);
    const name = `Meeting: ${describe(base).title}`;
    const open = spaces().find((s) => s.name === name && !s.machine);
    if (open) return run("space.select", { id: open.id });
    run("space.new", {
      name, folder: dir, machine: "", argv: ["omp"],
      task: `I will ask you questions about one meeting that I recorded. Read the notes in ${path} and the full transcript in ${dir}/transcripts/${base}. Then say in one sentence that you are ready. In the transcript, "Me" is me and "Them" is everyone else on the call. Answer from the transcript, and give the time stamp when it helps. If the transcript does not say, tell me that. The transcript has speech recognition errors, so check a doubtful word against the context.`,
    });
  }

  meter(label, level, color, t) {
    return h_flex().gap(8).items_center()
      .child(div().w(40).text_size(11).text_color(t.dim).child(label))
      .child(div().w(150).h(6).rounded(3).bg(t.raised).child(div().h_full().rounded(3).bg(color).w(Math.round(1.5 * Math.min(100, level * 100)))));
  }

  render(cx) {
    const t = theme(), s = this.state, on = this.live(), recording = s?.phase === "recording";
    const header = h_flex().h(42).flex_none().px(14).gap(8).items_center().border_b(1).border_color(t.border)
      .child(div().font_semibold().child("Meetings"))
      .child(div().flex_1().min_w(0).truncate().text_right().text_size(12).text_color(t.dim)
        .child(recording ? `${s.segments} sentences, ${s.words} words` : ""));
    const root = v_flex().id("meetings").size_full().min_h(0).rounded(10).overflow_hidden().bg(t.background)
      .border_1().border_color(t.border).text_color(t.foreground).text_size(13).child(header);

    const label = !s || s.phase === "done" || s.phase === "error" ? "Record"
      : recording ? "Stop" : s.phase === "finishing" ? "Finishing…" : "Writing…";
    const color = recording ? t.ansi1 : on ? t.dim : t.accent;
    const button = div().id("meeting-toggle").size(104).rounded(52).flex().items_center().justify_center().flex_none()
      .border_2().border_color(color).bg(color + "22")
      .when(!on || recording, (e) => e.cursor_pointer().hover((h) => h.bg(color + "33")).on_click((_e, cx) => (recording ? this.stop() : this.start(cx))))
      .child(v_flex().items_center().gap(6)
        .child(div().w(22).h(22).rounded(recording ? 4 : 11).bg(color))
        .child(div().text_size(12).text_color(color).child(this.busy ? "…" : label)));

    const status = v_flex().items_center().gap(8).px(14)
      .when(on, (e) => e.child(div().text_size(20).font_semibold().child(clock(s.elapsed))))
      .when(recording, (e) => e.child(this.meter("You", s.levels.me, t.accent, t)).child(this.meter("Them", s.levels.them, t.done, t))
        .child(h_flex().gap(8).items_center()
          .when((s.parts ?? 1) > 1, (r) => r.child(div().text_size(11).text_color(t.dim).child(`Meeting ${s.parts} of this recording`)))
          .child(div().id("meeting-split").px(10).py(3).rounded(7).border_1().border_color(t.border).text_size(11).cursor_pointer()
            .hover((h) => h.bg(t.hover)).on_click(() => this.split()).child("Next meeting"))))
      .when(s?.phase === "finishing", (e) => e.child(div().text_size(12).text_color(t.blocked)
        .child(`Writing down the rest: ${s.pending} sentence${s.pending === 1 ? "" : "s"} left`)))
      .when(s?.phase === "writing", (e) => e.child(div().text_size(12).text_color(t.blocked).child("Writing the notes…")))
      .when(s?.phase === "done" && Boolean(s.notes), (e) => e.child(v_flex().items_center().gap(6)
        .child(div().text_size(12).text_color(t.done).child("Notes saved"))
        .child(h_flex().gap(6)
          .child(div().id("meeting-open").px(12).py(4).rounded(7).border_1().border_color(t.border).text_size(12).cursor_pointer()
            .hover((h) => h.bg(t.hover)).on_click(() => exec("xdg-open", [s.notes])).child("Open the notes"))
          .child(div().id("meeting-ask").px(12).py(4).rounded(7).bg(t.solid).text_color(t.solid_foreground).text_size(12).cursor_pointer()
            .on_click(() => this.ask(s.notes)).child("Ask about it")))))
      .when(Boolean(s?.error), (e) => e.child(div().text_size(11).text_color(t.ansi1).child(s.error)))
      .when(Boolean(s?.warning), (e) => e.child(div().text_size(11).text_color(t.blocked).child(s.warning)))
      .when(Boolean(this.note), (e) => e.child(div().text_size(11).text_color(t.ansi1).child(this.note)));

    const title = div().id("meeting-title").w_full().h(32).px(10).flex().items_center().rounded(8).border_1()
      .border_color(this.typing ? t.accent : t.border).cursor_text().on_mouse_down("left", (_e, cx) => cx.stop_propagation())
      .child(Input.new(this.input).h_full().text_size(12).text_color(t.foreground));

    const tail = v_flex().flex_none().px(14).py(8).gap(6).border_t(1).border_color(t.border)
      .child(div().text_size(11).font_semibold().text_color(t.dim).child("LATEST"))
      .children((s?.tail ?? []).map((m, i) => h_flex().id(`mt-${i}`).gap(6).items_start().text_size(12)
        .child(div().w(34).flex_none().text_color(m.who === "me" ? t.accent : t.done).child(m.who === "me" ? "You" : "Them"))
        .child(div().flex_1().min_w(0).text_color(t.foreground).child(m.text))))
      .when(!(s?.tail ?? []).length, (e) => e.child(div().text_size(12).text_color(t.dim).child("Nothing written down yet.")));

    const auto = this.cfg?.auto_zoom ?? true;
    const [watching, watchColor] = !this.watch ? ["The watcher is not running.", t.ansi1] : !auto ? ["Off", t.dim]
      : this.watch.zoom ? ["Zoom call detected", t.done] : ["Waiting for a Zoom call", t.dim];
    const autoRow = h_flex().id("meeting-auto").flex_none().px(14).py(10).gap(10).items_center().border_t(1).border_color(t.border)
      .cursor_pointer().on_click((_e, cx) => this.toggleAuto(cx))
      .child(div().w(34).h(18).rounded(9).flex().items_center().pl(auto ? 18 : 2).flex_none().bg(auto ? t.accent : t.raised)
        .child(div().w(14).h(14).rounded(7).bg(auto ? t.background : t.dim)))
      .child(v_flex().flex_1().min_w(0)
        .child(div().text_size(12).child("Record Zoom calls automatically"))
        .child(div().text_size(11).text_color(watchColor).child(watching)));

    const past = v_flex().id("meeting-list").flex_1().min_h(0).overflow_y_scrollbar().px(8).py(8).gap(2).border_t(1).border_color(t.border)
      .child(div().px(6).pb(4).text_size(11).font_semibold().text_color(t.dim).child("PAST MEETINGS"))
      .children(this.files.map((name) => {
        const d = describe(name), path = `${this.folder}/${name}`, picked = this.selected === name;
        const small = (id, label, onClick, solid) => div().id(id).px(10).py(4).rounded(7).text_size(12).cursor_pointer()
          .when(solid, (e) => e.bg(t.solid).text_color(t.solid_foreground))
          .when(!solid, (e) => e.border_1().border_color(t.border).hover((h) => h.bg(t.hover)))
          .on_click(onClick).child(label);
        return v_flex().id(`mf-${name}`).gap(4)
          .child(h_flex().id(`mr-${name}`).px(6).py(5).gap(8).rounded(6).cursor_pointer()
            .when(picked, (e) => e.bg(t.selected)).hover((h) => h.bg(t.hover))
            .on_click((_e, cx) => { this.selected = picked ? null : name; cx.notify(); })
            .child(div().w(76).flex_none().text_size(11).text_color(t.dim).child(d.when))
            .child(div().flex_1().min_w(0).truncate().child(d.title)))
          .when(picked, (e) => e.child(h_flex().gap(6).px(6).pb(6)
            .child(small(`ma-${name}`, "Ask about it", () => this.ask(path), true))
            .child(small(`mo-${name}`, "Open notes", () => exec("xdg-open", [path])))
            .child(small(`mt-${name}`, "Transcript", () => exec("xdg-open", [`${this.folder}/transcripts/${name}`])))));
      }))
      .when(!this.files.length, (e) => e.child(div().px(6).text_size(12).text_color(t.dim)
        .child("No meetings yet. Notes go to ~/meetings.")));

    return root
      .child(v_flex().flex_none().items_center().gap(14).py(18).px(14)
        .when(!on, (e) => e.child(title))
        .child(button).child(status))
      .when(on, (e) => e.child(tail))
      .child(autoRow)
      .child(past);
  }
}
