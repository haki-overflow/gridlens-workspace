// Panels: project tree, properties, output.
// Sections follow the order of the files this one replaced; search for '// ----'.
import { TAP, TEACH_MAX, VIEWS, addBus, clearMessages, addLine, delBus, delLine, editBus, editLine, getState, isOpen, isStale, liveAnswer, liveShown, slideBus, toggleBreaker, DC_TECHS, MOTOR_SIZE, PULSES, STARTERS, isDc, converterPatch, showHarmonics, cablePatch, cableTypes, isCable, navigate, startMotor, navigateView, onLive, setState, subscribe, viewOf, type CaseData, type Controls, type DcState, type Rec, type Settings, type State } from "./app";
import { h } from "./ui";

// ---- nav ---------------------------------------------------------------

// Workflow list: six steps in plain words, each with a one-line hint and a
// status mark (locked until the first Run, ready, or out of date). It
// replaces the project tree; buses and branches are chosen on the diagram or
// in the "Edit:" selector of the Properties panel.
export function mountNav(el: HTMLElement): void {
  const box = h("div", "flow");
  const caseCard = h("div", "flow-case");
  const list = h("nav", "flow-list");
  list.setAttribute("aria-label", "Workflow");
  box.append(caseCard, list);
  el.append(box);

  const mark = (s: State, v: (typeof VIEWS)[number]): [string, string] => {
    if (!v.needsRun) return ["", ""];
    if (v.id === "working" && (s.case?.bus.length ?? 0) > TEACH_MAX) return [`Up to ${TEACH_MAX} buses`, "locked"];
    if (!s.results) return ["Run first", "locked"];
    return isStale(s) ? ["Out of date", "stale"] : ["Ready", "ok"];
  };

  const paint = (s: State) => {
    const c = s.case;
    const [sol, cls] = (!s.results || isStale(s)) && liveShown(s) ? ["Live load flow", "ok"]
      : !s.results ? ["Not solved yet", "locked"]
      : isStale(s) ? ["Results out of date", "stale"] : ["Solved", "ok"];
    caseCard.replaceChildren(h("div", "cname", c ? c.name : "No case"),
      h("div", "cmeta", c ? `${c.bus.length} buses, ${c.lines.length} branches` : ""),
      h("div", `cstat ${cls}`, sol));
    const active = viewOf(s.activeDoc)?.view.id;
    list.replaceChildren(...VIEWS.map((v, i) => {
      const [txt, mcls] = mark(s, v);
      const b = h("button", `flow-item${v.id === active ? " on" : ""}${mcls === "locked" ? " locked" : ""}`);
      b.type = "button";
      if (v.id === active) b.setAttribute("aria-current", "page");
      b.append(h("span", "num", String(i + 1)),
        (() => {
          const t = h("span", "txt");
          t.append(h("span", "lbl", v.label), h("span", "hint", v.hint));
          return t;
        })(),
        h("span", `mark ${mcls}`, txt));
      b.addEventListener("click", () => navigateView(v.id));
      return b;
    }));
  };
  subscribe(paint);
  onLive(() => paint(getState()));
  paint(getState());
}

// ---- props -------------------------------------------------------------

// Properties panel: a grouped property grid (label left, input right, unit
// suffix). Edits change the case, so results go STALE until the next Run.

const num = (v: unknown, d = 4) => (typeof v === "number" ? v.toFixed(d) : v == null ? "-" : String(v));

function group(title: string, open = true): [HTMLDetailsElement, HTMLElement] {
  const d = h("details", "pgroup");
  d.open = open;
  d.append(h("summary", "", title));
  const body = h("div", "prows");
  d.append(body);
  return [d, body];
}

function row(label: string, input: HTMLElement, unit = ""): HTMLElement {
  const r = h("label", "prow");
  r.append(h("span", "pl", label), input, h("span", "pu", unit));
  return r;
}

function numInput(value: unknown, commit: (v: number) => void, digits = 4): HTMLInputElement {
  const i = h("input");
  i.type = "text";
  i.inputMode = "decimal";
  i.defaultValue = typeof value === "number" ? String(+value.toFixed(digits)) : "";
  i.addEventListener("change", () => {
    const v = Number(i.value.trim());
    if (i.value.trim() === "" || !Number.isFinite(v)) {
      i.classList.add("bad");
      i.title = "Enter a number.";
      return;
    }
    i.classList.remove("bad");
    i.defaultValue = i.value;
    commit(v);
  });
  return i;
}

function selectInput(options: string[], value: string, commit: (v: string) => void): HTMLSelectElement {
  const s = h("select");
  for (const o of options) s.append(new Option(o, o, false, o === value));
  s.addEventListener("change", () => commit(s.value));
  return s;
}

