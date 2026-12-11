// The Voice side panel: hands-free voice chat with the agent in the shown space.
// Start runs voice.py as the hc terminal "voice": it listens all the time, sends each sentence
// it hears to the agent, and speaks the agent's replies. Talking over a reply, or Skip, stops
// it. One voice session runs at a time, because there is one microphone.

import { View, div, svg } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { agents, checking, exec, hc, home, layout, readTextFile, spaces, theme } from "herdr";

const PYTHON = () => `${home()}/.local/share/herdr-voice/venv/bin/python`;
const SKIP = () => `${home()}/.local/state/herdr-voice/skip`;
const SCRIPT = () => `${home()}/.config/herdr-app/mods/voice/voice.py`;
const STATE = () => `${home()}/.local/state/herdr-voice/state.json`;
const PHASES = {
  off: ["Voice mode is off", "dim"],
  loading: ["Loading the speech model…", "dim"],
  listening: ["Listening. Talk when you are ready.", "done"],
  hearing: ["Hearing you…", "accent"],
  transcribing: ["Writing down what you said…", "accent"],
  waiting: ["The agent is working…", "blocked"],
  speaking: ["The agent is talking…", "accent"],
  error: ["Voice mode stopped", "ansi1"],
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
  return Boolean(panel) && !panel.hidden && find(root, "panel-body")?.active === "voice";
}

export default class Voice extends View {
  init(_props, cx) {
    this.state = null; this.busy = false; this.note = null;
    if (checking()) return;
    cx.timer.every(500, (cx) => this.poll(cx));
  }

  // The agent this panel talks to: the focused agent of the shown local space, else its first.
  target() {
    const space = spaces().find((s) => s.active && !s.machine);
    const list = space ? agents().filter((a) => a.space === space.id) : [];
    return { space, agent: list.find((a) => a.focused) ?? list[0] ?? null };
  }

  poll(cx) {
    if (this.reading || !shown()) return;
    this.reading = true;
    cx.spawn(async (cx) => {
      try {
        const raw = await readTextFile(STATE());
        const s = raw ? JSON.parse(raw) : null;
        // A state that stopped beating belongs to a helper that is gone.
        this.state = s && (s.phase === "off" || s.phase === "error" || Date.now() / 1000 - s.beat < 5) ? s : null;
      } catch { this.state = null; }
      finally { this.reading = false; cx.notify(); }
    });
  }

  live() { return this.state && this.state.phase !== "off" && this.state.phase !== "error"; }

  toggle(cx) {
    if (this.busy) return;
    const { agent } = this.target(), on = this.live();
    if (!on && !agent) return;
    this.busy = true; this.note = null;
    cx.notify();
    cx.spawn(async (cx) => {
      try {
        if (on) await hc(["kill", "voice"]);
        else {
          await hc(["kill", "voice"]);
          const out = await hc(["run", "--bg", "--rm", "--no-parent", "--name", "voice", "--cwd", home(), "--", PYTHON(), SCRIPT(), agent.address]);
          if (out.code !== 0) throw new Error((out.stderr || out.stdout).trim());
        }
      } catch (e) { this.note = String(e?.message ?? e); }
      finally { this.busy = false; cx.notify(); }
    });
  }

  render(cx) {
    const t = theme(), s = this.state, on = this.live(), { space, agent } = this.target();
    const other = on && s.terminal !== agent?.address ? agents().find((a) => a.address === s.terminal) : null;
    const [label, tone] = s ? PHASES[s.phase] ?? [s.phase, "dim"] : ["Voice mode is off", "dim"];
    const color = t[tone] ?? t.dim;
    const header = h_flex().h(42).flex_none().px(14).gap(8).items_center().border_b(1).border_color(t.border)
      .child(div().font_semibold().child("Voice"))
      .child(div().flex_1().min_w(0).truncate().text_right().text_size(12).text_color(t.dim)
        .child(on ? (other ? `on for ${other.space_name}` : space?.name ?? "") : space?.name ?? ""));
    const root = v_flex().id("voice").size_full().min_h(0).rounded(10).overflow_hidden().bg(t.background)
      .border_1().border_color(t.border).text_color(t.foreground).text_size(13).child(header);

    if (!on && !agent) {
      return root.child(div().p(14).text_size(12).text_color(t.dim).child("This space has no agent. Show a space with an omp agent to talk to it."));
    }

    const level = on ? Math.round((s.level ?? 0) * 100) : 0;
    const button = div().id("voice-toggle").size(132).rounded(66).flex().items_center().justify_center().flex_none().cursor_pointer()
      .border_2().border_color(on ? color : t.border).bg(on ? color + "22" : t.raised).hover((h) => h.bg(on ? color + "33" : t.hover))
      .on_click((_e, cx) => this.toggle(cx))
      .child(v_flex().items_center().gap(8)
        .child(svg("mods/voice/voice.svg").size(36).text_color(on ? color : t.foreground))
        .child(div().text_size(12).text_color(on ? color : t.dim).child(this.busy ? "…" : on ? "Stop" : "Start")));

    const status = v_flex().items_center().gap(8).px(14)
      .child(div().text_size(13).text_color(color).child(label))
      .child(div().w(160).h(4).rounded(2).bg(t.raised).child(div().h_full().rounded(2).bg(color).w(Math.round(1.6 * level))))
      .when(s?.phase === "speaking", (e) => e.child(div().id("voice-skip").px(12).py(4).rounded(7).border_1().border_color(t.border)
        .text_size(12).cursor_pointer().hover((h) => h.bg(t.hover)).on_click(() => exec("touch", [SKIP()])).child("Skip")))
      .when(on && s.echo_cancel === false, (e) => e.child(div().text_size(11).text_color(t.dim)
        .child("Echo cancel is not available. The mic pauses while the agent talks. Use Skip to stop it.")))
      .when(Boolean(s?.error), (e) => e.child(div().text_size(11).text_color(t.ansi1).child(s.error)))
      .when(Boolean(this.note), (e) => e.child(div().text_size(11).text_color(t.ansi1).child(this.note)));

    const log = v_flex().id("voice-log").flex_1().min_h(0).overflow_y_scrollbar().px(12).py(10).gap(8).border_t(1).border_color(t.border)
      .when(on && Boolean(s.partial), (e) => e.child(v_flex().gap(2)
        .child(div().text_size(11).font_semibold().text_color(t.accent).child("YOU · LIVE"))
        .child(div().text_size(12).italic().text_color(t.dim).child(s.partial))))
      .children((s?.log ?? []).slice().reverse().map((m, i) => v_flex().id(`vl-${i}`).gap(2)
        .child(div().text_size(11).font_semibold().text_color(m.who === "you" ? t.accent : t.dim).child(m.who === "you" ? "YOU" : m.cut ? "AGENT · CUT OFF" : "AGENT"))
        .child(div().text_size(12).text_color(t.foreground).child(m.text))))
      .when(!(s?.log ?? []).length, (e) => e.child(div().text_size(12).text_color(t.dim)
        .child("Start voice mode, then talk. A pause ends each message. Go on talking within a few seconds to add to it. Talk over the agent to stop it.")))

    return root.child(v_flex().flex_none().items_center().gap(14).py(20).child(button).child(status)).child(log);
  }
}
