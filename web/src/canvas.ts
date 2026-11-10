// Diagram canvas (D3).
// Sections follow the order of the files this one replaced; search for '// ----'.
import * as d3 from "d3";
import {
  ApiError, DAY_STEP, FAULT_KINDS, converterPatch, harmAnswer, navigate, nth, onHarm, showHarmonics, type HarmAns, MOTOR_DIP, MOTOR_SIZE, MOTOR_VMIN, NEW_LINE, NEW_TRAFO, isDc, newDc, cablePatch, isCable, SC_KV, STARTERS, addBus, addLine, cancelJob, caseSig, clock, closeBreakers,
  daySeries, delBus, delLine, editBus, faultAnswer, getState, isOpen, jobRun, jobText, liveAnswer, log, onDay, onFault,
  motorAnswer, onLive, onMotor, placeFault, post, report, setFaultKind, setHour, setState, startMotor, subscribe,
  toggleBreaker, type CaseData, type MotorAns, type CascadeStep, type DayRow, type Live, type Rec, type Selection, type State,
} from "./app";
import { registerDoc } from "./documents";
import { h, isTyping } from "./ui";

// ---- canvas ------------------------------------------------------------

// One-line diagram (D3). Positions and branch routes come from
// /api/layout (oneline.layout, the same as the Streamlit diagram; a case
// without positions on every bus goes through a layout job, which can take
// minutes on a big case and shows its progress in a chip); bus colours
// from the live answer (app.ts, live mode) or else the last Run. Wheel = zoom, drag empty space = pan,
// Fit (Ctrl+0). Drawing tools: Select (V), Bus (B), Line (L),
// Transformer (T), DC link (K), Generator (G), Load (D), Solar (S), Capacitor (C), Motor (M),
// Converter (H), Fault (F), Delete (Del); Esc = Select.
// Every branch has a breaker at each end (a small square, drawn once the
// zoom shows values): a click with the Select tool opens or closes it.
//
// Semantic zoom: the d3 zoom transform t is NOT put on a <g>. Every point is
// drawn at screen coordinates t.applyX(x), t.applyY(y), so strokes and text
// keep their CSS pixel sizes and stay sharp at every zoom level. Redraws are
// batched with requestAnimationFrame.

type Pt = [number, number];
interface Layout { cx: number[]; cy: number[]; w: number[]; routes: Pt[][] }
interface Geo { cx: number[]; cy: number[]; w: number[]; routes: (Pt[] | null)[] }
interface Drag { i: number; x: number; y: number }
interface Hit { kind: "bus" | "branch" | "gen" | "load" | "solar" | "bank" | "motor" | "conv" | "ups"; i: number; breaker?: boolean }
type Tool = "select" | "bus" | "line" | "cable" | "trafo" | "dc" | "gen" | "load" | "solar" | "bank" | "motor" | "conv" | "fault" | "delete";

const TOOLS: { id: Tool; label: string; key: string; hint: string }[] = [
  { id: "select", label: "Select", key: "V",
    hint: "Click to select, drag a bar to move it, drag empty space to pan, wheel to zoom. Double-click to edit. "
      + "Click a breaker (the squares on a line) to trip it." },
  { id: "bus", label: "Bus", key: "B", hint: "Click empty canvas to add a PQ bus. Esc returns to Select." },
  { id: "line", label: "Line", key: "L", hint: "Press on a bus, drag to another bus and release to add a line." },
  { id: "cable", label: "Cable", key: "E",
    hint: "Press on a bus, drag to another bus and release to add 2 km of cable (a typical XLPE type for the bus's "
      + "kV); change its type and length in Properties." },
  { id: "trafo", label: "Transformer", key: "T",
    hint: "Press on a bus, drag to another bus and release to add a transformer." },
  { id: "dc", label: "DC link", key: "K",
    hint: "Press on a bus, drag to another bus and release to add a DC link (HVDC): it carries a set power (0.1 pu) "
      + "from the first bus to the second through two converters. The buses may be in separate networks." },
  { id: "gen", label: "Generator", key: "G",
    hint: "Click a bus to add a generator: Slack if the case has none, otherwise PV (Pg 0.5, V 1.0 pu)." },
  { id: "load", label: "Load", key: "D", hint: "Click a bus to add a load (Pd 0.5, Qd 0.2 pu)." },
  { id: "solar", label: "Solar", key: "S",
    hint: "Click a bus to add solar panels (peak 0.2 pu). Turn on Day in the toolbar to see them follow the sun." },
  { id: "bank", label: "Capacitor", key: "C",
    hint: "Click a PQ bus to add a switched capacitor bank (0.2 pu in 4 steps): in live mode it switches "
      + "itself in below 0.98 pu and out above 1.02 pu." },
  { id: "motor", label: "Motor", key: "M",
    hint: "Click a bus to put an induction motor there (0.05 pu, started direct on line) and start it: the diagram "
      + "shows the voltage dip while it starts. Click the same bus again to stop showing the start." },
  { id: "conv", label: "Converter", key: "H",
    hint: "Click a bus to draw its load through a converter (6-pulse; a bus without a load gets 0.05 pu): the diagram "
      + "shows the harmonics it causes, as the voltage distortion (THD) at every bus. Clear on the chip brings the load flow back." },
  { id: "fault", label: "Fault", key: "F",
    hint: "Click a bus to put a short circuit there, click it again to clear it. IEC 60909, largest currents, "
      + "loads left out; not checked against IEC TR 60909-4." },
  { id: "delete", label: "Delete", key: "Del",
    hint: "Click a bus, line, generator, load, solar, capacitor, motor or converter to remove it." },
];

const BAND = (v: number, lo: number, hi: number) =>
  v < lo ? "var(--red)" : v > hi ? "var(--violet)"
    : v < lo + 0.02 || v > hi - 0.02 ? "var(--amber)" : "var(--text)";

/** Symbol size in px for one diagram unit: follows the zoom, within limits. */
// symbol size follows the zoom between 8 px (a big network seen whole: small
// markers) and 60 px per diagram unit
const symUnit = (k: number) => Math.max(8, Math.min(k, 60));
const READ_K = 22;   // px per diagram unit at which every label and symbol is drawn
const NAMES_K = 14;  // below this a fitted view would drop the names: open at READ_K instead
const num = (v: unknown) => (v === null || v === undefined || v === "" ? NaN : Number(v));
const hasXY = (b: Rec) => Number.isFinite(num(b.x)) && Number.isFinite(num(b.y));
const snap = (v: number) => Math.round(v * 2) / 2;
/** Stored bar position: raw diagram units on the 0.5 grid, never whole. */
const stored = (v: number) => snap(v) + 0.001;
const isGen = (b: Rec) => b.Type === "Slack" || b.Type === "PV";
const isLoad = (b: Rec) => (Number(b.Pd) || 0) !== 0 || (Number(b.Qd) || 0) !== 0;
const isSolar = (b: Rec) => (Number(b.Solar) || 0) > 0;
const isBank = (b: Rec) => (Number(b.Bank) || 0) !== 0;
const isMotor = (b: Rec) => (Number(b.Motor) || 0) > 0;
const isUps = (b: Rec) => (Number(b.Ups) || 0) > 0;
const isConv = (b: Rec) => (Number(b.Conv) || 0) > 0;
const DEFAULT_W = 3;

/** x, y of every bus are usable as raw diagram units (not grid cells). */
const ownXY = (c: CaseData) => c.bus.length > 0 && c.bus.every(hasXY)
  && !c.bus.every((b) => Number.isInteger(num(b.x)) && Number.isInteger(num(b.y)));

/** A simple connector when the server routes are not available: a straight
 *  drop when the bars overlap horizontally, otherwise one elbow. */
function connector(cx: number[], cy: number[], w: number[], a: number, b: number): Pt[] {
  const aL = cx[a]! - w[a]! / 2, aR = cx[a]! + w[a]! / 2;
  const bL = cx[b]! - w[b]! / 2, bR = cx[b]! + w[b]! / 2;
  const lo = Math.max(aL, bL), hi = Math.min(aR, bR);
  if (hi - lo > 0.2) {
    const x = (lo + hi) / 2;
    return [[x, cy[a]!], [x, cy[b]!]];
  }
  const right = cx[b]! > cx[a]!;
  const xa = right ? aR - 0.3 : aL + 0.3;
  return [[xa, cy[a]!], [xa, cy[b]!], [right ? bL : bR, cy[b]!]];
}

/** Bars and routes. The server layout is used as is when it belongs to this
 *  exact case; otherwise (a drawing in progress, or a refused layout) bars
 *  sit at their x, y and branches get simple connectors. */
function geometry(c: CaseData, L: Layout | null, matched: boolean, drag: Drag | null): Geo {
  const n = c.bus.length;
  const fromL = !!L && L.cx.length === n;
  const own = ownXY(c);
  const cx: number[] = [], cy: number[] = [], w: number[] = [];
  c.bus.forEach((b, i) => {
    let p: Pt;
    if (matched && fromL) p = [L!.cx[i]!, L!.cy[i]!];
    else if (own || (hasXY(b) && !fromL)) p = [num(b.x), num(b.y)];
    else if (L && i < L.cx.length) p = [L.cx[i]!, L.cy[i]!];
    else p = [i * 6, 0];
    if (drag?.i === i) p = [drag.x, drag.y];
    cx.push(p[0]);
    cy.push(p[1]);
    w.push(L && i < L.w.length ? L.w[i]! : DEFAULT_W);
  });
  const useRoutes = matched && fromL && L!.routes.length === c.lines.length;
  const routes = c.lines.map((l, k) => {
    const a = num(l.From) - 1, b = num(l.To) - 1;
    if (!Number.isInteger(a) || !Number.isInteger(b) || a < 0 || b < 0 || a >= n || b >= n || a === b) return null;
    if (useRoutes && drag?.i !== a && drag?.i !== b) return L!.routes[k] ?? null;
    return connector(cx, cy, w, a, b);
  });
  return { cx, cy, w, routes };
}

const sigOf = (c: CaseData | null) => c ? JSON.stringify([c.name, c.bus.length,
  c.lines.map((l) => [l.From, l.To]), c.bus.map((b) => [b.x, b.y])]) : null;

function hitOf(el: EventTarget | Element | null): Hit | null {
  const tag = (el as Element | null)?.closest?.("[data-hit]")?.getAttribute("data-hit");
  if (!tag) return null;
  const [kind, i, brk] = tag.split(":");
  return { kind: kind as Hit["kind"], i: Number(i), breaker: brk === "b" };
}

// ---- flow dots ---------------------------------------------------------

// Live mode: dots run along every branch the way the power flows, faster
// the more it carries (as the current dots of Falstad's circuit simulator).
// They are drawn on a <canvas> over the SVG, so the SVG is not rebuilt 60
// times a second: draw() hands over the branches on screen as pixel
// polylines and the loop here only moves the dots. It stops while there is
// nothing to show, the tab or the diagram is hidden, or the user asked the
// system for reduced motion: then still arrows point the way the power goes.

/** One branch on screen: pixel points in the direction of the flow. */
interface DotPath { k: number; pts: number[]; len: number; speed: number; over: boolean }
/** What a branch carries: which way (1 = From to To, -1, 0 = nothing), how
 *  much as a share of its rating (or of the largest in the case), and whether
 *  its dots are red. */
interface Carry { dir: number; share: number; over: boolean }

const DOT_GAP = 18;     // px between the dots of a branch
const DOT_SPEED = 60;   // px/s at 100 % of the rating (or at the largest flow of the case)
const DOT_SLOW = 6;     // px/s added for any flow, so its direction can be read
const DOT_MAX = 6000;   // dots on screen at most: the gap grows beyond it
const ARROW_GAP = 3;    // reduced motion: one arrow per this many dot gaps
const STEP_MS = 1100;   // cascade playback: time each step stays on screen
const MOTOR_MS = 1200;  // motor start: how long "before" stays on screen before the start