function labelledSelect(options: [string, string][], value: string, commit: (v: string) => void): HTMLSelectElement {
  const s = h("select");
  for (const [v, t] of options) s.append(new Option(t, v, false, v === value));
  s.addEventListener("change", () => commit(s.value));
  return s;
}

function checkInput(value: boolean, commit: (v: boolean) => void): HTMLInputElement {
  const i = h("input");
  i.type = "checkbox";
  i.checked = value;
  i.addEventListener("change", () => commit(i.checked));
  return i;
}

function editSettings(c: CaseData, patch: Partial<Settings>): void {
  setState({ case: { ...c, settings: { ...c.settings, ...patch } } });
}
/** The case as it is now: panel inputs may outlive the case they were built
 *  from (the panel is not rebuilt while a field has focus). */
const cur = (c: CaseData): CaseData => getState().case ?? c;

/** "+ Add bus" and "+ Add line", on every Properties page (a line added from a
 *  bus's page starts at that bus). */
function addActs(c: CaseData, from = 1): HTMLElement {
  const acts = h("div", "pacts");
  const to = from < c.bus.length ? from + 1 : Math.max(1, from - 1);
  acts.append(actionBtn("+ Add bus", () => {
    const now = cur(c);
    addBus(now);
    window.dispatchEvent(new CustomEvent("gl:reveal", { detail: now.bus.length }));   // the new bus
  }),
    actionBtn("+ Add line", () => addLine(cur(c), from, to)));
  return acts;
}

function actionBtn(label: string, fn: () => void, danger = false): HTMLElement {
  const b = h("button", `pbtn${danger ? " danger" : ""}`, label);
  b.type = "button";
  b.addEventListener("click", fn);
  return b;
}

function readonly(pairs: [string, string, string?][]): HTMLElement {
  const box = h("div", "prows");
  for (const [k, v, u] of pairs) {
    const r = h("div", "prow ro");
    r.append(h("span", "pl", k), h("span", "pv", v), h("span", "pu", u ?? ""));
    box.append(r);
  }
  return box;
}

function projectPanel(c: CaseData): HTMLElement {
  const box = h("div", "props");
  const st = c.settings;
  const [g1, b1] = group("Project");
  b1.append(row("Case", Object.assign(h("input"), { value: c.name, readOnly: true })),
    row("Buses / branches", Object.assign(h("input"), { value: `${c.bus.length} / ${c.lines.length}`, readOnly: true })));
  const [g2, b2] = group("Study settings");
  b2.append(
    row("Method", selectInput(["Newton-Raphson", "Fast Decoupled", "Gauss-Seidel"], st.method,
      (v) => editSettings(cur(c), { method: v }))),
    row("Tolerance", numInput(st.tol, (v) => editSettings(cur(c), { tol: v }), 12), "pu"),
    row("Base", numInput(st.base, (v) => editSettings(cur(c), { base: v }), 2), "MVA"),
    row("V min", numInput(st.vmin, (v) => editSettings(cur(c), { vmin: v }), 3), "pu"),
    row("V max", numInput(st.vmax, (v) => editSettings(cur(c), { vmax: v }), 3), "pu"),
    row("Data units", labelledSelect([["pu", "Per unit"], ["actual", "MW, kV, Ω"]], st.units ?? "pu",
      (v) => editSettings(cur(c), { units: v as Settings["units"] }))),
    row("Frequency", numInput(st.freq ?? 50, (v) => editSettings(cur(c), { freq: v }), 0), "Hz"));
  const [g3, b3] = group("Advanced", false);
  b3.append(
    row("Generator Q limits", checkInput(st.qlim, (v) => editSettings(cur(c), { qlim: v }))),
    row("Transformer taps", checkInput(st.taps, (v) => editSettings(cur(c), { taps: v }))),
    row("Bus shunts", checkInput(st.shunts, (v) => editSettings(cur(c), { shunts: v }))),
    row("Initial guess", labelledSelect([["flat", "Flat (1∠0°)"], ["setpoint", "Set-points"]],
      st.init ?? "flat", (v) => editSettings(cur(c), { init: v }))),
    row("Auto fallback", checkInput(st.fallback ?? true, (v) => editSettings(cur(c), { fallback: v }))));
  box.append(g1, g2, g3, addActs(c), h("div", "empty", "Pick a bus or line above, or click it on the diagram, to edit it."));
  return box;
}

/** Live mode: a slider for one value of bus i (Pd, Pg or the solar peak), from 0 to twice
 *  its value (at least 1 pu or base MVA). Each step is solved at once; the
 *  drag is one undo step. field is the value's text box, kept in step. */
function slider(c: CaseData, i: number, key: "Pd" | "Pg" | "Solar", label: string, field: HTMLInputElement): HTMLElement {
  const actual = c.settings.units === "actual";
  const toMW = actual ? 1 : c.settings.base;
  const v0 = Number(c.bus[i]?.[key]) || 0;
  const hi = Math.max(2 * Math.abs(v0), actual ? c.settings.base : 1);
  const r = h("input", "pslide");
  r.type = "range";
  r.min = "0";
  r.max = String(hi);
  r.step = String(hi / 200);
  r.value = String(Math.max(v0, 0));
  r.dataset.testid = `slide-${key}`;
  const name = h("span", "pl");
  const show = (v: number) => { name.textContent = `${label} ${(v * toMW).toFixed(1)} MW`; };
  show(v0);
  let start: CaseData | null = null;
  const step = (done: boolean) => {
    start ??= cur(c);
    const v = Number(r.value);
    show(v);
    field.value = field.defaultValue = String(+v.toFixed(4));
    slideBus(start, i, { [key]: v }, done);
    if (done) start = null;
  };
  r.addEventListener("input", () => step(false));
  r.addEventListener("change", () => step(true));
  r.title = `Drag to change ${key === "Solar" ? "the solar peak" : key}: the diagram follows at once`;
  const row = h("label", "prow pslide-row");
  row.append(name, r);
  return row;
}

/** A read-only line that follows the live answers while it is on screen
 *  (the panel itself is not rebuilt for every answer). */
function liveLine(text: (ctl: Controls | undefined) => string): HTMLInputElement {
  const out = Object.assign(h("input"), { readOnly: true });
  const put = () => { out.value = text(liveAnswer()?.controls); };
  put();
  const stop = onLive(() => { if (!out.isConnected) stop(); else put(); });
  return out;
}

/** Tap position as a step number from the middle (1.0). */
const tapStep = (a: number) => Math.round((a - 1) / TAP.step);
const TAP_STEPS = Math.round((TAP.max - 1) / TAP.step);

/** Tap changer of branch i: which end it holds, at what voltage, and where the tap is now. */
function tapGroup(c: CaseData, i: number, s: State): HTMLElement {
  const l = c.lines[i] ?? {};
  const ctrl = Number(l.Ctrl) || 0;
  const [g, body] = group("Tap changer (on load)");
  const hold = labelledSelect([["0", "Off (fixed tap)"], [String(l.From), `Bus ${l.From} (From)`],
    [String(l.To), `Bus ${l.To} (To)`]], String(ctrl), (v) => editLine(cur(c), i, { Ctrl: Number(v) }));
  hold.dataset.testid = "tap-ctrl";
  hold.title = "The bus whose voltage the tap changer holds. It moves the tap a step at a time between "
    + `${TAP.min} and ${TAP.max} (${TAP.step * 100} % a step) until that bus is within 0.01 pu of the target.`;
  const vr = numInput(l.Vref ?? 1.0, (v) => editLine(cur(c), i, { Vref: v }), 3);
  vr.dataset.testid = "tap-vref";
  body.append(row("Holds", hold), row("Target V", vr, "pu"));
  if (ctrl && s.live) {
    const tap = (ctl: Controls | undefined) => ctl?.taps[i] ?? null;
    const now = liveLine((ctl) => { const a = tap(ctl); return a === null ? "-" : a.toFixed(4); });
    now.dataset.testid = "tap-now";
    const pos = liveLine((ctl) => {
      const a = tap(ctl);
      if (a === null) return "-";
      const k = tapStep(a);
      return a <= TAP.min + 1e-9 || a >= TAP.max - 1e-9 ? `${k > 0 ? "+" : ""}${k}, at the end` : `${k > 0 ? "+" : ""}${k} of ±${TAP_STEPS}`;
    });
    body.append(row("Tap now", now, "ratio"), row("Step", pos));
  }
  return g;
}

/** Switched capacitor bank (or reactor) at bus i, PQ buses only. */
function bankGroup(c: CaseData, i: number, s: State): HTMLElement {
  const b = c.bus[i] ?? {};
  const size = Number(b.Bank) || 0;
  const [g, body] = group("Switched bank", size !== 0);
  const actual = c.settings.units === "actual";
  const f = numInput(b.Bank ?? 0, (v) => editBus(cur(c), i, { Bank: v }));
  f.dataset.testid = "bank";
  f.title = "A capacitor bank that switches itself in steps: in when the bus falls below 0.98 pu, out above "
    + "1.02 pu. Positive = capacitor (raises the voltage), negative = reactor. Size at 1 pu voltage.";
  body.append(row("Size", f, actual ? "MVAr" : "pu"));
  if (b.Type !== "PQ") body.append(h("p", "cap", "Only acts on a PQ bus: a generator holds this voltage."));
  else if (size && s.live) {
    const now = liveLine((ctl) => {
      const n = ctl?.steps[i];
      return n === null || n === undefined ? "-" : `${n} of ${ctl!.of}`;
    });
    now.dataset.testid = "bank-now";
    body.append(row("In now", now, "steps"));
  }
  return g;
}