/** The point d px along a pixel polyline (x, y, x, y, ...) from its start. */
function along(pts: number[], d: number): Pt {
  for (let j = 2; j < pts.length; j += 2) {
    const ax = pts[j - 2]!, ay = pts[j - 1]!, bx = pts[j]!, by = pts[j + 1]!;
    const seg = Math.hypot(bx - ax, by - ay);
    if (d <= seg || j === pts.length - 2) {
      const f = seg > 0 ? Math.min(d / seg, 1) : 0;
      return [ax + (bx - ax) * f, ay + (by - ay) * f];
    }
    d -= seg;
  }
  return [pts[0] ?? 0, pts[1] ?? 0];
}

function flowDots(wrap: HTMLElement) {
  const el = document.createElement("canvas");
  el.className = "flow-dots";
  el.setAttribute("aria-hidden", "true");
  const ctx = el.getContext("2d")!;
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  let paths: DotPath[] = [];
  let phase = new Float64Array(0);   // px each branch's dots have travelled
  let gap = DOT_GAP, radius = 2.5, colour = "", hot = "", raf = 0, last = 0, paused = false;

  const paint = () => {
    const dpr = window.devicePixelRatio || 1, w = wrap.clientWidth, hgt = wrap.clientHeight;
    if (el.width !== Math.round(w * dpr) || el.height !== Math.round(hgt * dpr)) {
      el.width = Math.round(w * dpr);
      el.height = Math.round(hgt * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, hgt);
    if (!paths.length) return;
    for (const over of [false, true]) {   // overloaded branches in red, on top
      ctx.fillStyle = over ? hot : colour;
      ctx.beginPath();
      for (const p of paths) if (p.over === over) trace(p);
      ctx.fill();
    }
  };

  /** Add one branch's dots (or, for reduced motion, still arrows) to the current path. */
  const trace = (p: DotPath) => {
    const arrows = still.matches;
    // an even gap near DOT_GAP, so a dot enters as another leaves
    const g = p.len / Math.max(1, Math.round(p.len / (arrows ? gap * ARROW_GAP : gap)));
    let d = arrows ? g / 2 : phase[p.k]! % g, done = 0;
    for (let j = 2; j < p.pts.length; j += 2) {
      const ax = p.pts[j - 2]!, ay = p.pts[j - 1]!, bx = p.pts[j]!, by = p.pts[j + 1]!;
      const seg = Math.hypot(bx - ax, by - ay);
      for (; d < done + seg; d += g) {
        const f = (d - done) / seg, x = ax + (bx - ax) * f, y = ay + (by - ay) * f;
        if (arrows) {   // a head 2.4 radii long, pointing along the segment
          const ux = (bx - ax) / seg, uy = (by - ay) / seg, r = radius * 1.6;
          ctx.moveTo(x + ux * r * 1.5, y + uy * r * 1.5);
          ctx.lineTo(x - ux * r - uy * r, y - uy * r + ux * r);
          ctx.lineTo(x - ux * r + uy * r, y - uy * r - ux * r);
          ctx.closePath();
        } else {
          ctx.moveTo(x + radius, y);
          ctx.arc(x, y, radius, 0, 2 * Math.PI);
        }
      }
      done += seg;
    }
  };

  const moving = () => paths.length > 0 && !paused && !document.hidden && wrap.offsetParent !== null && !still.matches;
  const tick = (now: number) => {
    raf = 0;
    if (!moving()) return;
    const dt = Math.min((now - last) / 1000, 0.1);   // after a pause the dots do not jump
    last = now;
    for (const p of paths) phase[p.k]! += p.speed * dt;
    paint();
    raf = requestAnimationFrame(tick);
  };
  const start = () => {
    if (raf || !moving()) return;
    last = performance.now();
    raf = requestAnimationFrame(tick);
  };
  document.addEventListener("visibilitychange", start);
  still.addEventListener("change", () => { paint(); start(); });

  return {
    el,
    /** The branches to animate (of a case with n branches); small dots when
     *  zoomed far out; paused: they stand still where they are. */
    set(next: DotPath[], n: number, small: boolean, pause: boolean): void {
      paths = next;
      paused = pause;
      if (phase.length !== n) phase = new Float64Array(n);
      const count = next.reduce((a, p) => a + Math.max(1, Math.round(p.len / DOT_GAP)), 0);
      gap = DOT_GAP * Math.max(1, count / DOT_MAX);
      radius = small ? 1.5 : 2.5;
      const css = getComputedStyle(wrap);
      colour = css.getPropertyValue("--c1").trim();
      hot = css.getPropertyValue("--red").trim();
      if (!raf || !moving()) paint();   // a still frame, or the cleared canvas
      start();
    },
  };
}

// ---- day bar -----------------------------------------------------------

// The 24 h day (Day in the toolbar): a bar under the diagram with Play, the
// clock, what the grid carries at that moment and a strip chart of the day's
// load and solar. The hour slider lies over the chart, so dragging along the
// chart moves the clock; the diagram then shows the load flow of that moment.
// Marks along the top of the chart say when something is wrong: red for an
// overload, dark buses or no solution, amber for a voltage outside the limits.

const PLAY_MS = 250;   // Play: a quarter of an hour every 250 ms (a day in 24 s)

function dayBar(host: HTMLElement, wrap: HTMLElement): void {
  const bar = h("div", "day-bar");
  bar.hidden = true;
  bar.dataset.testid = "day-bar";
  const playB = h("button", "day-play");
  playB.type = "button";
  playB.dataset.testid = "day-play";
  const time = h("span", "day-clock");
  time.dataset.testid = "day-clock";
  const head = h("div", "day-head");
  head.append(playB, time);
  const read = h("div", "day-read");
  read.dataset.testid = "day-read";
  const note = h("div", "day-note");
  note.dataset.testid = "day-note";
  note.setAttribute("aria-live", "polite");
  const left = h("div", "day-left");
  left.append(head, read, note);
  const plot = h("div", "day-plot");
  const svg = d3.select(plot).append("svg").attr("aria-hidden", "true");
  const range = h("input", "day-range");
  range.type = "range";
  range.min = "0";
  range.max = "24";
  range.step = String(DAY_STEP);
  range.dataset.testid = "hour";
  range.setAttribute("aria-label", "Hour of the day");
  plot.append(range);
  bar.append(left, plot);
  host.append(bar);

  const PAD = 8, TOP = 12, BOTTOM = 14;   // PAD = half the slider's thumb: its centre runs over the chart
  const drawChart = () => {
    const w = plot.clientWidth, hgt = plot.clientHeight;
    svg.attr("width", w).attr("height", hgt).selectAll("*").remove();
    if (w < 60 || hgt < 30) return;
    const x = (hr: number) => PAD + (hr / 24) * (w - 2 * PAD);
    const y0 = hgt - BOTTOM;
    for (const hr of [0, 6, 12, 18, 24]) {
      svg.append("line").attr("class", "day-grid").attr("x1", x(hr)).attr("x2", x(hr)).attr("y1", TOP).attr("y2", y0);
      svg.append("text").attr("class", "day-tick").attr("x", x(hr)).attr("y", hgt - 3)
        .attr("text-anchor", hr === 0 ? "start" : hr === 24 ? "end" : "middle").text(clock(hr));
    }
    svg.append("line").attr("class", "day-axis").attr("x1", x(0)).attr("x2", x(24)).attr("y1", y0).attr("y2", y0);
    const d = daySeries();
    if (!d) {
      svg.append("text").attr("class", "day-tick").attr("x", w / 2).attr("y", (TOP + y0) / 2)
        .attr("text-anchor", "middle").text("Working out the day...");
      return;
    }
    const top = Math.max(1e-9, ...d.rows.map((r) => Math.max(r.load_mw, r.solar_mw)));
    const y = (v: number) => y0 - (v / top) * (y0 - TOP);
    const path = (key: "load_mw" | "solar_mw") =>
      d.rows.map((r, i) => `${i ? "L" : "M"}${x(r.hour).toFixed(1)},${y(r[key]).toFixed(1)}`).join("");
    if (d.rows.some((r) => r.solar_mw > 0)) {
      svg.append("path").attr("class", "day-solar-fill").attr("d", `${path("solar_mw")}L${x(24)},${y0}L${x(0)},${y0}Z`);
      svg.append("path").attr("class", "day-solar").attr("d", path("solar_mw"));
    }
    svg.append("path").attr("class", "day-load").attr("d", path("load_mw"));
    svg.append("text").attr("class", "day-tick").attr("x", x(0) + 3).attr("y", TOP - 3).text(`${top.toFixed(0)} MW`);
    const mw = Math.max((w - 2 * PAD) / (d.rows.length - 1), 1.5);
    for (const r of d.rows) {
      const kind = markOf(r);
      if (kind) svg.append("rect").attr("class", `day-mark ${kind}`).attr("x", x(r.hour) - mw / 2).attr("y", 1)
        .attr("width", mw).attr("height", 4);
    }
  };

  /** What is wrong at that row: "bad" (overload, dark buses, no solution), "warn" (voltage), or nothing. */
  const markOf = (r: DayRow) => !r.ok || (r.over ?? 0) > 0 || (r.dead ?? 0) > 0 ? "bad"
    : (r.low ?? 0) > 0 || (r.high ?? 0) > 0 ? "warn" : "";
  const n = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`;
  const noteOf = (r: DayRow): string => {
    if (!r.ok) return "The load flow has no answer at this hour";
    const parts: string[] = [];
    if ((r.trips ?? 0) > 0) parts.push(`${n(r.trips!, "branch", "branches")} tripped on overload`);
    if ((r.dead ?? 0) > 0) parts.push(`${n(r.dead!, "bus", "buses")} dark (${(r.lost_mw ?? 0).toFixed(1)} MW lost)`);
    if ((r.over ?? 0) > 0) parts.push(`${n(r.over!, "branch", "branches")} above the rating`
      + ` (worst ${(r.max_loading ?? 0).toFixed(0)} %)`);
    if ((r.low ?? 0) > 0) parts.push(`voltage low at ${n(r.low!, "bus", "buses")}`);
    if ((r.high ?? 0) > 0) parts.push(`voltage high at ${n(r.high!, "bus", "buses")}`);
    return parts.join(" · ");
  };

  let playing = false, timer = 0;
  const tick = () => {
    clearTimeout(timer);
    timer = window.setTimeout(() => {
      const s = getState();
      if (!playing || s.hour === null) return;
      // held while Pause is on or the tab is hidden; midnight runs on into the next day
      if (!s.paused && !document.hidden) setHour(s.hour >= 24 ? DAY_STEP : s.hour + DAY_STEP);
      tick();
    }, PLAY_MS);
  };
  const setPlay = (on: boolean) => {
    playing = on;
    clearTimeout(timer);
    playB.textContent = on ? "Stop" : "Play";
    playB.title = on ? "Stop the clock" : "Run the clock through the day (a quarter of an hour at a time)";
    playB.setAttribute("aria-pressed", String(on));
    playB.classList.toggle("on", on);
    if (on) tick();
  };
  playB.addEventListener("click", () => setPlay(!playing));
  range.addEventListener("input", () => setHour(Number(range.value)));
  setPlay(false);

  const item = (cls: string, label: string, v: number | null | undefined) =>
    `<span><i class="${cls}"></i>${label} <b>${v === null || v === undefined ? "-" : v.toFixed(1)}</b> MW</span>`;
  const paint = (s: State) => {
    const on = s.live && s.hour !== null && !!s.case;
    if (bar.hidden === on) {   // shown or hidden: the diagram's box changes with it
      bar.hidden = !on;
      wrap.classList.toggle("day", on);
      if (on) drawChart();
    }
    if (!on) {
      if (playing) setPlay(false);
      return;
    }
    const hour = s.hour!;
    range.value = String(hour);
    range.setAttribute("aria-valuetext", clock(hour));
    time.textContent = clock(hour);
    const a = liveAnswer(), d = daySeries();
    const row = d?.rows[Math.round(hour / DAY_STEP)];
    // the live answer when it is this hour's, else the day summary's row
    const m = a?.day && a.day.hour === hour ? { ...a.day, loss_mw: a.ok ? a.loss_mw : null } : row;
    read.innerHTML = item("load", "Load", m?.load_mw) + item("solar", "Solar", m?.solar_mw)
      + item("slack", "Slack", m?.slack_mw) + item("loss", "Losses", m?.loss_mw);
    const kind = row ? markOf(row) : "";
    const solar = s.case!.bus.some(isSolar);
    note.textContent = note.title = row && kind ? noteOf(row)
      : (m?.slack_mw ?? 0) < -0.05 ? "The other generators and the solar make more than the load: the Slack bus takes in the rest."
        : !solar ? "No solar yet: add some with the Solar tool (S)."
          : hour === 19 ? "19:00 is the case as entered: the evening peak, no sun." : "";
    note.className = `day-note ${kind}`;
  };
  subscribe(paint);
  onLive(() => paint(getState()));
  onDay(() => { drawChart(); paint(getState()); });
  new ResizeObserver(drawChart).observe(plot);
  paint(getState());
}

registerDoc("canvas", (el) => {
  const wrap = h("div", "canvas-wrap");
  el.append(wrap);
  dayBar(el, wrap);
  const svg = d3.select(wrap).append("svg").attr("role", "img")
    .attr("aria-label", "One-line diagram");
  const node = svg.node()!;
  const defs = svg.append("defs");
  const pat = defs.append("pattern").attr("id", "gl-grid").attr("patternUnits", "userSpaceOnUse")
    .attr("class", "gridpat");
  const patH = pat.append("line"), patV = pat.append("line");
  const grid = svg.append("rect").attr("class", "gridrect").attr("width", "100%").attr("height", "100%")
    .attr("fill", "url(#gl-grid)");
  const gBranch = svg.append("g"), gBrk = svg.append("g"), gBus = svg.append("g"), gText = svg.append("g"),
    gOver = svg.append("g");
  const dots = flowDots(wrap);
  wrap.append(dots.el);

  let t = d3.zoomIdentity;
  let tool: Tool = "select";
  let drag: Drag | null = null;
  let rubber: { from: number; x0: number; y0: number; x: number; y: number } | null = null;
  let lastClick = { key: "", t: 0 }; // for double-click detection (see the click handler)
  let layout: Layout | null = null;
  let layoutFor: string | null = null; // the case signature the layout belongs to
  let asked: string | null = null;
  let caseName: string | null = null;
  let needFit = true;
  let token = 0;
  let frame = 0;
  const schedule = () => {
    if (!frame) frame = requestAnimationFrame(() => { frame = 0; draw(getState()); });
  };
  const matched = (c: CaseData) => !!layout && layoutFor === sigOf(c);
  const geo = (c: CaseData, d: Drag | null = drag) => geometry(c, layout, matched(c), d);

  /** The case with x, y on every bus (from the current drawing), so the
   *  first edit made on the canvas fixes the layout in place. */
  const placed = (c: CaseData): CaseData => {
    if (ownXY(c)) return c;
    const g = geo(c, null);
    return { ...c, bus: c.bus.map((b, i) => ({ ...b, x: stored(g.cx[i]!), y: stored(g.cy[i]!) })) };
  };

  const zoom = d3.zoom<SVGSVGElement, unknown>().scaleExtent([2, 400])
    .filter((e: MouseEvent) => {
      if (e.type === "wheel") return true;
      if (e.ctrlKey || e.button) return false;
      return !((tool === "line" || tool === "cable" || tool === "trafo" || tool === "dc") && hitOf(e.target) && hitOf(e.target)!.kind !== "branch");
    })
    .on("zoom", (e: d3.D3ZoomEvent<SVGSVGElement, unknown>) => { t = e.transform; schedule(); });
  svg.call(zoom).on("dblclick.zoom", null);

  // ---- overlays: tool group, view options, chips, hint ----
  interface OutageData { k: number; sig: string | null; res: Rec[]; flows: Rec[]; cut: number[]; lost: number }
  let outageData: OutageData | null = null;
  let outageAsked = "";
  const tools = h("div", "canvas-tools");
  const toolGroup = h("div", "ctool-group");
  toolGroup.setAttribute("role", "toolbar");
  toolGroup.setAttribute("aria-label", "Drawing tools");
  const optGroup = h("div", "ctool-group");
  tools.append(toolGroup, optGroup);
  const btn = (host: HTMLElement, label: string, title: string, on: () => void, key = "") => {
    const b = h("button", "ctool", label);
    b.type = "button";
    b.title = title;
    if (key) b.append(h("span", "k", key));
    b.addEventListener("click", (e) => { e.stopPropagation(); on(); });
    host.append(b);
    return b;
  };
  const toolBtns = TOOLS.map((x) => [x.id, btn(toolGroup, x.label, `${x.label} (${x.key})`,
    () => setTool(x.id), x.key)] as const);
  const toggle = (k: "grid" | "flows" | "angles") => () => {
    const v = getState().view;
    setState({ view: { ...v, [k]: !v[k] } });
  };
  btn(optGroup, "Fit", "Fit the diagram to the window (Ctrl+0)", () => fit());
  const optBtns: [string, HTMLButtonElement][] = [
    ["grid", btn(optGroup, "Grid", "Show the drawing grid", toggle("grid"))],
    ["flows", btn(optGroup, "Flows", "Show line flows (MW)", toggle("flows"))],
    ["angles", btn(optGroup, "Angles", "Show bus voltage angles", toggle("angles"))],
  ];
  const chips = h("div", "canvas-chips");
  const chip = h("div", "outage-chip");
  chip.hidden = true;
  chip.title = "Click to clear";
  chip.addEventListener("click", () => setState({ outage: null }));
  const warn = h("div", "canvas-warn");
  warn.hidden = true;
  const part = h("button", "part-chip");   // a big network shown in part, at reading size
  part.type = "button";
  part.hidden = true;
  part.title = "Fit the whole network in the window (Ctrl+0)";
  part.addEventListener("click", (e) => { e.stopPropagation(); fit(); });
  const lay = h("div", "layout-chip");   // a big case's layout being computed
  lay.hidden = true;
  lay.setAttribute("aria-live", "polite");
  let layJob: string | null = null;      // the layout job of the latest request
  let laying = false;                    // a case without positions waits for its layout
  const liveChip = h("div", "live-warn");   // live mode: the load flow has no answer
  liveChip.hidden = true;
  liveChip.textContent = "Live: the load flow does not converge with this data";
  liveChip.title = "Press Run (F5) for the reason.";
  // trip + cascade: what the open breakers and the overload relays did
  const cas = h("div", "cascade-chip");
  cas.hidden = true;
  cas.setAttribute("aria-live", "polite");
  cas.dataset.testid = "cascade";
  const casText = h("span", "ctext");
  const chipBtn = (label: string, title: string, id: string, on: () => void) => {
    const b = h("button", "cbtn", label);
    b.type = "button";
    b.title = title;
    b.dataset.testid = id;
    b.addEventListener("click", (e) => { e.stopPropagation(); on(); });
    return b;
  };
  const casReplay = chipBtn("Replay", "Play the cascade again from the first trip", "cascade-replay", () => replay());
  const casClose = chipBtn("Close all breakers", "Put every open line back in service (Ctrl+Z undoes it)",
    "cascade-close", () => { const c = getState().case; if (c) closeBreakers(c); });
  cas.append(casText, casReplay, casClose);
  // short circuit: the currents at the fault, the fault type and Clear
  const fch = h("div", "cascade-chip fault-chip");
  fch.hidden = true;
  fch.setAttribute("aria-live", "polite");
  fch.dataset.testid = "fault";
  const fchText = h("span", "ctext");
  const fchKind = h("select", "cbtn");
  fchKind.dataset.testid = "fault-kind";
  fchKind.setAttribute("aria-label", "Fault type");
  fchKind.append(...FAULT_KINDS.map(([id, words]) => new Option(words, id)));
  fchKind.addEventListener("change", () => setFaultKind(fchKind.value));
  fchKind.addEventListener("click", (e) => e.stopPropagation());
  fch.append(fchText, fchKind, chipBtn("Clear", "Take the short circuit away", "fault-clear", () => placeFault(null)));
  // motor start: before / starting / running, what the start does, Replay and Clear
  const mch = h("div", "cascade-chip fault-chip motor-chip");
  mch.hidden = true;
  mch.setAttribute("aria-live", "polite");
  mch.dataset.testid = "motor";
  const mchText = h("span", "ctext");
  const mchStages = (["Before", "Starting", "Running"] as const).map((label, k) => {
    const b = chipBtn(label, k === 0 ? "The network before the start, the motor off"
      : k === 1 ? "The moment the motor starts: at standstill it draws its locked-rotor current"
        : "The motor running at its rated output", `motor-stage-${k}`, () => showStage(k));
    b.setAttribute("aria-pressed", "false");
    return b;
  });
  mch.append(mchText, ...mchStages, chipBtn("Replay", "Start the motor again", "motor-replay", () => playStart()),
    chipBtn("Clear", "Stop showing the motor start", "motor-clear", () => startMotor(null)));
  // harmonics: the distortion in words, which order is on screen, the results page and Clear
  const hch = h("div", "cascade-chip fault-chip harm-chip");
  hch.hidden = true;
  hch.setAttribute("aria-live", "polite");
  hch.dataset.testid = "harm";
  const hchText = h("span", "ctext");
  const hchOrder = h("select", "cbtn");
  hchOrder.dataset.testid = "harm-order";
  hchOrder.setAttribute("aria-label", "Harmonic order shown");
  hchOrder.addEventListener("change", () => showHarmonics(hchOrder.value === "" ? null : Number(hchOrder.value)));
  hchOrder.addEventListener("click", (e) => e.stopPropagation());
  let hchFor = "";   // the orders the select was filled for
  hch.append(hchText, hchOrder,
    chipBtn("Results", "The table of every bus, the spectrum and the frequency scan", "harm-results", () => navigate("harmonics")),
    chipBtn("Clear", "Stop showing the harmonics (the converters stay)", "harm-clear", () => showHarmonics(false)));
  chips.append(chip, warn, liveChip, lay);

  // Cascade playback. A live answer with a cascade shows its last step at
  // once, unless a breaker click asked for it to be played (Live.play): then
  // the steps follow each other STEP_MS apart (held while Pause is on). With
  // reduced motion nothing is played: the last step is simply there.
  let casFor: Live | null = null;   // the answer the step counter belongs to
  let casAt = 0, casTimer = 0, casPlayed = false;
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  const lineName = (c: CaseData, k: number) => {
    const l = c.lines[k];
    return `${l?.Kind === "trafo" ? "transformer" : isDc(l) ? "DC link" : "line"} ${l?.From}-${l?.To}`;
  };
  const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
  /** The outcome in words: "3 branches tripped on overload · 4 buses dark · 41.9 MW of load lost". */
  const casSummary = (steps: CascadeStep[], at: number) => {
    const st = steps[at]!, parts: string[] = [];
    if (at > 0) parts.push(`${plural(at, "branch", "branches")} tripped on overload`);
    if (st.collapsed.length) parts.push("voltage collapse");
    if (st.dead.length) parts.push(`${plural(st.dead.length, "bus", "buses")} dark`, `${st.lost_mw.toFixed(1)} MW of load lost`);
    return parts.join(" · ");
  };
  const casTick = () => {
    clearTimeout(casTimer);
    casTimer = window.setTimeout(() => {
      const a = casFor, steps = a?.cascade?.steps;
      if (!a || !steps || a !== liveAnswer()) return;
      if (!getState().paused) casAt += 1;
      if (casAt < steps.length - 1) casTick();
      else if (casPlayed) {
        casPlayed = false;
        const c = getState().case;
        const first = c && a.cascade!.open.length ? ` after ${lineName(c, a.cascade!.open[a.cascade!.open.length - 1]!)} opened` : "";
        log(steps[casAt]!.dead.length ? "warn" : "info", `Cascade${first}: ${casSummary(steps, casAt)}.`);
      }
      schedule();
    }, STEP_MS);
  };
  const syncCascade = (a: Live | null) => {
    clearTimeout(casTimer);
    casFor = a?.cascade ? a : null;
    casPlayed = false;
    if (!casFor) return;
    const last = casFor.cascade!.steps.length - 1;
    casPlayed = !!a!.play && last > 0 && !calm.matches;
    casAt = casPlayed ? 0 : last;
    if (casPlayed) casTick();
  };
  function replay(): void {
    if (!casFor || calm.matches || casFor.cascade!.steps.length < 2) return;
    casAt = 0;
    casTick();
    schedule();
  }
  // Motor start playback: a new start shows "before" for MOTOR_MS, then the
  // moment it starts (held while Pause is on); the stage buttons pick one.
  let mStage = 1, mTimer = 0, mPlayed: unknown = null;   // the State.motor the start was played for
  const showStage = (k: number) => {
    clearTimeout(mTimer);
    mStage = k;
    schedule();
  };
  const playStart = () => {
    clearTimeout(mTimer);
    if (calm.matches) return showStage(1);
    mStage = 0;
    const go = () => {
      mTimer = window.setTimeout(() => {
        if (getState().paused) return go();
        showStage(1);
      }, MOTOR_MS);
    };
    go();
    schedule();
  };
  const syncMotor = (a: MotorAns | null) => {
    const m = getState().motor;
    if (!a || a.problems || !m) return;
    if (m !== mPlayed) {   // a new start (not an edit of the case while one is shown)
      mPlayed = m;
      playStart();
    }
  };
  const hint = h("div", "canvas-hint");
  hint.setAttribute("aria-live", "polite");
  const top = h("div", "canvas-top");   // tools on the right, chips left of them (or below)
  top.append(tools, chips);
  wrap.append(top, hint, part, cas, fch, mch, hch);   // the cascade chip has its own line, above the hint

  function setTool(id: Tool): void {
    tool = id;
    rubber = null;
    lastClick = { key: "", t: 0 };
    wrap.dataset.tool = id;
    for (const [k, b] of toolBtns) {
      b.classList.toggle("on", k === id);
      b.setAttribute("aria-pressed", String(k === id));
    }
    hint.textContent = TOOLS.find((x) => x.id === id)!.hint;
    schedule();
  }
  setTool("select");
  window.addEventListener("gl:tool", (e) => setTool((e as CustomEvent<Tool>).detail));

  /** Fit the whole drawing in the window. With `readable`, a network too big
   *  to read when fitted opens at reading size (READ_K) around its Slack bus
   *  instead; the user zooms out (wheel) or presses Fit to see all of it. */
  /** The view of the whole drawing: its scale k and transform z. */
  const whole = (c: CaseData, box: DOMRect) => {
    const g = geo(c, null);
    const xs = g.cx.flatMap((x, i) => [x - g.w[i]! / 2, x + g.w[i]! / 2]);
    const x0 = Math.min(...xs) - 1.5, x1 = Math.max(...xs) + 1.5;
    const y0 = Math.min(...g.cy) - 2.4, y1 = Math.max(...g.cy) + 2;
    const top = 44, bottom = 34;   // the tool bar and the hint line sit over the diagram
    const hgt = Math.max(box.height - top - bottom, 40);
    const k = Math.min(box.width / (x1 - x0), hgt / (y1 - y0), 40);
    const z = d3.zoomIdentity.translate(box.width / 2, top + hgt / 2).scale(k)
      .translate(-(x0 + x1) / 2, -(y0 + y1) / 2);
    return { g, x0, x1, y0, y1, top, hgt, k, z };
  };

  const fit = (animate = true, readable = false): boolean => {
    const c = getState().case;
    const box = wrap.getBoundingClientRect();
    if (!c || !c.bus.length || box.width < 10 || box.height < 10) return false;
    const view = whole(c, box);
    const { g, x0, x1, y0, y1, top, hgt, k } = view;
    let z = view.z;
    if (readable && k < NAMES_K) {
      // around the Slack bus, the window kept inside the drawing (no empty margin)
      const i = Math.max(c.bus.findIndex((b) => b.Type === "Slack"), 0);
      const hw = box.width / 2 / READ_K, hh = hgt / 2 / READ_K;
      const mid = (v: number, lo: number, hi: number, half: number) =>
        hi - lo <= 2 * half ? (lo + hi) / 2 : Math.min(Math.max(v, lo + half), hi - half);
      z = d3.zoomIdentity.translate(box.width / 2, top + hgt / 2).scale(READ_K)
        .translate(-mid(g.cx[i]!, x0, x1, hw), -mid(g.cy[i]!, y0, y1, hh));
    }
    (animate ? svg.transition().duration(120) : svg).call(zoom.transform as never, z);
    return true;
  };
  const fitIfNeeded = () => {
    // only once real positions exist (the server layout, or x, y on every bus)
    const c = getState().case;
    if (!c || (!matched(c) && !ownXY(c))) return;
    if (needFit && fit(false, true)) needFit = false;
  };
  window.addEventListener("gl:fit", () => fit());

  /** Bring bus i into view (one just added from the Properties panel): the
   *  whole drawing when it still fits at a readable size, else centred on it. */
  window.addEventListener("gl:reveal", (e) => {
    const c = getState().case, i = (e as CustomEvent<number>).detail;
    const box = wrap.getBoundingClientRect();
    if (!c || !c.bus[i] || box.width < 10 || box.height < 10) return;
    const g = geo(c, null);
    const x = t.applyX(g.cx[i]!), y = t.applyY(g.cy[i]!), half = g.w[i]! / 2 * t.k;
    if (x - half > 8 && x + half < box.width - 8 && y > 70 && y < box.height - 40) return;  // in view
    if (whole(c, box).k >= NAMES_K) fit();
    else svg.transition().duration(120).call(zoom.transform as never,
      d3.zoomIdentity.translate(box.width / 2, box.height / 2).scale(t.k).translate(-g.cx[i]!, -g.cy[i]!));
  });
  new ResizeObserver(fitIfNeeded).observe(wrap);

  /** Grid lines stay 1px: the pattern tile is sized in screen pixels. */
  const drawGrid = (on: boolean) => {
    grid.style("display", on ? "inline" : "none");
    if (!on) return;
    let step = 0.5;
    for (const s of [0.5, 1, 2, 5, 10, 20, 50]) {
      step = s;
      if (s * t.k >= 14) break;
    }
    const p = step * t.k;
    pat.attr("width", p).attr("height", p).attr("x", t.x).attr("y", t.y);
    patH.attr("x1", 0).attr("y1", 0.5).attr("x2", p).attr("y2", 0.5);
    patV.attr("x1", 0.5).attr("y1", 0).attr("x2", 0.5).attr("y2", p);
  };

  // ---- draw ----
  const draw = (s: State) => {
    for (const [k, b] of optBtns) {
      const on = s.view[k as "grid" | "flows" | "angles"];
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", String(on));
    }
    drawGrid(s.view.grid);
    gBranch.selectAll("*").remove();
    gBrk.selectAll("*").remove();
    gBus.selectAll("*").remove();
    gText.selectAll("*").remove();
    gOver.selectAll("*").remove();
    const c = s.case;
    if (!c || (laying && !matched(c) && !ownXY(c))) {   // laying out: only the chip, no row of unplaced buses
      part.hidden = true;
      dots.set([], 0, false, false);
      cas.hidden = fch.hidden = mch.hidden = hch.hidden = true;
      return;
    }
    const G = geo(c);
    const X = (x: number) => t.applyX(x), Y = (y: number) => t.applyY(y);
    const u = symUnit(t.k);
    const vw = wrap.clientWidth, vh = wrap.clientHeight;
    const shown = G.cx.filter((x, i) => X(x) > 0 && X(x) < vw && Y(G.cy[i]!) > 30 && Y(G.cy[i]!) < vh - 20).length;
    part.hidden = shown === c.bus.length || c.bus.length <= 24;
    part.textContent = `Showing ${shown} of ${c.bus.length} buses · wheel to zoom out · click to see all`;
    // a short circuit on the diagram replaces the load-flow picture; its answer
    // is drawn once it is this fault's and its rows are this case's rows
    const fault = s.fault && s.fault.bus < c.bus.length ? s.fault : null;
    const fa = fault ? faultAnswer() : null;
    const flt = fa && !fa.problems && fa.bus === fault!.bus + 1 && fa.kind === fault!.kind
      && fa.voltages.length === c.bus.length && fa.branches.length === c.lines.length ? fa : null;
    drawFault(fault, fa, flt);
    // a motor start replaces it too: the stage on screen, once it is this start's answer for this case
    const motor = !fault && s.motor && s.motor.bus < c.bus.length ? s.motor : null;
    const ma = motor ? motorAnswer() : null;
    const mot = ma && !ma.problems && ma.bus === motor!.bus + 1 && ma.dip.length === c.bus.length ? ma : null;
    const mst = mot?.stages[mStage];
    const mrun = mst?.ok && mst.res!.length === c.bus.length && mst.flows!.length === c.lines.length
      ? { res: mst.res!, flows: mst.flows!, loading: mst.loading!, controls: mst.controls } : null;
    const starting = !!mrun && mStage === 1;
    drawMotor(c, motor, ma, mot);
    // so do the harmonics: the distortion of every bus, all orders (THD) or the one picked
    const harm = !fault && !motor ? s.harm : null;
    const ha = harm ? harmAnswer() : null;
    const hrm = ha && !ha.problems && ha.buses.length === c.bus.length && ha.branches.i_rms.length === c.lines.length ? ha : null;
    const hj = hrm && harm && harm.order !== null ? hrm.orders.indexOf(harm.order) : -1;   // the order on screen, -1 = all
    drawHarm(harm, ha, hrm, hj);
    const fresh = !fault && !motor && !harm && s.results && caseSig(c) === s.solvedSig ? s.results : null;
    const sel = s.selection;
    const od = fresh && s.outage !== null && outageData && outageData.k === s.outage
      && outageData.sig === s.solvedSig ? outageData : null;
    // live mode: the answer to the latest edit, as long as its rows are this
    // case's rows (an answer still on its way keeps the one before it on screen)
    const ans = s.live && !fault && !motor && !harm ? liveAnswer() : null;
    const fits = !!ans && ans.res.length === c.bus.length && ans.flows.length === c.lines.length;
    const live = fits && ans!.ok && !od ? ans : null;
    liveChip.hidden = !(fits && !ans!.ok);
    // trip + cascade: the step on screen (the last one unless it is being played)
    const steps = live && live === casFor ? live.cascade!.steps : null;
    const at = steps ? Math.min(casAt, steps.length - 1) : 0;
    const step = steps ? steps[at]! : null;
    const now = mrun ?? step ?? live;                           // res, flows, loading on screen
    const relay = new Set(steps ? steps.slice(1, at + 1).map((x) => x.trip!) : []);   // tripped on overload
    const going = steps && at < steps.length - 1 ? steps[at + 1]!.trip : null;         // the next to trip
    const dark = new Set(step ? step.dead : []);
    const ctl = (mrun ?? step ?? live)?.controls;   // tap changers and banks as they stand on screen
    drawCascade(c, steps, at);
    const resRows = od ? od.res : now ? now.res : fresh?.res;
    const flowRows = od ? od.flows : now ? now.flows : fresh?.flows;
    const vlo = live || mrun ? c.settings.vmin : fresh?.vmin ?? 0, vhi = live || mrun ? c.settings.vmax : fresh?.vmax ?? 0;
    const base = live ? live.base : mrun ? mot!.base : fresh?.base ?? 0;
    if (fresh && s.outage !== null) {
      const l = c.lines[s.outage];
      const cut = od?.cut.length ? ` - bus ${od.cut.join(", ")} cut off (${od.lost.toFixed(1)} MW of load lost)` : "";
      chip.textContent = `Outage: line ${l?.From}-${l?.To} tripped${od ? cut : " (solving...)"} - click to clear`;
      chip.hidden = false;
    } else chip.hidden = true;

    // zoomed out on a big network, only bus numbers are written; names,
    // voltages, angles and flows come back as you zoom in
    const names = t.k >= NAMES_K, values = t.k >= 9;
    const line = d3.line<Pt>().x((p) => X(p[0])).y((p) => Y(p[1]));
    G.routes.forEach((pts, k) => {
      if (!pts) return;
      const l = c.lines[k]!;
      const isSel = sel?.kind === "branch" && sel.index === k;
      const tripped = !!fresh && s.outage === k;
      const pct = now ? now.loading[k] : null;   // live mode: % of the branch's Rate
      const over = pct !== null && pct !== undefined && pct >= 100;
      const out = isOpen(l), byRelay = relay.has(k);   // breaker opened by hand / by its overload relay
      const dc = isDc(l), dst = dc ? live?.dc?.find((x) => x.k === k) : undefined;
      gBranch.append("path").attr("class", `branch${dc ? " dc" : isCable(l) ? " cable" : ""}${isSel ? " sel" : ""}${tripped || byRelay ? " tripped" : ""}`
        + `${over ? " over" : ""}${out ? " open" : ""}${going === k ? " going" : ""}`).attr("d", line(pts));
      const [mid, dir] = longest(pts);
      if (l.Kind === "trafo") {
        const r = Math.max(5, Math.min(0.22 * u, 10));
        for (const sgn of [-1, 1]) {
          gBranch.append("circle").attr("class", `trafo-sym${isSel ? " sel" : ""}`)
            .attr("cx", X(mid[0]) + sgn * 0.65 * r * dir[0]).attr("cy", Y(mid[1]) + sgn * 0.65 * r * dir[1])
            .attr("r", r);
        }
        if ((Number(l.Ctrl) || 0) !== 0) {   // on-load tap changer: an arrow across the windings
          const a = 2.1 * r, hx = X(mid[0]), hy = Y(mid[1]);
          gBranch.append("path").attr("class", `trafo-sym ultc${isSel ? " sel" : ""}`)
            .attr("d", `M${hx - a},${hy + a}L${hx + a},${hy - a}M${hx + a - 6},${hy - a}H${hx + a}V${hy - a + 6}`);
          const tap = ctl?.taps[k];
          if (values && tap !== null && tap !== undefined) {
            gText.append("text").attr("class", "angle-label tap-label").attr("x", hx).attr("y", hy + a + 12)
              .attr("text-anchor", "middle").text(`tap ${tap.toFixed(3)}`);
          }
        }
      }
      if (dc) {   // a converter at each end of the DC line: two boxes with a diagonal, side by side
        const r = Math.max(5, Math.min(0.22 * u, 10));
        for (const sgn of [-1, 1]) {
          const bx = X(mid[0]) + sgn * 1.25 * r * dir[0], by = Y(mid[1]) + sgn * 1.25 * r * dir[1];
          gBranch.append("path").attr("class", `dc-sym${isSel ? " sel" : ""}${out ? " off" : ""}`)
            .attr("d", `M${bx - r},${by - r}H${bx + r}V${by + r}H${bx - r}ZM${bx - r},${by + r}L${bx + r},${by - r}`);
        }
        if (values && dst) {
          const horiz = Math.abs(dir[0]) > Math.abs(dir[1]);
          gText.append("text").attr("class", `angle-label dc-label${dst.limited ? " bad" : ""}`)
            .attr("x", horiz ? X(mid[0]) : X(mid[0]) + r + 6).attr("y", horiz ? Y(mid[1]) + r + 13 : Y(mid[1]) + 4)
            .attr("text-anchor", horiz ? "middle" : "start")
            .text(`DC ${Math.max(Math.abs(dst.p_from_mw), Math.abs(dst.p_to_mw)).toFixed(1)} MW${dst.limited ? " (limited)" : ""}`);
        }
      }
      if (tripped || byRelay) {
        gText.append("text").attr("class", "trip-x").attr("x", X(mid[0])).attr("y", Y(mid[1]) + 6)
          .attr("text-anchor", "middle").text("✕");
      }
      const load = byRelay ? " - tripped on overload" : out ? " - breaker open"
        : pct !== null && pct !== undefined ? ` - ${pct.toFixed(0)} % of its rating` : "";
      const what = `${l.Kind === "trafo" ? "Transformer" : dc ? "DC link" : "Line"} ${l.From}-${l.To}`;
      const dcText = !dst ? "" : ` (${dst.tech}): ${dst.p_from_mw.toFixed(1)} MW taken at bus ${l.From}, ${dst.p_to_mw.toFixed(1)} MW `
        + `delivered at bus ${l.To}; draws ${dst.q_from_mvar.toFixed(1)} / ${dst.q_to_mvar.toFixed(1)} MVAr`
        + (dst.alpha !== undefined ? `; firing angle ${dst.alpha.toFixed(1)}°, taps ${dst.tap_r!.toFixed(3)} / ${dst.tap_i!.toFixed(3)}` : "")
        + (dst.limited ? `. Limited: ${dst.limited}` : "");
      gBranch.append("path").attr("class", "branch hit").attr("data-hit", `branch:${k}`).attr("d", line(pts))
        .append("title").text(`${what}${dcText}${load}`);
      if (t.k >= 9 && !od) {   // a breaker at each end, clear of the bus bar
        const px = pts.flatMap((p) => [X(p[0]), Y(p[1])]);
        const len = px.reduce((a, _, j) => (j >= 2 && j % 2 === 0
          ? a + Math.hypot(px[j]! - px[j - 2]!, px[j + 1]! - px[j - 1]!) : a), 0);
        // one near each end, clear of the bus bar; a short branch has room for one in the middle
        const d = Math.min(Math.max(0.4 * u, 13), len / 3), half = Math.max(3, Math.min(0.11 * u, 5));
        if (len > 0) {
          for (const [bx, by] of len >= 36 ? [along(px, d), along(px, len - d)] : [along(px, len / 2)]) {
            gBrk.append("rect").attr("class", `breaker${out || byRelay ? " open" : ""}${byRelay ? " relay" : ""}`)
              .attr("x", bx - half).attr("y", by - half).attr("width", 2 * half).attr("height", 2 * half);
            gBrk.append("rect").attr("class", "breaker-hit").attr("data-hit", `branch:${k}:b`)
              .attr("x", bx - half - 4).attr("y", by - half - 4).attr("width", 2 * half + 8).attr("height", 2 * half + 8)
              .append("title").text(byRelay ? `Breaker of ${what}: tripped by its overload relay`
                : out ? `Breaker of ${what}: open. Click to close it.`
                  : `Breaker of ${what}: closed. Click to open it (trip the line).`);
          }
        }
      }
    });

    const night = s.hour !== null && !!live?.day && live.day.solar_mw <= 0;
    c.bus.forEach((b, i) => {
      const x = G.cx[i]!, y = G.cy[i]!, w = G.w[i]!;
      const xl = X(x - w / 2), xr = X(x + w / 2), yy = Y(y);
      const res = resRows?.[i];
      const v = res && !od?.cut.includes(i + 1) && !dark.has(i + 1) ? Number(res["V (pu)"]) : NaN;   // cut off: grey
      // short circuit: the share of its voltage the bus keeps (the lowest phase)
      const fv = flt?.voltages[i];
      const kept = fv ? 100 * Math.min(Number(fv.Va), Number(fv.Vb), Number(fv.Vc)) : NaN;
      // motor starting: how far the bus dips (red past the limits motors.py checks, amber from 3 %)
      const dip = starting ? mot!.dip[i] ?? NaN : NaN;
      const sunk = i === motor?.bus ? v < MOTOR_VMIN : dip > MOTOR_DIP;
      // harmonics: the distortion against its IEEE 519 limit (red over it, amber from half of it)
      const hb = hrm?.buses[i];
      const dist = hb ? (hj >= 0 ? hrm!.vh[i]![hj]! : Number(hb["THD (%)"])) : NaN;
      const dlim = hb ? Number(hb[hj >= 0 ? "Limit one (%)" : "Limit (%)"]) : NaN;
      const colour = hb ? (dist > dlim ? "var(--red)" : dist >= dlim / 2 ? "var(--amber)" : "var(--text)")
        : fv ? (kept < 50 ? "var(--red)" : kept < 90 ? "var(--amber)" : "var(--text)")
        : starting && Number.isFinite(v) && (sunk || dip >= 3) ? (sunk ? "var(--red)" : "var(--amber)")
          : Number.isFinite(v) ? BAND(v, vlo, vhi) : "var(--muted)";
      const isSel = sel?.kind === "bus" && sel.index === i;
      gBus.append("line").attr("class", "bar-line").attr("x1", xl).attr("x2", xr)
        .attr("y1", yy).attr("y2", yy)
        .style("stroke", isSel ? "var(--accent)" : colour);
      const hit = gBus.append("rect").attr("class", "bus-hit").attr("data-hit", `bus:${i}`)
        .attr("x", xl - 3).attr("y", yy - 8).attr("width", xr - xl + 6).attr("height", 16);
      hit.append("title").text(hb ? `Bus ${i + 1}: ${hj >= 0 ? `${nth(hrm!.orders[hj]!)} harmonic` : "THD"} ${dist.toFixed(2)} % of its `
        + `voltage (IEEE 519 limit ${dlim} % at ${Number(hb.kV)} kV)`
        : fv ? `Bus ${i + 1} keeps ${kept.toFixed(0)} % of its voltage during the short circuit`
        : starting && Number.isFinite(dip) ? `Bus ${i + 1}: ${v.toFixed(3)} pu while the motor starts, a dip of ${dip.toFixed(1)} %`
        : tool === "select" ? `Bus ${i + 1} - drag to move` : `Bus ${i + 1}`);
      if (fault?.bus === i) {   // the bolt strikes the left end of the bar, clear of the label
        const b = Math.max(Math.min(1.2 * u, 34), 22);
        const bolt = [[0, 0], [0.5, -0.5], [0.25, -0.5], [0.5, -1.2], [0.1, -1.2], [-0.1, -0.75], [0.15, -0.75]];
        gOver.append("path").attr("class", "fault-bolt")
          .attr("d", `M${bolt.map(([bx, by]) => `${(xl - bx! * b).toFixed(1)},${(yy - 1 + by! * b).toFixed(1)}`).join("L")}Z`);
      }
      hit.call(busDrag(i));
      const sx = xr - 0.45 * u;
      if (isGen(b)) {
        gBus.append("line").attr("class", "sym").attr("x1", sx).attr("x2", sx).attr("y1", yy).attr("y2", yy - 0.9 * u);
        gBus.append("circle").attr("class", u < 16 ? "sym dot" : "sym").attr("cx", sx).attr("cy", yy - 1.2 * u)
          .attr("r", Math.max(0.3 * u, 3));
        if (u >= 16) gText.append("text").attr("class", "sym-label").attr("x", sx).attr("y", yy - 1.2 * u)
          .attr("text-anchor", "middle").attr("dominant-baseline", "central").text("G");
        if (names) gText.append("text").attr("class", "angle-label").attr("x", sx + 0.3 * u + 4).attr("y", yy - 1.2 * u)
          .attr("dominant-baseline", "central").text(`G${i + 1}`);
        gBus.append("circle").attr("class", "sym-hit").attr("data-hit", `gen:${i}`)
          .attr("cx", sx).attr("cy", yy - 1.05 * u).attr("r", Math.max(0.45 * u, 10))
          .append("title").text(`Generator at bus ${i + 1} (${String(b.Type)})`);
      }
      if (isLoad(b)) {
        const lx = xl + 0.45 * u;
        gBus.append("line").attr("class", "sym").attr("x1", lx).attr("x2", lx).attr("y1", yy).attr("y2", yy + 0.75 * u);
        gBus.append("path").attr("class", "sym-load")
          .attr("d", `M${lx - 0.17 * u},${yy + 0.75 * u}L${lx + 0.17 * u},${yy + 0.75 * u}L${lx},${yy + 1.02 * u}Z`);
        if (names) gText.append("text").attr("class", "angle-label").attr("x", lx + 0.17 * u + 4).attr("y", yy + 0.9 * u)
          .attr("dominant-baseline", "central").text(`Load ${i + 1}`);
        gBus.append("rect").attr("class", "sym-hit").attr("data-hit", `load:${i}`)
          .attr("x", lx - Math.max(0.25 * u, 6)).attr("y", yy + 8)
          .attr("width", Math.max(0.5 * u, 12)).attr("height", Math.max(1.02 * u - 8, 10))
          .append("title").text(`Load at bus ${i + 1}`);
      }
      if (isSolar(b)) {   // a PV module hanging from the right end of the bar; dimmed while the sun is down
        const px = xr - 0.45 * u, pw = Math.max(0.34 * u, 4), ph = Math.max(0.44 * u, 5), py = yy + 0.55 * u;
        const cls = `sym solar${night ? " night" : ""}`;
        gBus.append("line").attr("class", cls).attr("x1", px).attr("x2", px).attr("y1", yy).attr("y2", py);
        gBus.append("rect").attr("class", `${cls} panel`).attr("x", px - pw).attr("y", py).attr("width", 2 * pw).attr("height", ph);
        if (u >= 16) {
          gBus.append("path").attr("class", cls)
            .attr("d", `M${px},${py}V${py + ph}M${px - pw},${py + ph / 2}H${px + pw}`);
        }
        if (names) gText.append("text").attr("class", "angle-label").attr("x", px).attr("y", py + ph + 10)
          .attr("text-anchor", "middle").text(`Solar ${i + 1}`);
        gBus.append("rect").attr("class", "sym-hit").attr("data-hit", `solar:${i}`)
          .attr("x", px - Math.max(pw, 6)).attr("y", yy + 8).attr("width", 2 * Math.max(pw, 6))
          .attr("height", Math.max(py + ph - yy - 8, 10))
          .append("title").text(`Solar at bus ${i + 1}${night ? " (the sun is down)" : ""}`);
      }
      if (isBank(b)) {   // switched capacitor bank: plates under the middle of the bar, dimmed while all out
        const n = ctl?.steps[i], of = ctl?.of ?? 4;
        const cx = X(x), pw = Math.max(0.2 * u, 4), gap = Math.max(0.1 * u, 2), py = yy + 0.5 * u;
        const cls = `sym bank${n === 0 ? " off" : ""}`;
        gBus.append("path").attr("class", cls)
          .attr("d", `M${cx},${yy}V${py}M${cx - pw},${py}H${cx + pw}M${cx - pw},${py + gap}H${cx + pw}`
            + `M${cx},${py + gap}V${py + gap + 0.2 * u}`);
        const label = n === null || n === undefined ? `C ${i + 1}` : `C ${n}/${of}`;
        if (names) gText.append("text").attr("class", "angle-label").attr("x", cx + pw + 4).attr("y", py + gap / 2)
          .attr("dominant-baseline", "central").text(label);
        gBus.append("rect").attr("class", "sym-hit").attr("data-hit", `bank:${i}`)
          .attr("x", cx - Math.max(pw, 6)).attr("y", yy + 8).attr("width", 2 * Math.max(pw, 6))
          .attr("height", Math.max(py + gap + 0.2 * u - yy - 8, 10))
          .append("title").text(`Switched bank at bus ${i + 1}`
            + (n === null || n === undefined ? "" : `: ${n} of ${of} steps in`));
      }
      if (isUps(b)) {   // UPS / backup supply: a battery at the right end (left of a solar panel); lit while it carries a dark bus
        const on = dark.has(i + 1), hrs = Number(b.Ups);
        const bx = xr - (isSolar(b) ? 1.1 : 0.45) * u, bw = Math.max(0.3 * u, 6), bh = Math.max(0.2 * u, 4), by = yy + 0.5 * u;
        const cls = `sym ups${on ? " on" : ""}`;
        gBus.append("path").attr("class", cls).attr("d", `M${bx},${yy}V${by}`);
        gBus.append("rect").attr("class", cls).attr("x", bx - bw / 2).attr("y", by).attr("width", bw).attr("height", bh);
        gBus.append("path").attr("class", cls).attr("d", `M${bx - bw / 6},${by + bh}v${bh / 3}h${bw / 3}v${-bh / 3}`);
        if (names) gText.append("text").attr("class", "angle-label").attr("x", bx + bw / 2 + 4).attr("y", by + bh / 2)
          .attr("dominant-baseline", "central").text(on ? `on UPS (${hrs} h)` : `UPS ${hrs} h`);
        gBus.append("rect").attr("class", "sym-hit").attr("data-hit", `ups:${i}`)
          .attr("x", bx - Math.max(bw / 2, 6)).attr("y", yy + 8).attr("width", 2 * Math.max(bw / 2, 6))
          .attr("height", Math.max(by + bh - yy - 4, 10))
          .append("title").text(`UPS / backup at bus ${i + 1}: carries the load for ${hrs} h`
            + (on ? " (it is doing so now: the bus has lost its supply)" : ""));
      }
      if (isMotor(b)) {   // induction motor: a circle with M hanging under the bar, left of the middle
        const r = Math.max(0.22 * u, 4), mx = X(x) - Math.max(0.55 * u, 8), my = yy + Math.max(1.3 * u, 14) + r;   // under the load's label
        const cls = `sym motor${i === motor?.bus ? " on" : ""}`;
        gBus.append("line").attr("class", cls).attr("x1", mx).attr("x2", mx).attr("y1", yy).attr("y2", my - r);
        gBus.append("circle").attr("class", cls).attr("cx", mx).attr("cy", my).attr("r", r);
        if (u >= 16) gText.append("text").attr("class", "sym-label").attr("x", mx).attr("y", my)
          .attr("text-anchor", "middle").attr("dominant-baseline", "central").text("M");
        const st = STARTERS.find(([id]) => id === (String(b.Starter ?? "") || "DOL"))?.[1] ?? String(b.Starter);
        const size = Number(b.Motor) * (c.settings.units === "actual" ? 1 : c.settings.base);
        gBus.append("rect").attr("class", "sym-hit").attr("data-hit", `motor:${i}`)
          .attr("x", mx - Math.max(r, 6)).attr("y", yy + 8).attr("width", 2 * Math.max(r, 6))
          .attr("height", Math.max(my + r - yy - 8, 10))
          .append("title").text(`Motor at bus ${i + 1}: ${size.toFixed(1)} MW, ${st.toLowerCase()}`
            + `${i === motor?.bus ? "" : ". The Motor tool (M) starts it."}`);
      }
      if (isConv(b)) {   // converter: a box with a diagonal hanging under the bar, right of the middle
        const r = Math.max(0.22 * u, 4), qx = X(x) + Math.max(0.55 * u, 8), qy = yy + Math.max(1.3 * u, 14) + r;
        const cls = `sym conv${harm ? " on" : ""}`;
        gBus.append("path").attr("class", cls)
          .attr("d", `M${qx},${yy}V${qy - r}M${qx - r},${qy - r}H${qx + r}V${qy + r}H${qx - r}ZM${qx - r},${qy + r}L${qx + r},${qy - r}`);
        const size = Number(b.Conv) * (c.settings.units === "actual" ? 1 : c.settings.base);
        gBus.append("rect").attr("class", "sym-hit").attr("data-hit", `conv:${i}`)
          .attr("x", qx - Math.max(r, 6)).attr("y", yy + 8).attr("width", 2 * Math.max(r, 6))
          .attr("height", Math.max(qy + r - yy - 8, 10))
          .append("title").text(`Converter at bus ${i + 1}: ${size.toFixed(1)} MW of the load, ${Number(b.Pulse) === 12 ? 12 : 6}-pulse`
            + `${harm ? "" : ". The Converter tool (H) shows its harmonics."}`);
      }
      const dipText = starting && Number.isFinite(dip) && dip >= 1 ? `  -${dip.toFixed(1)} %` : "";
      gText.append("text").attr("class", "bus-label").attr("x", xl + 2).attr("y", yy - 7)
        .attr("style", (hb && dist >= dlim / 2) || (fv && kept < 90) || dipText ? `fill: ${colour}` : null)
        .text(hb && values ? `${i + 1}  ${dist.toFixed(dist >= 10 ? 1 : 2)} %`
          : fv && values ? `${i + 1}  ${kept.toFixed(0)} %`
          : Number.isFinite(v) && values ? `${i + 1}  ${v.toFixed(3)}${dipText}` : `${i + 1}`);
      if (s.view.angles && res && values) {
        gText.append("text").attr("class", "angle-label").attr("x", xl + 0.9 * u).attr("y", yy + 15)
          .text(`${Number(res["Angle (deg)"]).toFixed(2)}°`);
      }
    });

    if (s.view.flows && flowRows && values) {
      G.routes.forEach((pts, k) => {
        if (!pts || (od && k === s.outage) || isOpen(c.lines[k]!) || relay.has(k)) return;
        const f = flowRows[od && s.outage !== null && k > s.outage ? k - 1 : k] as Rec | undefined;
        if (!f || pts.length < 2) return;
        const [at, dir] = longest(pts);
        const horiz = Math.abs(dir[0]) > Math.abs(dir[1]);
        gText.append("text").attr("class", "flow-label").attr("x", horiz ? X(at[0]) : X(at[0]) + 5)
          .attr("y", horiz ? Y(at[1]) - 5 : Y(at[1])).attr("text-anchor", horiz ? "middle" : "start")
          .text(`${(Number(f.P_ij) * base).toFixed(1)} MW`);
      });
    }

    // short circuit: the kA each branch carries (the larger end), red dots running towards the fault
    const amps = flt ? flt.branches.map((r) => Math.max(Number(r["I from (kA)"]) || 0, Number(r["I to (kA)"]) || 0)) : [];
    if (flt && values) {
      G.routes.forEach((pts, k) => {
        if (!pts || pts.length < 2 || !(amps[k]! >= 0.005)) return;
        const [at, dir] = longest(pts);
        const horiz = Math.abs(dir[0]) > Math.abs(dir[1]);
        gText.append("text").attr("class", "flow-label fault-label").attr("x", horiz ? X(at[0]) : X(at[0]) + 5)
          .attr("y", horiz ? Y(at[1]) - 5 : Y(at[1])).attr("text-anchor", horiz ? "middle" : "start")
          .text(`${kA(amps[k]!)} kA`);
      });
    }
    // harmonics: the harmonic current in each branch (A), dots running the way its power goes
    const hamps = hrm ? (hj >= 0 ? hrm.branches.ih.map((r) => r[hj] ?? 0) : hrm.branches.i_rms) : [];
    const htop = Math.max(...hamps, 1e-12);
    if (hrm && values) {
      G.routes.forEach((pts, k) => {
        if (!pts || pts.length < 2 || !(hamps[k]! >= 0.05 * htop)) return;
        const [at, dir] = longest(pts);
        const horiz = Math.abs(dir[0]) > Math.abs(dir[1]);
        gText.append("text").attr("class", "flow-label harm-label").attr("x", horiz ? X(at[0]) : X(at[0]) + 5)
          .attr("y", horiz ? Y(at[1]) - 5 : Y(at[1])).attr("text-anchor", horiz ? "middle" : "start")
          .text(`${kA(hamps[k]!)} A`);
      });
    }
    let carry: Carry[] | null = null;
    if (hrm) {
      const way = hj >= 0 ? hrm.branches.dir_h.map((r) => r[hj] ?? 0) : hrm.branches.dir;
      carry = hamps.map((a, k) => ({ dir: a >= 0.05 * htop ? way[k] ?? 0 : 0, share: a / htop, over: false }));
    } else if (flt) {
      const top = Math.max(...amps, 1e-12);
      carry = flt.branches.map((r, k) => ({ dir: Number(r.Dir) || 0, share: amps[k]! / top, over: true }));
    } else if ((live || mrun) && now) {
      const pmax = now.flows.reduce((m, f) => Math.max(m, Math.abs(Number(f.P_ij)) || 0), 0);
      carry = now.flows.map((f, k) => {
        const P = Number(f.P_ij), rate = num(c.lines[k]?.Rate);
        return { dir: P > 1e-9 ? 1 : P < -1e-9 ? -1 : 0, share: rate > 0 ? Math.abs(P) * base / rate : Math.abs(P) / pmax,
          over: (now.loading[k] ?? 0) >= 100 };
      });
    }
    dots.set(carry ? dotPaths(c, G, carry, X, Y, vw, vh) : [], c.lines.length, !values, s.paused);

    if (rubber) {
      gOver.append("line").attr("class", "rubber").attr("x1", rubber.x0).attr("y1", rubber.y0)
        .attr("x2", rubber.x).attr("y2", rubber.y);
    }
  };

  /** kA as written on the diagram: 3.95, 12.4, 103. */
  const kA = (v: number) => v.toFixed(v >= 100 ? 0 : v >= 10 ? 1 : 2);

  /** The harmonics chip: what the converters do to the voltage, the order on screen, Results and Clear. */
  function drawHarm(harm: State["harm"], ha: HarmAns | null, hrm: HarmAns | null, hj: number): void {
    hch.hidden = !harm;
    if (!harm) return;
    const bad = !!ha?.problems;
    let text = "Harmonics · working it out...";
    if (bad) text = `Harmonics: ${ha!.problems![0] ?? "the data is not complete"}`;
    else if (hrm) {
      const key = hrm.orders.join(",") + `@${hrm.freq}`;
      if (key !== hchFor) {
        hchFor = key;
        hchOrder.replaceChildren(new Option("All orders (THD)", ""),
          ...hrm.orders.map((k) => new Option(`${nth(k)} (${k * hrm.freq} Hz)`, String(k))));
      }
      hchOrder.value = hj >= 0 ? String(hrm.orders[hj]) : "";
      const sm = hrm.summary, nc = hrm.converters.length;
      if (sm.verdict === "none") text = `Harmonics · ${sm.words}`;
      else if (hj < 0) {
        text = [`Harmonics from ${plural(nc, "converter")}`,
          `worst: bus ${sm.worst_bus} THD ${sm.worst_thd!.toFixed(1)} % (limit ${sm.limit} %)`,
          sm.over.length ? `over the limit at ${plural(sm.over.length, "bus", "buses")}` : "within IEEE 519"].join(" · ");
      } else {
        const col = hrm.vh.map((r) => r[hj] ?? 0), top = col.indexOf(Math.max(...col));
        const lim = Number(hrm.buses[top]?.["Limit one (%)"]);
        const n = hrm.buses.filter((b, i) => col[i]! > Number(b["Limit one (%)"])).length;
        text = [`${nth(hrm.orders[hj]!)} harmonic (${hrm.orders[hj]! * hrm.freq} Hz)`,
          `largest at bus ${top + 1}: ${col[top]!.toFixed(2)} % (limit ${lim} %)`,
          n ? `over the limit at ${plural(n, "bus", "buses")}` : "within its limit everywhere"].join(" · ");
      }
    }
    hchOrder.hidden = !hrm || hrm.orders.length === 0;
    hchText.textContent = text;
    hch.title = bad ? ha!.problems!.join("\n")
      : [text, ...(hrm ? [hrm.summary.words] : []), "Each converter feeds in the currents of an ideal converter (I1 / h at "
        + "orders 5, 7, 11, 13 ... for 6-pulse; 11, 13, 23, 25 ... for 12-pulse) and the network is solved once at every "
        + "order: lines and transformers R + jhX, capacitors, the rest of the load, generators behind x''d. Bus labels: % of "
        + "the bus's own voltage; branch labels: harmonic current in A. Limits: IEEE 519 by nominal voltage. "
        + "The case as entered (not the hour of the day); the upper bound of real converters.", ...(hrm?.notes ?? [])].join("\n");
    hch.classList.toggle("bad", bad || hrm?.summary.verdict === "over");
    hch.classList.toggle("up", !part.hidden);
  }

  /** The motor-start chip: the stage on screen and what it shows, the verdict. */
  function drawMotor(c: CaseData, motor: State["motor"], ma: MotorAns | null, mot: MotorAns | null): void {
    mch.hidden = !motor;
    if (!motor) return;
    mchStages.forEach((b, k) => {
      b.classList.toggle("on", k === mStage);
      b.setAttribute("aria-pressed", String(k === mStage));
    });
    const i = motor.bus, b = c.bus[i]!;
    const st = STARTERS.find(([id]) => id === (String(b.Starter ?? "") || "DOL"))?.[1] ?? String(b.Starter);
    const bad = !!ma?.problems;
    let text = `Motor at bus ${i + 1} · working it out...`;
    if (bad) text = `Motor start: ${ma!.problems![0] ?? "the data is not complete"}`;
    else if (mot) {
      const head = `Motor at bus ${i + 1} (${mot.motor_mw.toFixed(1)} MW, ${st.toLowerCase()})`;
      const sg = mot.stages[mStage]!;
      const vb = (v: number | null) => (v === null ? "no solution" : `bus ${i + 1} ${v.toFixed(3)} pu`);
      const parts = [head];
      if (mStage === 0) parts.push("before: off", vb(mot.v_before));
      else if (mStage === 2) parts.push("running", vb(mot.v_running));
      else if (!sg.ok) parts.push("starting: no solution (voltage collapse)");
      else {
        parts.push(`starting: ${vb(mot.v_starting)}, dip ${(mot.dip[i] ?? 0).toFixed(1)} %`,
          `current ${kA(mot.start_ka!)} kA (${(mot.start_ka! / mot.rated_ka).toFixed(1)} x rated)`,
          `torque ${mot.torque!.toFixed(0)} % of rated`);
        if (mot.worst !== null && mot.worst_dip !== null) parts.push(`next deepest bus ${mot.worst} -${mot.worst_dip.toFixed(1)} %`);
      }
      parts.push(mot.verdict === "ok" ? "starts" : mot.verdict === "deep" ? "too deep" : "does not start");
      text = parts.join(" · ");
    }
    mchText.textContent = text;
    mch.title = bad ? ma!.problems!.join("\n")
      : [text, ...(mot ? [mot.words] : []), "Three load flows: before (the motor off), starting (at standstill it is a fixed "
        + "impedance drawing about 6 x its rated current at power factor 0.3; tap changers and banks held) and running. "
        + `Limits: the motor's bus keeps ${MOTOR_VMIN.toFixed(2)} pu, no other bus dips more than ${MOTOR_DIP} %. `
        + "The case as entered (not the hour of the day); no run-up time.", ...(mot?.notes ?? [])].join("\n");
    mch.classList.toggle("bad", bad || (!!mot && mot.verdict !== "ok"));
    mch.classList.toggle("up", !part.hidden);
  }

  /** The short-circuit chip: the currents at the fault (IEC 60909 names), the fault type, Clear. */
  function drawFault(fault: State["fault"], fa: ReturnType<typeof faultAnswer>,
    flt: ReturnType<typeof faultAnswer>): void {
    fch.hidden = !fault;
    if (!fault) return;
    fchKind.value = fault.kind;
    const words = FAULT_KINDS.find(([id]) => id === fault.kind)?.[1] ?? fault.kind;
    const head = `${words} short circuit at bus ${fault.bus + 1}`;
    const bad = !!fa?.problems;
    let text = `${head} · working it out...`;
    if (bad) text = `Short circuit: ${fa!.problems![0] ?? "the data is not complete"}`;
    else if (flt) {
      const parts = [head];
      if (!(flt.ik_ka > 0)) {
        parts.push(fault.kind === "SLG" || fault.kind === "DLG" ? "no current: no source or no earthed neutral in reach"
          : "no current: no generator or grid connection in reach");
      } else {
        parts.push(`Ik'' ${kA(flt.ik_ka)} kA`, `peak ip ${kA(flt.ip_ka)} kA`);
        if (flt.ib_ka !== null) parts.push(`breaking Ib ${kA(flt.ib_ka)} kA`);
        if (flt.sk_mva !== null) parts.push(`Sk'' ${flt.sk_mva.toFixed(0)} MVA`);
        if (fault.kind === "SLG" || fault.kind === "DLG") parts.push(`earth current ${kA(flt.ie_ka)} kA`);
      }
      text = parts.join(" · ");
    }
    fchText.textContent = text;
    fch.title = bad ? fa!.problems!.join("\n")
      : [text, "IEC 60909: the equivalent voltage source at the fault, largest currents (c = 1.10 above 1 kV), "
        + `loads left out, buses without a base kV at ${SC_KV} kV. Not checked against IEC TR 60909-4.`,
      ...(flt?.notes ?? [])].join("\n");
    fch.classList.toggle("bad", bad);
    fch.classList.toggle("up", !part.hidden);
  }

  /** The branches on screen that carry something, as pixel polylines in the
   *  direction it goes (dir 1: From -> To). Speed follows the share. */
  /** The cascade chip: what is open, what trips next, how it ended. */
  function drawCascade(c: CaseData, steps: CascadeStep[] | null, at: number): void {
    cas.hidden = !steps;
    if (!steps) return;
    const last = steps.length - 1, st = steps[at]!, open = casFor!.cascade!.open;
    const opened = `${plural(open.length, "breaker")} open (${open.slice(0, 3).map((k) => lineName(c, k)).join(", ")}`
      + `${open.length > 3 ? ", ..." : ""})`;
    let text: string;
    if (at < last) {
      const nx = steps[at + 1]!;
      const head = at === 0 ? opened : `Cascade, trip ${at} of ${last}: ${lineName(c, st.trip!)} out`;
      text = `${head} · next: ${lineName(c, nx.trip!)} at ${nx.trip_pct!.toFixed(0)} % of its rating`;
    } else if (last > 0) text = `Cascade over: ${casSummary(steps, at)}`;
    else text = `${opened} · ${casSummary(steps, at) || "nothing above its rating"}`;
    casText.textContent = cas.title = text;
    cas.classList.toggle("bad", st.dead.length > 0);
    casReplay.hidden = last === 0 || at < last || calm.matches;
    cas.classList.toggle("up", !part.hidden);
  }

  function dotPaths(c: CaseData, G: Geo, carry: Carry[], X: (x: number) => number,
    Y: (y: number) => number, vw: number, vh: number): DotPath[] {
    const out: DotPath[] = [];
    // how far a route's end is from a bus bar, in diagram units
    const off = (p: Pt, i: number) =>
      Math.hypot(Math.max(Math.abs(p[0] - G.cx[i]!) - G.w[i]! / 2, 0), p[1] - G.cy[i]!);
    G.routes.forEach((route, k) => {
      const w = carry[k];
      if (!route || route.length < 2 || !w || !w.dir || !(w.share > 0)) return;
      const pts: number[] = [];
      let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity, len = 0;
      route.forEach((p, j) => {
        const x = X(p[0]), y = Y(p[1]);
        if (j) len += Math.hypot(x - pts[2 * j - 2]!, y - pts[2 * j - 1]!);
        pts.push(x, y);
        x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y);
      });
      if (x1 < 0 || x0 > vw || y1 < 0 || y0 > vh || !(len > 0)) return;   // off screen
      const from = num(c.lines[k]!.From) - 1;
      const fromFirst = off(route[0]!, from) <= off(route[route.length - 1]!, from);
      if (fromFirst !== w.dir > 0) {   // run the points the way it goes
        for (let a = 0, b = pts.length - 2; a < b; a += 2, b -= 2) {
          [pts[a], pts[b]] = [pts[b]!, pts[a]!];
          [pts[a + 1], pts[b + 1]] = [pts[b + 1]!, pts[a + 1]!];
        }
      }
      out.push({ k, pts, len, speed: DOT_SLOW + DOT_SPEED * Math.min(w.share, 1.5), over: w.over });
    });
    return out;
  }

  /** Midpoint and unit direction of the longest segment of a route. */
  function longest(pts: Pt[]): [Pt, Pt] {
    let best = -1, at: Pt = pts[0]!, dir: Pt = [1, 0];
    for (let j = 1; j < pts.length; j++) {
      const a = pts[j - 1]!, b = pts[j]!;
      const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (len > best) {
        best = len;
        at = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
        dir = len > 0 ? [(b[0] - a[0]) / len, (b[1] - a[1]) / len] : [1, 0];
      }
    }
    return [at, dir];
  }

  // ---- interaction ----
  const toUnits = (e: Event): Pt => t.invert(d3.pointer(e, node));

  /** Select tool: drag a bar. Positions change only locally while dragging;
   *  the case (and the undo history) is updated once, on drag end. */
  function busDrag(i: number) {
    let grab: Pt = [0, 0];
    return d3.drag<SVGRectElement, unknown>()
      .filter((e: MouseEvent) => tool === "select" && !e.button && !e.ctrlKey)
      .on("start", (e: d3.D3DragEvent<SVGRectElement, unknown, unknown>) => {
        const c = getState().case;
        if (!c) return;
        const g = geo(c, null);
        const [ux, uy] = toUnits(e.sourceEvent as Event);
        grab = [ux - g.cx[i]!, uy - g.cy[i]!];
      })
      .on("drag", (e: d3.D3DragEvent<SVGRectElement, unknown, unknown>) => {
        const [ux, uy] = toUnits(e.sourceEvent as Event);
        drag = { i, x: snap(ux - grab[0]), y: snap(uy - grab[1]) };
        schedule();
      })
      .on("end", () => {
        const d = drag;
        drag = null;
        const c = getState().case;
        if (!d || !c) return;
        const p = placed(c);
        setState({ case: { ...p, bus: p.bus.map((b, k) => (k === d.i ? { ...b, x: stored(d.x), y: stored(d.y) } : b)) },
          selection: { kind: "bus", index: d.i } });
      });
  }

  const selectHit = (hit: Hit | null) => {
    const selection: Selection | null = !hit ? null
      : hit.kind === "branch" ? { kind: "branch", index: hit.i } : { kind: "bus", index: hit.i };
    setState({ selection });
  };

  const addGen = (c: CaseData, i: number) => {
    const b = c.bus[i]!;
    const selection: Selection = { kind: "bus", index: i };
    if (isGen(b)) return setState({ selection });
    const slack = c.bus.some((x) => x.Type === "Slack");
    editBus(placed(c), i, { Type: slack ? "PV" : "Slack", Pg: 0.5, V: 1.0 }, { selection });
  };

  const remove = (c: CaseData, hit: Hit) => {
    const p = placed(c);
    if (hit.kind === "bus") delBus(p, hit.i);
    else if (hit.kind === "branch") delLine(p, hit.i);
    else if (hit.kind === "gen") editBus(p, hit.i, { Type: "PQ", Pg: 0 });
    else if (hit.kind === "solar") editBus(p, hit.i, { Solar: 0 });
    else if (hit.kind === "bank") editBus(p, hit.i, { Bank: 0 });
    else if (hit.kind === "conv") editBus(p, hit.i, { Conv: 0 });
    else if (hit.kind === "ups") editBus(p, hit.i, { Ups: null });
    else if (hit.kind === "motor") editBus(p, hit.i, { Motor: 0 }, getState().motor?.bus === hit.i ? { motor: null } : {});
    else editBus(p, hit.i, { Pd: 0, Qd: 0 });
  };

  svg.on("click", (e: MouseEvent) => {
    const c = getState().case;
    if (!c) return;
    const hit = hitOf(e.target);
    if (hit?.breaker && tool === "select") {   // open or close the breaker; the line is selected too
      toggleBreaker(c, hit.i, { selection: { kind: "branch", index: hit.i } });
      lastClick = { key: "", t: 0 };
      return;
    }
    const onBus = hit && hit.kind !== "branch";
    if (tool === "bus" && !hit) {
      const [ux, uy] = toUnits(e);
      addBus(placed(c), { x: stored(ux), y: stored(uy) });
    } else if (tool === "gen") {
      if (onBus) addGen(c, hit.i);
    } else if (tool === "load") {
      if (onBus) editBus(placed(c), hit.i, { Pd: 0.5, Qd: 0.2 }, { selection: { kind: "bus", index: hit.i } });
    } else if (tool === "solar") {
      if (onBus && !isSolar(c.bus[hit.i]!)) {   // 0.2 pu, as MW where the case is in actual units
        editBus(placed(c), hit.i, { Solar: c.settings.units === "actual" ? 0.2 * c.settings.base : 0.2 },
          { selection: { kind: "bus", index: hit.i } });
      } else if (onBus) setState({ selection: { kind: "bus", index: hit.i } });
    } else if (tool === "bank") {
      const b = hit && onBus ? c.bus[hit.i]! : null;
      if (hit && b && b.Type === "PQ" && !isBank(b)) {   // 0.2 pu, as MVAr where the case is in actual units
        editBus(placed(c), hit.i, { Bank: c.settings.units === "actual" ? 0.2 * c.settings.base : 0.2 },
          { selection: { kind: "bus", index: hit.i } });
      } else if (hit && b) {
        setState({ selection: { kind: "bus", index: hit.i } });
        if (b.Type !== "PQ") log("warn", `Bus ${hit.i + 1} is a ${String(b.Type)} bus: its generator holds the voltage, `
          + "so a switched bank there would never act. Put it on a PQ bus.");
      }
    } else if (tool === "motor") {   // a motor on that bus (if none yet) and its start; the same bus again stops showing it
      if (hit && onBus) {
        const sel = { selection: { kind: "bus", index: hit.i } as Selection };
        if (!isMotor(c.bus[hit.i]!)) {   // 0.05 pu, as MW where the case is in actual units
          editBus(placed(c), hit.i, { Motor: c.settings.units === "actual" ? MOTOR_SIZE * c.settings.base : MOTOR_SIZE },
            { ...sel, motor: { bus: hit.i }, fault: null });
        } else if (getState().motor?.bus === hit.i) startMotor(null);
        else {
          setState(sel);
          startMotor(hit.i);
        }
      }
    } else if (tool === "conv") {   // the bus's load through a converter (if not yet), and the harmonics on the diagram
      if (hit && onBus) {
        const sel = { selection: { kind: "bus", index: hit.i } as Selection };
        const show = { harm: getState().harm ?? { order: null }, fault: null, motor: null };
        if (!isConv(c.bus[hit.i]!)) editBus(placed(c), hit.i, converterPatch(c, c.bus[hit.i]!), { ...sel, ...show });
        else setState({ ...sel, ...show });
      }
    } else if (tool === "fault") {   // a short circuit at that bus; the same bus again clears it
      if (hit && onBus) placeFault(getState().fault?.bus === hit.i ? null : hit.i);
    } else if (tool === "delete") {
      if (hit) remove(c, hit);
    } else if (tool !== "line" && tool !== "cable" && tool !== "trafo" && tool !== "dc") {
      selectHit(hit);
    }
    // Double-click, detected here: the first click redraws the diagram, so the
    // browser's dblclick (and click count) can be lost with the replaced
    // element. Two clicks on the same bus or line within 500 ms count.
    const key = hit ? `${hit.kind === "branch" ? "branch" : "bus"}:${hit.i}` : "";
    const double = !!key && key === lastClick.key && e.timeStamp - lastClick.t < 500;
    lastClick = double ? { key: "", t: 0 } : { key, t: e.timeStamp };
    if (double && hit && tool !== "delete") {
      selectHit(hit); // the Properties panel repaints synchronously
      document.querySelector<HTMLElement>(".ws-props .pgroup input:not([readonly]), .ws-props .pgroup select")?.focus();
    }
  });

  // Line / Transformer / DC link: press on bus A, drag a rubber band, release on bus B.
  node.addEventListener("pointerdown", (e) => {
    if ((tool !== "line" && tool !== "cable" && tool !== "trafo" && tool !== "dc") || e.button !== 0) return;
    const hit = hitOf(e.target);
    if (!hit || hit.kind === "branch") return;
    e.preventDefault();
    const [px, py] = d3.pointer(e, node);
    rubber = { from: hit.i, x0: px, y0: py, x: px, y: py };
    node.setPointerCapture(e.pointerId);
    schedule();
  });
  node.addEventListener("pointermove", (e) => {
    if (!rubber) return;
    [rubber.x, rubber.y] = d3.pointer(e, node);
    schedule();
  });
  node.addEventListener("pointerup", (e) => {
    if (!rubber) return;
    const from = rubber.from;
    rubber = null;
    schedule();
    const hit = hitOf(document.elementFromPoint(e.clientX, e.clientY));
    const c = getState().case;
    if (c && hit && hit.kind !== "branch" && hit.i !== from) {
      if (tool === "cable") {
        const to = hit.i + 1;
        void cablePatch(c, from + 1).then((p) => addLine(placed(getState().case ?? c), from + 1, to, p))
          .catch((err) => report(err, "Cable"));
      } else addLine(placed(c), from + 1, hit.i + 1, tool === "trafo" ? NEW_TRAFO : tool === "dc" ? newDc(c) : NEW_LINE);
    }
  });
  node.addEventListener("pointercancel", () => { rubber = null; schedule(); });

  window.addEventListener("keydown", (e) => {
    const s = getState();
    if (s.activeDoc !== "canvas" || !s.started || isTyping(e) || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === "Escape") {
      setTool("select");
    } else if (e.key === "Delete" || e.key === "Backspace") {
      e.preventDefault();
      const sel = s.selection;
      if (!sel || !s.case) setTool("delete");
      else if (sel.kind === "bus") delBus(placed(s.case), sel.index);
      else delLine(placed(s.case), sel.index);
    } else {
      const x = TOOLS.find((k) => k.key.length === 1 && k.key === e.key.toUpperCase());
      if (x) {
        e.preventDefault();
        setTool(x.id);
      }
    }
  });

  // ---- data: layout and the outage view ----
  const wantOutage = (s: State) => {
    if (!s.case || !s.results || s.outage === null || caseSig(s.case) !== s.solvedSig) return;
    if (outageData && outageData.k === s.outage && outageData.sig === s.solvedSig) return;
    const key = `${s.outage}|${s.solvedSig}`;
    if (key === outageAsked) return;
    outageAsked = key;
    const k = s.outage, sig = s.solvedSig;
    post<{ res: Rec[]; flows: Rec[]; cut_off: number[]; lost_load: number }>(`/api/outage/${k}`, s.case).then((o) => {
      outageData = { k, sig, res: o.res, flows: o.flows, cut: o.cut_off ?? [], lost: o.lost_load ?? 0 };
      schedule();
    }).catch((e) => report(e, "The outage case"));
  };

  const showWarn = (problems: string[]) => {
    warn.textContent = `Diagram: ${problems[0] ?? "the network is not finished"}`
      + (problems.length > 1 ? ` (+${problems.length - 1} more)` : "");
    warn.title = [...problems, "Press Run (F5) for the full list."].join("\n");
    warn.hidden = false;
  };

  /** The layout: straight from /api/layout when every bus has a position
   *  (only the routing is left: instant), otherwise as a job whose progress
   *  shows in a chip; null when a newer request replaced it. */
  const fetchLayout = async (c: CaseData, my: number): Promise<Layout | null> => {
    if (ownXY(c)) return post<Layout>("/api/layout", c);
    const t0 = performance.now();
    const j = await jobRun<Layout>("layout", c, (j) => {
      const on = j.status === "queued" || j.status === "running";
      if (my !== token) {   // replaced, perhaps before refresh knew this job: stop it
        if (on) void cancelJob(j.id).catch(() => {});
        return;
      }
      layJob = on ? j.id : null;
      lay.textContent = lay.title = `Laying out ${c.bus.length.toLocaleString("en-US")} buses: ${jobText(j)}`;
      lay.hidden = !on || performance.now() - t0 < 500;   // a quick layout shows no chip
    });
    return j.status === "done" ? j.result! : null;
  };

  /** Ask the server for the layout. An unfinished drawing is checked with
   *  /api/validate first (always 200, so the browser logs no failed
   *  request); it keeps the canvas, drawn from the buses' x, y, and a
   *  warning chip says what is missing. A layout job still running for an
   *  older request is stopped. */
  const refresh = async (c: CaseData) => {
    const my = ++token;
    if (layJob) void cancelJob(layJob).catch(() => {});
    layJob = null;
    lay.hidden = true;
    laying = !ownXY(c);
    const sig = sigOf(c);
    try {
      const v = await post<{ problems: string[] }>("/api/validate?open_ok=true", c);
      if (my !== token) return;
      if (v.problems.length) showWarn(v.problems);
      else {
        const L = await fetchLayout(c, my);
        if (my !== token) return;
        if (L) {
          layout = L;
          layoutFor = sig;
          warn.hidden = true;
        }
      }
    } catch (e) {
      if (my !== token) return;
      if (e instanceof ApiError && e.status === 422) showWarn(e.problems);
      else report(e, "The diagram layout");
    }
    laying = false;
    lay.hidden = true;
    fitIfNeeded();
    schedule();
  };

  const onState = (s: State) => {
    wantOutage(s);
    if ((s.case?.name ?? null) !== caseName) {
      caseName = s.case?.name ?? null;
      layout = null;
      layoutFor = null;
      needFit = true;
      warn.hidden = true;
    }
    const sig = sigOf(s.case);
    if (sig !== asked) {
      asked = sig;
      if (s.case) void refresh(s.case);
    }
    schedule();
  };
  subscribe(onState);
  onLive((a) => { syncCascade(a); schedule(); });
  onFault(schedule);
  onMotor((a) => { syncMotor(a); schedule(); });
  onHarm(schedule);
  syncCascade(liveAnswer());
  onState(getState());
});