/** Induction motor at bus i: its size, its starter and Start (motors.py). */
function motorGroup(c: CaseData, i: number, s: State): HTMLElement {
  const b = c.bus[i] ?? {};
  const size = Number(b.Motor) || 0;
  const [g, body] = group("Motor", size > 0);
  const actual = c.settings.units === "actual";
  const f = numInput(b.Motor ?? 0, (v) => editBus(cur(c), i, { Motor: v }));
  f.dataset.testid = "motor-size";
  f.title = "An induction motor to start: its rated output. The load flow and Run leave it out (a motor that is "
    + "already running belongs in Pd); Start shows what its start does to the voltages.";
  const st = labelledSelect(STARTERS, String(b.Starter ?? "") || "DOL", (v) => editBus(cur(c), i, { Starter: v }));
  st.dataset.testid = "motor-starter";
  st.title = "Direct on line: the full starting current, about 6 x rated. Star-delta: a third of it, and a third of "
    + "the torque. Autotransformer at 65 %: 0.42 of both.";
  body.append(row("Rated output", f, actual ? "MW" : "pu"), row("Starter", st));
  const on = s.motor?.bus === i;
  const go = actionBtn(on ? "Stop showing the start" : size > 0 ? "Start the motor" : "Add a motor and start it", () => {
    if (on) return startMotor(null);
    if (size > 0) return startMotor(i);
    editBus(cur(c), i, { Motor: actual ? MOTOR_SIZE * c.settings.base : MOTOR_SIZE }, { motor: { bus: i }, fault: null });
  });
  go.dataset.testid = "motor-start";
  body.append(go);
  return g;
}

/** Converter load at bus i: how much of the load it draws, its pulse number, and the harmonics (harmonics.py). */
function convGroup(c: CaseData, i: number, s: State): HTMLElement {
  const b = c.bus[i] ?? {};
  const size = Number(b.Conv) || 0;
  const [g, body] = group("Converter", size > 0);
  const actual = c.settings.units === "actual";
  const f = numInput(b.Conv ?? 0, (v) => editBus(cur(c), i, { Conv: v }));
  f.dataset.testid = "conv-size";
  f.title = "How much of this bus's load (Pd) is drawn through a converter: a rectifier, a drive, a magnet power "
    + "supply. It is part of Pd, not extra, so the load flow does not change; it feeds harmonic currents into the network.";
  const pl = labelledSelect(PULSES.map((p) => [p, `${p}-pulse`] as [string, string]), Number(b.Pulse) === 12 ? "12" : "6",
    (v) => editBus(cur(c), i, { Pulse: Number(v) }));
  pl.dataset.testid = "conv-pulse";
  pl.title = "6-pulse: harmonics 5, 7, 11, 13 ... 12-pulse (two bridges behind a phase-shifting transformer): the 5th "
    + "and 7th cancel, 11, 13, 23, 25 ... are left.";
  body.append(row("Converter load", f, actual ? "MW" : "pu"), row("Pulses", pl));
  const go = actionBtn(s.harm ? "Stop showing the harmonics" : size > 0 ? "Show the harmonics" : "Add a converter and show the harmonics", () => {
    if (s.harm) return showHarmonics(false);
    if (size > 0) return showHarmonics(null);
    editBus(cur(c), i, converterPatch(c, b), { harm: { order: null }, fault: null, motor: null });
  });
  go.dataset.testid = "conv-show";
  body.append(go);
  return g;
}

/** UPS / backup supply at bus i: hours it carries the load (reliability.py). */
function upsGroup(c: CaseData, i: number): HTMLElement {
  const b = c.bus[i] ?? {};
  const hours = Number(b.Ups) || 0;
  const [g, body] = group("Backup supply (UPS)", hours > 0);
  const f = numInput(b.Ups ?? 0, (v) => editBus(cur(c), i, { Ups: v > 0 ? v : null }), 2);
  f.dataset.testid = "ups-hours";
  f.title = "A UPS (battery) or standby generator: how many hours it carries this bus's whole load when the supply "
    + "is lost. 0 = none. Only the reliability study uses it.";
  const acts = h("div", "pacts");
  acts.append(actionBtn("Reliability of supply", () => navigate("reliability")));
  body.append(row("Carries the load for", f, "h"), acts);
  return g;
}

/** A branch's failure rate and repair time (reliability.py); empty = typical for its kind. */
function relGroup(c: CaseData, i: number): HTMLElement {
  const l = c.lines[i] ?? {};
  const given = Number.isFinite(Number(l.Fail)) && l.Fail !== null && l.Fail !== undefined && l.Fail !== "";
  const [g, body] = group("Reliability", given);
  const blank = (k: string) => (v: number) => editLine(cur(c), i, { [k]: v });
  const fail = numInput(l.Fail, blank("Fail"), 3), rep = numInput(l.Repair, blank("Repair"), 1);
  fail.placeholder = rep.placeholder = "typical";
  fail.dataset.testid = "rel-fail";
  rep.dataset.testid = "rel-repair";
  fail.title = "How often it fails, per year. Empty = a typical value for its kind (line, cable, transformer).";
  rep.title = "Mean time to repair it, in hours. Cables take days (the fault has to be found and jointed).";
  body.append(row("Failures", fail, "/yr"), row("Repair time", rep, "h"));
  return g;
}

/** A cable's type and length (cables.py): picking either fills R, X, B and Rate. */
function cableGroup(c: CaseData, i: number): HTMLElement {
  const l = c.lines[i] ?? {};
  const [g, body] = group("Cable");
  const type = h("select");
  type.dataset.testid = "cable-type";
  type.append(new Option(String(l.Cable ?? "(choose a type)"), String(l.Cable ?? ""), true, true));
  cableTypes().then((ts) => {
    type.replaceChildren(...(l.Cable ? [] : [new Option("(choose a type)", "", true, true)]),
      ...ts.map((t) => new Option(`${t.name}  (${t.amps} A)`, t.name, false, t.name === l.Cable)));
  }).catch(() => {});
  const km = numInput(l.Km ?? 2, () => apply(), 3);
  km.dataset.testid = "cable-km";
  const apply = () => {
    const len = Number(km.value);
    if (!type.value || !(len > 0)) return;
    void cablePatch(cur(c), Number(l.From), type.value, len).then((p) => editLine(cur(c), i, p));
  };
  type.addEventListener("change", apply);
  type.title = "Typical copper XLPE cables (catalogue figures; check the maker's data sheet). Picking one fills R, X, "
    + "B and Rate for the length below, on this bus's base kV.";
  body.append(row("Type", type), row("Length", km, "km"));
  return g;
}

function busPanel(c: CaseData, i: number, s: State): HTMLElement {
  const b = c.bus[i] ?? {};
  const box = h("div", "props");
  const [g, body] = group(`Bus ${i + 1}`);
  const ed = (k: string) => (v: number) => editBus(cur(c), i, { [k]: v });
  const pg = numInput(b.Pg, ed("Pg")), pd = numInput(b.Pd, ed("Pd")), sun = numInput(b.Solar ?? 0, ed("Solar"));
  sun.dataset.testid = "solar-peak";
  sun.title = "Solar panels at this bus: what they produce under a clear noon sky. Day in the toolbar shows it "
    + "follow the sun; the case as entered has no sun.";
  body.append(
    row("Type", selectInput(["Slack", "PV", "PQ"], String(b.Type ?? "PQ"), (v) => editBus(cur(c), i, { Type: v }))),
    row("V setpoint", numInput(b.V, ed("V")), "pu"),
    row("Pg", pg, "pu"),
    row("Qg", numInput(b.Qg, ed("Qg")), "pu"),
    row("Pd", pd, "pu"),
    row("Qd", numInput(b.Qd, ed("Qd")), "pu"),
    row("Shunt Bs", numInput(b.Bs ?? 0, ed("Bs")), "pu"),
    row("Solar peak", sun, "pu"));
  if (s.live) {   // the Slack's Pg is an answer, not a set-point: no slider for it
    const [gl, bl] = group("Sliders");
    if (b.Type === "PV") bl.append(slider(c, i, "Pg", "Generator", pg));
    bl.append(slider(c, i, "Pd", "Load", pd));
    if (s.hour !== null || (Number(b.Solar) || 0) > 0) bl.append(slider(c, i, "Solar", "Solar peak", sun));
    box.append(gl);
  }
  box.prepend(g);
  box.append(bankGroup(c, i, s), motorGroup(c, i, s), convGroup(c, i, s), upsGroup(c, i));
  const acts = h("div", "pacts");
  acts.append(actionBtn(`Delete bus ${i + 1}`, () => delBus(cur(c), i), true));
  box.append(acts, addActs(c, i + 1));
  if (c.settings.qlim) {
    const [gq, bq] = group("Generator limits");
    bq.append(row("Q min", numInput(b.Qmin, ed("Qmin")), "pu"), row("Q max", numInput(b.Qmax, ed("Qmax")), "pu"));
    box.append(gq);
  }
  const r = s.results && !isStale(s) ? s.results : null;
  const res = r?.res[i] as Rec | undefined;
  if (res && r) {
    const [gs, bs] = group("Solution");
    gs.classList.add("psol");
    bs.append(readonly([
      ["|V|", num(res["V (pu)"]), "pu"], ["Angle", num(res["Angle (deg)"], 3), "deg"],
      ["P inj", num((res.P_inj as number) * r.base, 2), "MW"],
      ["Q inj", num((res.Q_inj as number) * r.base, 2), "MVAr"]]));
    box.append(gs);
  }
  return box;
}

/** A DC link (dclink.py): its power, technology, rating and loss, and what it does now. */
function dcGroups(c: CaseData, i: number, s: State): HTMLElement[] {
  const l = c.lines[i] ?? {};
  const actual = c.settings.units === "actual";
  const ed = (k: string) => (v: number) => editLine(cur(c), i, { [k]: v });
  const [g, body] = group(`DC link ${l.From}-${l.To}`);
  const p = numInput(l.Pdc ?? 0, ed("Pdc"));
  p.dataset.testid = "dc-power";
  p.title = "The power the link takes from the From bus and carries to the To bus. Negative: the other way.";
  const vsc = String(l.Tech ?? "").toUpperCase() === "VSC";
  const tech = labelledSelect(DC_TECHS, vsc ? "VSC" : "LCC", (v) => editLine(cur(c), i, { Tech: v }));
  tech.dataset.testid = "dc-tech";
  tech.title = "LCC: the classic thyristor link. Both ends draw reactive power, about half the power carried. "
    + "VSC: a transistor link that sets its reactive power itself at each end.";
  body.append(
    row("From bus", numInput(l.From, ed("From"), 0)),
    row("To bus", numInput(l.To, ed("To"), 0)),
    row("Power", p, actual ? "MW" : "pu"),
    row("Technology", tech),
    row("Rating", numInput(l.Rate ?? 0, ed("Rate"), 1), "MW"),
    row("DC line loss", numInput(l.DcLoss ?? 1, ed("DcLoss"), 2), "% at rating"));
  if (vsc) {
    body.append(row("Q into From bus", numInput(l.Qf ?? 0, ed("Qf")), actual ? "MVAr" : "pu"),
      row("Q into To bus", numInput(l.Qt ?? 0, ed("Qt")), actual ? "MVAr" : "pu"));
  }
  body.append(row("Kind", selectInput(["line", "trafo", "dc"], "dc", (v) => editLine(cur(c), i, { Kind: v }))));
  if (!s.live || isOpen(l)) return [g];
  const [gn, bn] = group("Now (live)");
  gn.classList.add("psol");
  const read = (id: string, text: (d: DcState) => string) => {
    const out = Object.assign(h("input"), { readOnly: true });
    out.dataset.testid = id;
    const put = () => { const d = liveAnswer()?.dc?.find((x) => x.k === i); out.value = d ? text(d) : "-"; };
    put();
    const stop = onLive(() => { if (!out.isConnected) stop(); else put(); });
    return out;
  };
  bn.append(row("Taken at From", read("dc-from", (d) => d.p_from_mw.toFixed(2)), "MW"),
    row("Delivered at To", read("dc-to", (d) => d.p_to_mw.toFixed(2)), "MW"),
    row("Loss", read("dc-loss", (d) => d.loss_mw.toFixed(2)), "MW"),
    row("Q drawn, From", read("dc-qf", (d) => d.q_from_mvar.toFixed(2)), "MVAr"),
    row("Q drawn, To", read("dc-qt", (d) => d.q_to_mvar.toFixed(2)), "MVAr"));
  if (!vsc) {
    bn.append(row("Firing angle", read("dc-alpha", (d) => (d.alpha === undefined ? "-" : d.alpha.toFixed(1))), "deg"),
      row("Taps (rect / inv)", read("dc-taps", (d) => (d.tap_r === undefined ? "-" : `${d.tap_r.toFixed(3)} / ${d.tap_i!.toFixed(3)}`))),
      row("State", read("dc-state", (d) => (d.limited ? "limited" : "as set"))));
  }
  return [g, gn];
}

function linePanel(c: CaseData, i: number, s: State): HTMLElement {
  const l = c.lines[i] ?? {};
  const box = h("div", "props");
  if (isDc(l)) {
    box.append(...dcGroups(c, i, s));
    const [gb, bb] = group("Breaker");
    bb.append(row("State", Object.assign(h("input"), { readOnly: true, value: isOpen(l) ? "open (the link is off)" : "closed" })));
    const brk = actionBtn(isOpen(l) ? "Close breaker" : "Open breaker (switch the link off)", () => toggleBreaker(cur(c), i));
    brk.dataset.testid = "breaker";
    const acts = h("div", "pacts");
    acts.append(brk);
    bb.append(acts);
    const del = h("div", "pacts");
    del.append(actionBtn(`Delete DC link ${l.From}-${l.To}`, () => delLine(cur(c), i), true));
    box.append(gb, del, addActs(c));
    return box;
  }
  const cable = isCable(l);
  const [g, body] = group(`${l.Kind === "trafo" ? "Transformer" : cable ? "Cable" : "Line"} ${l.From}-${l.To}`);
  const ed = (k: string) => (v: number) => editLine(cur(c), i, { [k]: v });
  body.append(
    row("From bus", numInput(l.From, ed("From"), 0)),
    row("To bus", numInput(l.To, ed("To"), 0)),
    row("R", numInput(l.R, ed("R")), "pu"),
    row("X", numInput(l.X, ed("X")), "pu"),
    row("B charging", numInput(l.B, ed("B")), "pu"),
    row("Tap", numInput(l.Tap ?? 1, ed("Tap"), 3), "ratio"),
    row("Kind", selectInput(["line", "cable", "trafo", "dc"], l.Kind === "trafo" ? "trafo" : cable ? "cable" : "line",
      (v) => editLine(cur(c), i, { Kind: v }))));
  box.append(g);
  if (cable) box.append(cableGroup(c, i));
  box.append(relGroup(c, i));
  if (l.Kind === "trafo" || (Number(l.Ctrl) || 0) !== 0) box.append(tapGroup(c, i, s));
  // the breaker: open = the line is out of service; in live mode the overload relays then act
  const steps = s.live ? liveAnswer()?.cascade?.steps : undefined;
  const hit = steps?.find((x) => x.trip === i);
  const [gb, bb] = group("Breaker");
  bb.append(row("State", Object.assign(h("input"), { readOnly: true,
    value: isOpen(l) ? "open" : hit ? `tripped on overload (${hit.trip_pct!.toFixed(0)} %)` : "closed" })));
  const brk = actionBtn(isOpen(l) ? "Close breaker" : "Open breaker (trip)", () => toggleBreaker(cur(c), i));
  brk.dataset.testid = "breaker";
  const bacts = h("div", "pacts");
  bacts.append(brk);
  bb.append(bacts);
  box.append(gb);
  const acts = h("div", "pacts");
  acts.append(actionBtn(`Delete line ${l.From}-${l.To}`, () => delLine(cur(c), i), true));
  box.append(acts, addActs(c));
  const r = s.results && !isStale(s) ? s.results : null;
  const f = r?.flows[i] as Rec | undefined;
  if (f && r) {
    const k = r.base;
    const [gf, bf] = group("Flow");
    gf.classList.add("psol");
    bf.append(readonly([
      ["P from", num((f.P_ij as number) * k, 2), "MW"], ["Q from", num((f.Q_ij as number) * k, 2), "MVAr"],
      ["P to", num((f.P_ji as number) * k, 2), "MW"], ["Q to", num((f.Q_ji as number) * k, 2), "MVAr"],
      ["Loss", num((f.Loss_P as number) * k, 3), "MW"]]));
    box.append(gf);
  }
  return box;
}

/** "Edit:" selector: Project, any bus or any line, for use without the mouse. */
function editPicker(c: CaseData, sel: State["selection"]): HTMLElement {
  const r = h("label", "pedit");
  const opts: [string, string][] = [["project", "Project settings"]];
  c.bus.forEach((b, i) => opts.push([`bus:${i}`, `Bus ${i + 1}${b.Type ? `  (${String(b.Type)})` : ""}`]));
  c.lines.forEach((l, i) => opts.push([`branch:${i}`, `${isDc(l) ? "DC link" : "Line"} ${l.From}-${l.To}`]));
  const s = h("select");
  for (const [v, t] of opts) s.append(new Option(t, v, false, v === (sel ? `${sel.kind}:${sel.index}` : "project")));
  s.addEventListener("change", () => {
    if (s.value === "project") setState({ selection: null });
    else {
      const [kind, i] = s.value.split(":");
      setState({ selection: { kind: kind as "bus" | "branch", index: Number(i) } });
    }
  });
  r.append(h("span", "pl", "Edit"), s);
  return r;
}

let lastKey = "";

/** Repaint the panel. Edits keep the field being typed in: the panel is only
 *  rebuilt when the selection changes or no field inside it has focus. */
export function paintProps(el: HTMLElement, s: State): void {
  const c = s.case;
  if (!c) {
    el.replaceChildren(h("div", "empty", "No case loaded."));
    return;
  }
  const sel = s.selection;
  // a line's breaker state is part of the key: its button keeps the focus, and the panel must still follow
  const brk = sel?.kind === "branch" && c.lines[sel.index] ? `:${isOpen(c.lines[sel.index]!)}:`
    + `${!!(s.live && liveAnswer()?.cascade?.steps.some((x) => x.trip === sel.index))}`
    : sel?.kind === "bus" ? `:${s.motor?.bus === sel.index}:${!!s.harm}` : "";   // so is a bus's motor start, and the harmonics (their buttons)
  const key = sel ? `${sel.kind}:${sel.index}:${c.bus.length}:${c.lines.length}:${c.settings.qlim}${brk}` : `project:${c.settings.qlim}`;
  const onBrk = (document.activeElement as HTMLElement | null)?.dataset?.testid === "breaker";
  // a slider held down counts as focused (not every browser focuses one on click)
  const focused = el.contains(document.activeElement) && document.activeElement !== el
    || !!el.querySelector(".pslide:active");
  const stale = !!s.results && isStale(s);
  if (focused && key === lastKey) {
    el.querySelector(".props")?.classList.toggle("stale", stale);
    return;
  }
  lastKey = key;
  const box = !sel ? projectPanel(c)
    : sel.kind === "bus" ? busPanel(c, sel.index, s) : linePanel(c, sel.index, s);
  box.prepend(editPicker(c, sel));
  if (stale) {
    box.classList.add("stale");
    box.append(h("div", "empty", "Results are stale: press Run (F5)."));
  }
  el.replaceChildren(box);
  if (onBrk) el.querySelector<HTMLElement>("[data-testid=breaker]")?.focus();   // keyboard users stay on the button
}

export { getState };

// ---- output ------------------------------------------------------------

// Output panel: the message log. Collapsed to one line by default (the latest
// message stays visible); it opens when you click it or when something goes
// wrong. Reports and the N-1 table live in their own views.
const OUT_KEY = "gridlens.out.open";

function messages(s: State): HTMLElement[] {
  if (!s.messages.length) return [h("div", "empty", "No messages yet.")];
  return s.messages.map((m) => {
    const d = h("div", `msg ${m.level}`);
    d.append(h("span", "t", m.t), document.createTextNode(m.text));
    return d;
  });
}

export function mountOutput(tabs: HTMLElement, body: HTMLElement): void {
  const root = tabs.closest(".ws") as HTMLElement | null;
  let open = false;
  try {
    open = localStorage.getItem(OUT_KEY) === "1";
  } catch {
    /* ignore */
  }
  const title = h("div", "tab active", "Messages");
  title.setAttribute("role", "tab");
  const last = h("div", "out-last");
  const toggle = h("button", "out-toggle", "");
  toggle.type = "button";
  const clear = h("button", "out-toggle", "Clear");
  clear.type = "button";
  clear.title = "Empty the message log";
  clear.addEventListener("click", (e) => { e.stopPropagation(); clearMessages(); });
  tabs.append(title, last, clear, toggle);
  const apply = () => {
    root?.classList.toggle("out-collapsed", !open);
    toggle.textContent = open ? "Hide ▾" : "Show ▴";
    toggle.title = open ? "Collapse the message log" : "Open the message log";
    try {
      localStorage.setItem(OUT_KEY, open ? "1" : "0");
    } catch {
      /* ignore */
    }
  };
  const set = (v: boolean) => { open = v; apply(); };
  toggle.addEventListener("click", () => set(!open));
  tabs.addEventListener("click", (e) => { if (e.target === tabs || e.target === last) set(!open); });
  apply();

  let shown = -1;
  const paint = (s: State) => {
    const m = s.messages[s.messages.length - 1];
    last.textContent = m ? `${m.t}  ${m.text}` : "";
    last.className = `out-last ${m?.level ?? ""}`;
    if (s.messages.length === shown) return;
    const first = shown < 0;
    shown = s.messages.length;
    body.replaceChildren(...messages(s));
    body.scrollTop = body.scrollHeight;
    if (!first && m?.level === "error" && !open) set(true);
  };
  subscribe(paint);
  paint(getState());
}

