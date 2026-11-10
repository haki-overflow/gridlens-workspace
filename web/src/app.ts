// App core: API, busy bar, router, project state, actions.
// Sections follow the order of the files this one replaced; search for '// ----'.

// ---- api ---------------------------------------------------------------

// Fetch wrapper for the FastAPI server. Every call shows the progress bar;
// a 422 becomes an ApiError carrying the server's problem list.

export type Rec = Record<string, unknown>;
export interface Cplx { re: number | null; im: number | null; polar: string }

export class ApiError extends Error {
  constructor(public status: number, public problems: string[], public notes: string[] = []) {
    super(problems.join(" "));
  }
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(path, {
      method,
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, ["The GridLens server is not reachable. Start it with ./run_workspace.sh."]);
  }
  const data = (await r.json().catch(() => ({}))) as Rec;
  if (!r.ok) {
    const probs = Array.isArray(data.problems) ? (data.problems as string[])
      : [`Request failed (${r.status}).`];
    throw new ApiError(r.status, probs, Array.isArray(data.notes) ? (data.notes as string[]) : []);
  }
  return data as T;
}

export const get = <T>(path: string) => busy(call<T>("GET", path));
export const post = <T>(path: string, body: unknown) => busy(call<T>("POST", path, body));

// ---- busy --------------------------------------------------------------

// Thin progress bar under the toolbar. Requests nest: the bar shows while
// any is running. The screen is never blanked; views keep old results.
// While a study job runs the bar fills with its stage's progress instead.
let count = 0;
let bar: HTMLElement | null = null;

export function mountBusy(el: HTMLElement): void {
  bar = el;
}

function paint(): void {
  const pct = job?.total ? Math.min(100, (job.done / job.total) * 100) : null;
  bar?.classList.toggle("on", count > 0 || (job !== null && pct === null));
  bar?.classList.toggle("job", pct !== null);
  bar?.style.setProperty("--pct", `${pct ?? 0}%`);
}

export async function busy<T>(work: Promise<T>): Promise<T> {
  count += 1;
  paint();
  try {
    return await work;
  } finally {
    count -= 1;
    paint();
  }
}

// ---- jobs --------------------------------------------------------------

// Long work runs as server jobs (POST /api/jobs, polled, DELETE to stop):
// the full study (Run / Stop; only the toolbar and the progress bar listen,
// so a poll never repaints the documents) and the layout of a big case
// without positions (canvas.ts).
export interface Job<R = Study> {
  id: string; kind: string; status: "queued" | "running" | "done" | "failed" | "cancelled";
  stage: string; done: number; total: number | null; elapsed: number; eta: number | null;
  result?: R; problems?: string[]; notes?: string[];
}

const POLL_MS = 250;
const live = new Set<string>();   // jobs this page is waiting for

/** Start a job and poll it (sooner at first, so a quick one returns
 *  quickly) until it ends; every snapshot goes to onPoll. A failed job
 *  throws an ApiError with its problems. */
export async function jobRun<R>(kind: string, c: CaseData, onPoll: (j: Job<R>) => void): Promise<Job<R>> {
  let j = await post<Job<R>>("/api/jobs", { kind, case: c });
  live.add(j.id);
  try {
    onPoll(j);
    for (let wait = 40; j.status === "queued" || j.status === "running"; wait = Math.min(POLL_MS, wait * 2)) {
      await new Promise((ok) => setTimeout(ok, wait));
      j = await call<Job<R>>("GET", `/api/jobs/${j.id}`);
      onPoll(j);
    }
  } finally {
    live.delete(j.id);
  }
  if (j.status === "failed") throw new ApiError(422, j.problems ?? [], j.notes ?? []);
  return j;
}

export const cancelJob = (id: string) => call("DELETE", `/api/jobs/${id}`);

let job: Job | null = null;
let dropped = false;   // the results were cleared while it ran: ignore its answer
const jobListeners = new Set<(j: Job | null) => void>();

export const currentJob = () => job;

export function onJob(fn: (j: Job | null) => void): () => void {
  jobListeners.add(fn);
  return () => jobListeners.delete(fn);
}

function setJob(j: Job | null): void {
  job = j;
  paint();
  for (const fn of jobListeners) fn(j);
}

/** Stop the running study (Stop button; also when its results stop
 *  mattering: a new case, Reset). The study ends within one outage. */
export async function stop(drop = false): Promise<void> {
  if (drop && (job || starting)) dropped = true;
  if (!job) return;   // still being created: runJob stops it once it has an id
  await cancelJob(job.id).catch((e) => drop || report(e, "Stopping the study"));
}

/** "12 s", "3 min". */
export function duration(s: number): string {
  return s < 90 ? `${Math.max(1, Math.round(s))} s` : `${Math.round(s / 60)} min`;
}

/** "Line outages (N-1): 1,234 of 2,896 · about 40 s left". */
export function jobText(j: Job<unknown>): string {
  if (j.status === "queued") return `Waiting for another ${j.kind} to finish...`;
  const n = (v: number) => v.toLocaleString("en-US");
  if (j.total === 1) return `${j.stage}...`;   // one step: nothing to count
  const count = j.total ? `${n(j.done)} of ${n(j.total)}` : `${n(j.done)} so far`;
  const left = j.eta !== null && j.eta >= 1 ? ` · about ${duration(j.eta)} left` : "";
  return `${j.stage}: ${count}${left}`;
}

// a reload or a closed tab must not leave the server busy with jobs nobody waits for
window.addEventListener("pagehide", () => {
  for (const id of live) void fetch(`/api/jobs/${id}`, { method: "DELETE", keepalive: true }).catch(() => {});
});

function runJob(c: CaseData): Promise<Job> {
  let first = true;
  return jobRun<Study>("study", c, (j) => {
    setJob(j);
    if (first && dropped) void stop();   // the results were cleared while it was being created
    first = false;
  });
}

// ---- router ------------------------------------------------------------

// The 14 documents are grouped into 6 views, each with sub-tabs. Routes are
// #/<view>/<sub> (for example #/safety/n1); the older #/doc/<id> still works.
export interface SubView { id: string; label: string; doc: string }
export interface ViewDef {
  id: string; label: string; hint: string;
  needsRun: boolean; // results views stay "locked" until the first Run
  subs: SubView[];
}

/** Show working and Gauss-Seidel are for teaching-size cases (the API refuses bigger ones). */
export const TEACH_MAX = 30;

export const VIEWS: ViewDef[] = [
  { id: "network", label: "Network", hint: "Draw it, or fill in the tables", needsRun: false,
    subs: [{ id: "diagram", label: "Diagram", doc: "canvas" },
      { id: "tables", label: "Data tables", doc: "case-tables" }] },
  { id: "solve", label: "Solve", hint: "Run the load flow", needsRun: true,
    subs: [{ id: "results", label: "Results", doc: "load-flow" },
      { id: "methods", label: "Do the 3 methods agree?", doc: "solver-check" },
      { id: "report", label: "Report and download", doc: "report" }] },
  { id: "safety", label: "Safety check", hint: "Is the grid within limits?", needsRun: true,
    subs: [{ id: "n1", label: "If a line fails (N-1)", doc: "contingency" },
      { id: "pv", label: "How much more load? (PV curve)", doc: "pv-analysis" }] },
  { id: "faults", label: "Short circuit", hint: "Fault currents (IEC 60909)", needsRun: false,
    subs: [{ id: "iec", label: "IEC 60909", doc: "short-circuit" },
      { id: "quick", label: "Classical (3-phase)", doc: "fault-levels" },
      { id: "detailed", label: "Detailed (SLG, LL, DLG)", doc: "faults" }] },
  { id: "quality", label: "Power quality", hint: "Harmonics, supply interruptions", needsRun: false,
    subs: [{ id: "harmonics", label: "Harmonics", doc: "harmonics" },
      { id: "reliability", label: "Reliability of supply", doc: "reliability" }] },
  { id: "working", label: "Show working", hint: "The maths, step by step", needsRun: true,
    subs: [{ id: "ybus", label: "Admittance matrix (Ybus)", doc: "ybus" },
      { id: "iterations", label: "Iterations", doc: "iterations" },
      { id: "answer", label: "Worked answer", doc: "answer" }] },
  { id: "tools", label: "Tools", hint: "Calculators, no case needed", needsRun: false,
    subs: [{ id: "symmetrical", label: "Symmetrical components", doc: "symmetrical" },
      { id: "line", label: "Line parameters", doc: "line" },
      { id: "dispatch", label: "Economic dispatch", doc: "dispatch" }] },
];

const lastSub: Record<string, string> = {};

/** The view and sub-view a document belongs to. */
export function viewOf(doc: string): { view: ViewDef; sub: SubView } | null {
  for (const view of VIEWS) {
    const sub = view.subs.find((x) => x.doc === doc);
    if (sub) return { view, sub };
  }
  return null;
}

export function docHref(doc: string): string {
  const v = viewOf(doc);
  return v ? `#/${v.view.id}/${v.sub.id}` : `#/doc/${doc}`;
}

/** The document the URL points at (new #/view/sub, #/view, or legacy #/doc/id). */
export function currentDoc(fallback: string): string {
  const legacy = /^#\/doc\/([\w-]+)/.exec(location.hash);
  if (legacy) return legacy[1]!;
  const m = /^#\/([\w-]+)(?:\/([\w-]+))?/.exec(location.hash);
  const view = VIEWS.find((x) => x.id === m?.[1]);
  if (!view) return fallback;
  const sub = view.subs.find((x) => x.id === m?.[2])
    ?? view.subs.find((x) => x.id === lastSub[view.id]) ?? view.subs[0]!;
  return sub.doc;
}

export function onRoute(fallback: string, open: (id: string) => void): void {
  const go = () => {
    const doc = currentDoc(fallback);
    const v = viewOf(doc);
    if (v) lastSub[v.view.id] = v.sub.id;
    if (location.hash !== docHref(doc) && v) history.replaceState(null, "", docHref(doc));
    open(doc);
  };
  window.addEventListener("hashchange", go);
  go();
}

export function navigate(doc: string): void {
  if (location.hash !== docHref(doc)) location.hash = docHref(doc);
}

/** Open a view (its last-used sub-view, or the first). */
export function navigateView(viewId: string): void {
  const view = VIEWS.find((x) => x.id === viewId);
  if (!view) return;
  const sub = view.subs.find((x) => x.id === lastSub[viewId]) ?? view.subs[0]!;
  navigate(sub.doc);
}

// ---- state -------------------------------------------------------------

// Project state: the case, the last results, staleness, selection, open
// documents and view toggles. One store with a tiny pub/sub; saved to
// localStorage and exportable as a .gridlens.json file.

export interface Settings {
  method: string; tol: number; base: number; vmin: number; vmax: number;
  qlim: boolean; taps: boolean; shunts: boolean;
  init: string; fallback: boolean; freq: number; units: "pu" | "actual";
}
/** The 24 h day: hourly shares (00:00 to 23:00) of the entered load and of
 *  the solar peak; a missing curve is the server's default (GET /api/day). */
export interface Day { load?: number[]; sun?: number[] }
export interface CaseData { name: string; bus: Rec[]; lines: Rec[]; settings: Settings; day?: Day }
export interface Study extends Rec {
  res: Rec[]; flows: Rec[]; cmp: Rec[]; n1: Rec[]; ok: boolean; its: number;
  hist: number[]; method: string; tol: number; base: number; vmin: number; vmax: number;
  loss: number; load: number; slack_k: number; slack_p: number; summary: string;
  pv: { curve: Rec[]; lambda_max: number }; notes: string[]; qlog: Rec[];
  hint: string; solved_with: string; attempts: Rec[]; loading: Rec[];
  dc?: DcState[];
}
export interface Selection { kind: "bus" | "branch"; index: number }
export interface Msg { t: string; level: "info" | "ok" | "warn" | "error"; text: string }
export interface View { grid: boolean; flows: boolean; angles: boolean }

export interface State {
  case: CaseData | null;
  results: Study | null;
  solvedCase: CaseData | null; // the case the results belong to
  solvedSig: string | null;
  selection: Selection | null;
  started: boolean; // false until the user picks an example, a file or textbook data
  conversion: { zones: Rec[]; table: Rec[] } | null; // textbook per-unit check, for the worked answer
  outage: number | null; // index of the line shown tripped on the diagram
  live: boolean; // live mode: the load flow is solved again after every edit
  paused: boolean; // live mode: the flow dots stand still
  hour: number | null; // the 24 h day: the hour on the diagram (0 to 24); null = the case as entered
  fault: FaultAt | null; // a short circuit shown on the diagram: the bus (row index) and the fault type
  motor: { bus: number } | null; // a motor start shown on the diagram: the bus (row index) whose motor starts
  harm: { order: number | null } | null; // harmonics shown on the diagram: one order, or null = all of them (THD)
  openDocs: string[];
  activeDoc: string;
  view: View;
  messages: Msg[];
  fileName: string;
}

export const DEFAULT_SETTINGS: Settings = {
  method: "Newton-Raphson", tol: 1e-8, base: 100, vmin: 0.95, vmax: 1.1,
  qlim: false, taps: true, shunts: true,
  init: "flat", fallback: true, freq: 50, units: "pu",
};

const KEY = "gridlens.project";
const fresh = (): State => ({
  case: null, results: null, solvedCase: null, solvedSig: null, selection: null, started: false, outage: null, conversion: null,
  live: true, paused: false, hour: null, fault: null, motor: null, harm: null, openDocs: ["canvas"], activeDoc: "canvas",
  view: { grid: false, flows: false, angles: false }, messages: [],
  fileName: "untitled.gridlens.json",
});

function restore(): State {
  try {
    const raw = localStorage.getItem(KEY);
    if (raw) {
      const saved = JSON.parse(raw) as Partial<State>;
      const st = { ...fresh(), ...saved, messages: [] };   // messages belong to one session
      if (st.case) st.case = { ...st.case, settings: { ...DEFAULT_SETTINGS, ...st.case.settings } };
      return st;
    }
  } catch {
    /* corrupt or blocked storage: start fresh */
  }
  return fresh();
}

let state: State = restore();
type Listener = (s: State) => void;
const listeners = new Set<Listener>();
let saveTimer = 0;

export function getState(): State {
  return state;
}

export function subscribe(fn: Listener): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** Change the state. A new case is pushed onto the undo history unless
 *  history is false (undo / redo themselves, or the very first case).
 *  Clearing the results (a new case, an import, Reset) also drops a running
 *  study and the live answer: they would belong to the case that was replaced. */
export function setState(patch: Partial<State>, history = true): void {
  if ("results" in patch && patch.results === null) {
    void stop(true);
    dropLive();
    if (!("fault" in patch)) patch = { ...patch, fault: null };   // it belonged to the case that is gone
    if (!("motor" in patch)) patch = { ...patch, motor: null };
    if (!("harm" in patch)) patch = { ...patch, harm: null };
  }
  if (history && "case" in patch && patch.case !== state.case && state.case) {
    undoStack.push(state.case);
    if (undoStack.length > HISTORY) undoStack.shift();
    redoStack.length = 0;
  }
  state = { ...state, ...patch };
  for (const fn of listeners) fn(state);
  wantLive();
  wantFault();
  wantMotor();
  wantHarm();
  clearTimeout(saveTimer);
  saveTimer = window.setTimeout(() => {
    try {
      localStorage.setItem(KEY, JSON.stringify({ ...state, messages: [] }));
    } catch {
      /* quota / blocked: the project just isn't remembered */
    }
  }, 150);
}

// ---- undo history ------------------------------------------------------

// Up to 50 earlier cases. Every case edit pushes one (a drag pushes once, on
// drag end); undo / redo swap the case without pushing.
const HISTORY = 50;
const undoStack: CaseData[] = [];
const redoStack: CaseData[] = [];

export const canUndo = () => undoStack.length > 0;
export const canRedo = () => redoStack.length > 0;

function swapCase(from: CaseData[], to: CaseData[]): void {
  const c = from.pop();
  if (!c) return;
  if (state.case) to.push(state.case);
  const sel = state.selection;
  const keep = sel && (sel.kind === "bus" ? sel.index < c.bus.length : sel.index < c.lines.length);
  const fault = state.fault && state.fault.bus < c.bus.length ? state.fault : null;
  const motor = state.motor && state.motor.bus < c.bus.length ? state.motor : null;
  setState({ case: c, selection: keep ? sel : null, outage: null, fault, motor }, false);
}

export function undo(): void {
  swapCase(undoStack, redoStack);
}

export function redo(): void {
  swapCase(redoStack, undoStack);
}

export function caseSig(c: CaseData | null): string | null {
  // bar positions (x, y) only place the diagram; they do not change results.
  // Solar and the day curves only count at an hour of the day (daySig): Run
  // solves the case as entered. The short-circuit data (Sk, Sr, Xd, K0, Vector)
  // only count for a fault (faultSig), the motors (Motor, Starter) for a motor
  // start (motorSig), the converters (Conv, Pulse) for the harmonics: no load
  // flow uses them. The reliability data (Ups, Fail, Repair) and a cable's
  // type and length (Cable, Km: its R, X, B are what count) neither
  return c ? JSON.stringify([c.bus.map(({ x: _x, y: _y, Solar: _s, Sk: _k, Sr: _r, Xd: _d, K0: _z, Motor: _m,
    Starter: _t, Conv: _c, Pulse: _p, Ups: _u, ...b }) => b),
    c.lines.map(({ K0: _z, Vector: _v, Cable: _c, Km: _km, Fail: _f, Repair: _rp, ...l }) => l), c.settings]) : null;
}

/** What the day summary depends on: the case, its solar and its day curves. */
export function daySig(c: CaseData | null): string | null {
  return c ? JSON.stringify([caseSig(c), c.bus.map((b) => Number(b.Solar) || 0), c.day ?? null]) : null;
}

// ---- live --------------------------------------------------------------

// Live mode: every edit that changes the case is solved again with
// /api/loadflow (the load flow alone, no N-1 or P-V curve). The answer is
// kept out of the state and has its own listeners, like the jobs: only the
// diagram repaints when one arrives, and it is not written to localStorage.
// One request is in flight at a time; edits made meanwhile collapse into a
// single follow-up with the newest case. An answer is dropped when the case
// it was asked for has been replaced meanwhile (a new case, an import, Reset)
// or live mode was switched off: liveGen counts those moments.
export interface Live {
  sig: string | null;   // caseSig of the case it was solved for
  res: Rec[]; flows: Rec[]; ok: boolean; iterations: number; base: number; loss_mw: number;
  loading: (number | null)[];   // % of Rate per branch, in flows order
  day?: Moment;         // asked at an hour of the day: the readout of that moment
  cascade?: Cascade;    // a breaker is open: what the overload relays did (res, flows = the last step)
  play?: boolean;       // a breaker was just clicked: the diagram plays the steps
  controls?: Controls;  // tap changers and switched banks, where they ended (none in the case: absent)
  dc?: DcState[];       // the DC links that run, what each does (none in the case: absent)
}

/** A DC link at the load flow's voltages (dclink.states): MW taken at From and delivered at To,
 *  MVAr each end draws (negative = feeds in), and for an LCC link its angles, taps and DC values. */
export interface DcState {
  k: number; tech: string; send: number; receive: number;
  p_from_mw: number; p_to_mw: number; q_from_mvar: number; q_to_mvar: number; loss_mw: number;
  alpha?: number; gamma?: number; tap_r?: number; tap_i?: number; vd_r?: number; vd_i?: number; id?: number; limited?: string;
}

// Tap changers (ULTC) and switched banks (controls.py): the server moves them
// between load flows until every controlled voltage is inside its band. A
// tap holds the bus named in its branch's Ctrl at Vref; a bank (bus column
// Bank, pu at 1 pu voltage) goes in and out in `of` equal steps.
export interface Controls {
  taps: (number | null)[];    // per branch: the tap it ended on, null for a fixed tap
  steps: (number | null)[];   // per bus: bank steps in, null where there is no bank
  of: number;                 // steps per bank
  log: { Round: number; Element: string; Action: string; Detail: string }[];
  settled: boolean;           // false: the load flow failed or the controls never came to rest
}
/** Tap range and step (as controls.py): plus or minus 10 % in 32 steps. */
export const TAP = { min: 0.9, max: 1.1, step: 0.00625 } as const;

/** One moment of the day (MW): the demand, the solar produced, what the Slack buses generate. */
export interface Moment { hour: number; load_mw: number; solar_mw: number; slack_mw: number }

// Trip + cascade: while a breaker is open (a line with InService 0) the
// answer comes from /api/cascade instead: the case as it stands, then one
// step per branch its overload relay takes out, worst first. Buses left
// without supply are dark (dead), not an error.
export interface CascadeStep {
  trip: number | null;       // the branch row that tripped to give this step (null in the first)
  trip_pct: number | null;   // its loading when it tripped
  res: Rec[]; flows: Rec[]; loading: (number | null)[];
  dead: number[];            // bus numbers without supply
  collapsed: number[][];     // parts lost to voltage collapse
  lost_mw: number; loss_mw: number;
  controls?: Controls;       // the tap changers and banks in this step
}
export interface Cascade { steps: CascadeStep[]; open: number[] }

/** The breaker of a line is open (the line is out of service). */
export const isOpen = (l: Rec) => l.InService !== undefined && l.InService !== null && Number(l.InService) === 0;

let liveAns: Live | null = null;
const liveListeners = new Set<(a: Live | null) => void>();
let liveCase: CaseData | null = null;   // the case object last looked at
let liveSig: string | null = null;      // its signature: asked for, or already answered
let liveHour: number | null = null;     // the hour last looked at
let liveBusy = false, liveAgain = false;
let liveDown = false;                   // the server did not answer: said once
let liveGen = 0;                        // goes up when answers on their way stop mattering
let playNext = false;                   // a breaker was clicked: the next cascade answer is played

export const liveAnswer = () => liveAns;

/** Live mode is showing a converged load flow (the diagram's voltages and flows). */
export const liveShown = (s: State = state) => s.live && !!liveAns?.ok;

export function onLive(fn: (a: Live | null) => void): () => void {
  liveListeners.add(fn);
  return () => liveListeners.delete(fn);
}

function setLive(a: Live | null): void {
  if (a === liveAns) return;
  liveAns = a;
  for (const fn of liveListeners) fn(a);
}

/** Forget the answer shown and any on its way; the next look solves again. */
function dropLive(): void {
  liveGen += 1;
  liveCase = liveSig = null;
  setLive(null);
  dropDay();
}

/** Called after every state change: ask for a new answer when the case
 *  itself changed (moving a bar does not change it). */
function wantLive(): void {
  if (!state.live || !state.case) {
    if (liveSig !== null || liveAns) dropLive();
    return;
  }
  if (state.case === liveCase && state.hour === liveHour) return;
  liveCase = state.case;
  liveHour = state.hour;
  // at an hour of the day the answer also follows the hour, the solar and the curves
  const sig = state.hour === null ? caseSig(state.case) : `${state.hour}|${daySig(state.case)}`;
  wantDay();
  if (sig === liveSig) return;
  liveSig = sig;
  void liveSolve();
}

async function liveSolve(): Promise<void> {
  if (liveBusy) {
    liveAgain = true;
    return;
  }
  liveBusy = true;
  try {
    do {
      liveAgain = false;
      const c = state.case, sig = liveSig, gen = liveGen;
      if (!c || !state.live) break;
      const at = state.hour === null ? "" : `&hour=${state.hour}`;
      try {
        // soft: bad data comes back as 200 {problems}, so a drawing in progress
        // does not fill the browser console with failed requests
        const out = c.lines.some(isOpen) ? await cascadeSolve(c, at)
          : await call<Omit<Live, "sig"> & { problems?: string[] }>("POST", `/api/loadflow?soft=true${at}`, c);
        if (gen !== liveGen) continue;   // stale: it belongs to a case that is gone
        liveDown = false;
        const play = playNext && !liveAgain;   // played once the answer is the newest case's
        if (play) playNext = false;
        setLive(out.problems ? null : { ...out, sig, play });   // the diagram's warning chip says what is wrong
      } catch (e) {
        if (gen !== liveGen) continue;
        setLive(null);
        if (!liveDown) {
          liveDown = true;
          report(e, "Live mode");
        }
      }
    } while (liveAgain);
  } finally {
    liveBusy = false;
  }
}

/** /api/cascade as a live answer: the diagram's numbers are the last step's. */
async function cascadeSolve(c: CaseData, at = ""): Promise<Omit<Live, "sig"> & { problems?: string[] }> {
  const out = await call<Cascade & { base: number; day?: Moment; problems?: string[] }>("POST", `/api/cascade?soft=true${at}`, c);
  if (out.problems) return { res: [], flows: [], ok: false, iterations: 0, base: 0, loss_mw: 0, loading: [], problems: out.problems };
  const last = out.steps[out.steps.length - 1]!;
  return { res: last.res, flows: last.flows, ok: true, iterations: 0, base: out.base, loss_mw: last.loss_mw,
    loading: last.loading, day: out.day, cascade: { steps: out.steps, open: out.open }, controls: last.controls };
}

// ---- day ---------------------------------------------------------------

// The 24 h day (timeline.py). With the Day toggle on, State.hour is the hour
// on the diagram: the live answer is asked at that hour (loads scaled by the
// day's load curve, solar fed in), and /api/timeline gives the whole day in
// one answer for the strip chart under the diagram. Like the live answer it
// is kept out of the state: one request in flight, asked a moment after the
// last edit (a slider drag is many edits), dropped when the case is replaced.
// Run and the full study stay on the case as entered (19:00, no sun).
export interface DayRow {
  hour: number; load_mw: number; solar_mw: number; slack_mw: number | null; loss_mw: number | null;
  vmin: number | null; vmax: number | null; max_loading: number | null; over: number | null;
  low: number | null; high: number | null; dead: number | null; lost_mw: number | null;
  trips: number | null; ok: boolean;
}
export interface DaySeries { sig: string | null; load: number[]; sun: number[]; rows: DayRow[] }

export const DAY_STEP = 0.25;   // h: the hour slider's step and the summary's rows
export const DAY_START = 19;    // the hour the Day toggle opens at: the case as entered
const DAY_WAIT = 300;           // ms after the last edit before the day is asked again

let dayAns: DaySeries | null = null;
const dayListeners = new Set<(d: DaySeries | null) => void>();
let dayKey: string | null = null;       // daySig asked for, or already answered
let dayTimer = 0, dayBusy = false, dayAgain = false, dayGen = 0;

export const daySeries = () => dayAns;

export function onDay(fn: (d: DaySeries | null) => void): () => void {
  dayListeners.add(fn);
  return () => dayListeners.delete(fn);
}

function setDay(d: DaySeries | null): void {
  if (d === dayAns) return;
  dayAns = d;
  for (const fn of dayListeners) fn(d);
}

function dropDay(): void {
  dayGen += 1;
  dayKey = null;
  clearTimeout(dayTimer);
  setDay(null);
}

/** Called with wantLive: ask for the day again when what it depends on changed. */
function wantDay(): void {
  if (!state.live || !state.case || state.hour === null) {
    if (dayKey !== null || dayAns) dropDay();
    return;
  }
  const key = daySig(state.case);
  if (key === dayKey) return;
  const first = dayKey === null;
  dayKey = key;
  clearTimeout(dayTimer);
  dayTimer = window.setTimeout(() => void daySolve(), first ? 0 : DAY_WAIT);
}

async function daySolve(): Promise<void> {
  if (dayBusy) {
    dayAgain = true;
    return;
  }
  dayBusy = true;
  try {
    do {
      dayAgain = false;
      const c = state.case, key = dayKey, gen = dayGen;
      if (!c || key === null) break;
      try {
        const out = await call<Omit<DaySeries, "sig"> & { problems?: string[] }>("POST", "/api/timeline?soft=true", c);
        if (gen !== dayGen) continue;
        setDay(out.problems ? null : { ...out, sig: key });
      } catch {
        if (gen === dayGen) setDay(null);   // live mode already said the server is away
      }
    } while (dayAgain);
  } finally {
    dayBusy = false;
  }
}

/** Day toggle: on opens at 19:00 (the case as entered), off returns to it. */
export function toggleDay(): void {
  setState({ hour: state.hour === null ? DAY_START : null });
}

/** Move the day's clock (0 to 24 h). */
export function setHour(hour: number): void {
  if (state.hour !== null && hour !== state.hour) setState({ hour: Math.min(24, Math.max(0, hour)) });
}

/** Change the day's curves (Data tables > Day profile); undefined = the default day. One undo step. */
export function editDay(c: CaseData, day: Day | undefined): void {
  const { day: _old, ...rest } = c;
  setState({ case: day ? { ...rest, day } : rest });
}

/** "07:15" for 7.25. */
export function clock(hour: number): string {
  const m = Math.round(hour * 60);
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

// ---- fault -------------------------------------------------------------

// A short circuit on the diagram (iec60909.py): State.fault names the bus and
// the fault type, and /api/shortcircuit/fault says what flows where: the
// currents at the fault, the share of its voltage every bus keeps and the kA
// in every branch. No load flow is involved, so it works with Live off. Kept
// out of the state like the live answer: one request in flight, the newest
// fault wins, dropped when the case is replaced.
export interface FaultAt { bus: number; kind: string }
export interface FaultAns {
  key: string;            // the fault and the case it was worked out for
  bus: number; kind: string; c: number; kv: number;
  ik_ka: number; ip_ka: number; ib_ka: number | null; sk_mva: number | null; ie_ka: number;
  rx: number | null; kappa: number; phases_ka: number[];
  voltages: Rec[];        // Bus, Va, Vb, Vc: the share of the voltage before the fault
  branches: Rec[];        // From, To, I from (kA), I to (kA), Dir (1 = From to To, -1, 0)
  sources: Rec[];         // Bus, Kind, I (kA)
  notes: string[];
  problems?: string[];    // bad data: nothing else is filled in
}

/** Fault types as the API names them, and in words. */
export const FAULT_KINDS: [string, string][] = [["3-phase", "Three-phase"], ["SLG", "Line-to-earth"],
  ["LL", "Line-to-line"], ["DLG", "Two-line-to-earth"]];
export const SC_KV = 33;   // nominal kV of a bus that has none
export const SC_LEVEL = "max", SC_TMIN = 0.1;   // the diagram shows the largest currents, breakers at 0.1 s

let faultAns: FaultAns | null = null;
const faultListeners = new Set<(a: FaultAns | null) => void>();
let faultCase: CaseData | null = null, faultAt: FaultAt | null = null;   // last looked at
let faultKey: string | null = null;     // asked for, or already answered
let faultBusy = false, faultAgain = false, faultGen = 0;

export const faultAnswer = () => faultAns;

export function onFault(fn: (a: FaultAns | null) => void): () => void {
  faultListeners.add(fn);
  return () => faultListeners.delete(fn);
}

function setFault(a: FaultAns | null): void {
  if (a === faultAns) return;
  faultAns = a;
  for (const fn of faultListeners) fn(a);
}

/** What a fault's answer depends on: everything but the bar positions. */
const faultSig = (c: CaseData) => JSON.stringify([c.bus.map(({ x: _x, y: _y, ...b }) => b), c.lines, c.settings]);

/** Called after every state change: ask again when the fault or the case changed. */
function wantFault(): void {
  const f = state.fault, c = state.case;
  if (!f || !c) {
    if (faultKey !== null || faultAns) {
      faultGen += 1;
      faultCase = faultAt = faultKey = null;
      setFault(null);
    }
    return;
  }
  if (c === faultCase && f === faultAt) return;
  faultCase = c;
  faultAt = f;
  const key = `${f.bus}|${f.kind}|${faultSig(c)}`;
  if (key === faultKey) return;
  faultKey = key;
  void faultSolve();
}

async function faultSolve(): Promise<void> {
  if (faultBusy) {
    faultAgain = true;
    return;
  }
  faultBusy = true;
  try {
    do {
      faultAgain = false;
      const c = state.case, f = state.fault, key = faultKey, gen = faultGen;
      if (!c || !f || key === null) break;
      try {
        const out = await call<Omit<FaultAns, "key">>("POST", "/api/shortcircuit/fault?soft=true",
          { case: c, bus: f.bus + 1, kind: f.kind, level: SC_LEVEL, tmin: SC_TMIN, kv: SC_KV });
        if (gen === faultGen && !faultAgain) setFault({ ...out, key });
      } catch (e) {
        if (gen !== faultGen) continue;
        setFault(null);
        faultKey = null;   // asked again on the next change
        report(e, "The short circuit");
      }
    } while (faultAgain);
  } finally {
    faultBusy = false;
  }
}

/** Put a short circuit on bus i (row index) of the diagram, or with null take it away. */
export function placeFault(i: number | null): void {
  if (i === null) {
    if (state.fault) setState({ fault: null });
  } else setState({ fault: { bus: i, kind: state.fault?.kind ?? "3-phase" }, motor: null, harm: null });
}

export function setFaultKind(kind: string): void {
  if (state.fault && state.fault.kind !== kind) setState({ fault: { ...state.fault, kind } });
}

// ---- motor start -------------------------------------------------------

// An induction motor starting (motors.py): State.motor names the bus whose
// motor starts, and /api/motorstart answers three load flows, before /
// starting (the motor at standstill) / running, with the dip at every bus.
// Kept out of the state like the fault: one request in flight, the newest
// start wins, dropped when the case is replaced. It shows the case as
// entered (not the hour of the day), as Run does.
export interface MotorStage {
  ok: boolean;
  res?: Rec[]; flows?: Rec[]; loading?: (number | null)[]; loss_mw?: number;
  controls?: Controls;
}
export interface MotorAns {
  key: string;            // the start and the case it was worked out for
  bus: number; starter: string; share: number; motor_mw: number; rated_ka: number; start_mva_full: number;
  v_before: number | null; v_starting: number | null; v_running: number | null;
  start_ka: number | null; start_mva: number | null; torque: number | null;
  dip: (number | null)[];  // % per bus, before -> starting
  worst: number | null; worst_dip: number | null;
  verdict: "ok" | "deep" | "fails"; words: string;
  stages: MotorStage[];   // before, starting, running
  base: number;
  notes: string[];
  problems?: string[];    // bad data: nothing else is filled in
}

/** Starters as the API names them, and in words. */
export const STARTERS: [string, string][] = [["DOL", "Direct on line"], ["Star-delta", "Star-delta"],
  ["Autotransformer", "Autotransformer 65 %"]];
export const MOTOR_SIZE = 0.05;     // pu, a new motor (MW x base in actual units)
export const MOTOR_VMIN = 0.8, MOTOR_DIP = 10;   // the limits motors.py checks (pu at the motor, % elsewhere)

let motorAns: MotorAns | null = null;
const motorListeners = new Set<(a: MotorAns | null) => void>();
let motorCase: CaseData | null = null, motorAt: State["motor"] = null;   // last looked at
let motorKey: string | null = null;     // asked for, or already answered
let motorBusy = false, motorAgain = false, motorGen = 0;

export const motorAnswer = () => motorAns;

export function onMotor(fn: (a: MotorAns | null) => void): () => void {
  motorListeners.add(fn);
  return () => motorListeners.delete(fn);
}

function setMotor(a: MotorAns | null): void {
  if (a === motorAns) return;
  motorAns = a;
  for (const fn of motorListeners) fn(a);
}

/** Called after every state change: ask again when the start or the case changed. */
function wantMotor(): void {
  const m = state.motor, c = state.case;
  if (!m || !c) {
    if (motorKey !== null || motorAns) {
      motorGen += 1;
      motorCase = motorAt = motorKey = null;
      setMotor(null);
    }
    return;
  }
  if (c === motorCase && m === motorAt) return;
  motorCase = c;
  motorAt = m;
  const key = `${m.bus}|${faultSig(c)}`;   // everything but the bar positions
  if (key === motorKey) return;
  motorKey = key;
  void motorSolve();
}

async function motorSolve(): Promise<void> {
  if (motorBusy) {
    motorAgain = true;
    return;
  }
  motorBusy = true;
  try {
    do {
      motorAgain = false;
      const c = state.case, m = state.motor, key = motorKey, gen = motorGen;
      if (!c || !m || key === null) break;
      try {
        const out = await call<Omit<MotorAns, "key">>("POST", "/api/motorstart?soft=true",
          { case: c, bus: m.bus + 1, kv: SC_KV });
        if (gen === motorGen && !motorAgain) {
          setMotor({ ...out, key });
          if (!out.problems) log(out.verdict === "ok" ? "info" : "warn", `Motor start at bus ${m.bus + 1}: ${out.words}`);
        }
      } catch (e) {
        if (gen !== motorGen) continue;
        setMotor(null);
        motorKey = null;   // asked again on the next change
        report(e, "The motor start");
      }
    } while (motorAgain);
  } finally {
    motorBusy = false;
  }
}

/** Start the motor at bus i (row index) on the diagram, or with null stop showing it. */
export function startMotor(i: number | null): void {
  if (i === null) {
    if (state.motor) setState({ motor: null });
  } else setState({ motor: { bus: i }, fault: null, harm: null });
}

// ---- harmonics ---------------------------------------------------------

// Harmonics from converter loads (harmonics.py): State.harm says the
// diagram shows them (one order, or all of them as THD), and /api/harmonics
// answers the distortion at every bus and the harmonic current in every
// branch, for every order at once (so picking an order asks nothing new).
// Kept out of the state like the fault: one request in flight, the newest
// case wins, dropped when the case is replaced. It shows the case as
// entered (not the hour of the day), as Run does.
export interface HarmScan { bus: number; h: number[]; z_ohm: number[]; peaks: { h: number; z_ohm: number }[]; words: string }
export interface HarmAns {
  key: string;            // the case it was worked out for
  orders: number[];       // the orders the converters feed in
  buses: Rec[];           // Bus, kV, V1 (pu), THD (%), Limit (%), Largest, Largest (%), Limit one (%), OK
  vh: number[][];         // % of the bus's own voltage, bus x order
  branches: { From: number[]; To: number[]; i_rms: number[]; i1: number[]; ih: number[][]; dir: number[]; dir_h: number[][] };
  converters: { bus: number; mw: number; pulse: number; i1_a: number; thd_i: number }[];
  summary: { verdict: "none" | "ok" | "over"; worst_bus: number | null; worst_thd: number | null; limit: number | null;
    over: number[]; words: string };
  scan: HarmScan | null;
  base: number; freq: number;
  notes: string[];
  problems?: string[];    // bad data: nothing else is filled in
}

export const CONV_SIZE = 0.05;      // pu, the load a new converter brings to a bus that has none (MW x base in actual units)
export const PULSES = ["6", "12"];
/** 5 -> "5th", 23 -> "23rd". */
export const nth = (k: number) => `${k}${k % 100 >= 10 && k % 100 <= 20 ? "th" : ["th", "st", "nd", "rd"][k % 10] ?? "th"}`;

let harmAns: HarmAns | null = null;
const harmListeners = new Set<(a: HarmAns | null) => void>();
let harmCase: CaseData | null = null;   // last looked at
let harmKey: string | null = null;      // asked for, or already answered
let harmBusy = false, harmAgain = false, harmGen = 0;

export const harmAnswer = () => harmAns;

export function onHarm(fn: (a: HarmAns | null) => void): () => void {
  harmListeners.add(fn);
  return () => harmListeners.delete(fn);
}

function setHarm(a: HarmAns | null): void {
  if (a === harmAns) return;
  harmAns = a;
  for (const fn of harmListeners) fn(a);
}

/** Called after every state change: ask again when the case changed while the harmonics are shown. */
function wantHarm(): void {
  const c = state.case;
  if (!state.harm || !c) {
    if (harmKey !== null || harmAns) {
      harmGen += 1;
      harmCase = harmKey = null;
      setHarm(null);
    }
    return;
  }
  if (c === harmCase) return;
  harmCase = c;
  const key = faultSig(c);   // everything but the bar positions
  if (key === harmKey) return;
  harmKey = key;
  void harmSolve();
}

async function harmSolve(): Promise<void> {
  if (harmBusy) {
    harmAgain = true;
    return;
  }
  harmBusy = true;
  try {
    do {
      harmAgain = false;
      const c = state.case, key = harmKey, gen = harmGen;
      if (!c || !state.harm || key === null) break;
      try {
        const out = await call<Omit<HarmAns, "key">>("POST", "/api/harmonics?soft=true", { case: c, kv: SC_KV });
        if (gen === harmGen && !harmAgain) {
          setHarm({ ...out, key });
          if (!out.problems && out.summary.verdict !== "none") {
            log(out.summary.verdict === "ok" ? "info" : "warn", `Harmonics: ${out.summary.words}`);
          }
        }
      } catch (e) {
        if (gen !== harmGen) continue;
        setHarm(null);
        harmKey = null;   // asked again on the next change
        report(e, "The harmonics");
      }
    } while (harmAgain);
  } finally {
    harmBusy = false;
  }
}

/** What putting a converter on bus b changes: its whole load is drawn through
 *  it; a bus without a load gets one of CONV_SIZE first. */
export function converterPatch(c: CaseData, b: Rec): Rec {
  const pd = Number(b.Pd) || 0;
  if (pd > 0) return { Conv: pd };
  const size = c.settings.units === "actual" ? CONV_SIZE * c.settings.base : CONV_SIZE;
  return { Pd: size, Qd: 0.4 * size, Conv: size };
}

/** Show the harmonics on the diagram (order null = all of them, as THD), or with false stop showing them. */
export function showHarmonics(order: number | null | false): void {
  if (order === false) {
    if (state.harm) setState({ harm: null });
  } else setState({ harm: { order }, fault: null, motor: null });
}

export function isStale(s: State = state): boolean {
  return s.results !== null && caseSig(s.case) !== s.solvedSig;
}

export function log(level: Msg["level"], text: string): void {
  const t = new Date().toLocaleTimeString([], { hour12: false });
  setState({ messages: [...state.messages, { t, level, text }].slice(-200) });
}

/** Empty the message log (a new case, a new run, or the Clear button). */
export function clearMessages(): void {
  setState({ messages: [] });
}

// ---- file export / import ---------------------------------------------------
interface ProjectFile { gridlens: 1; case: CaseData; view: View }

export function exportProject(): void {
  if (!state.case) return;
  const file: ProjectFile = { gridlens: 1, case: state.case, view: state.view };
  const blob = new Blob([JSON.stringify(file, null, 2)], { type: "application/json" });
  const a = document.createElement("a");
  const name = state.fileName.endsWith(".gridlens.json") ? state.fileName
    : `${state.case.name.replace(/[^\w-]+/g, "_")}.gridlens.json`;
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
  log("info", `Exported ${name}.`);
}

/** Save a file the server makes (GET without a body, POST with one). */
async function saveFrom(path: string, name: string, body?: unknown): Promise<void> {
  const r = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) {
    const d = (await r.json().catch(() => ({}))) as { problems?: string[] };
    throw new ApiError(r.status, d.problems ?? [`${path} answered ${r.status}`]);
  }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await r.blob());
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
  log("info", `Saved ${name}.`);
}

/** The Excel case template (the 5-bus demo as an example), to fill in and open. */
export const excelTemplate = () => saveFrom("/api/template.xlsx", "gridlens-template.xlsx");

/** The case as an Excel workbook (the template's sheets), to edit in Excel and open again. */
export function exportExcel(): Promise<void> {
  const c = state.case;
  if (!c) return Promise.resolve();
  return saveFrom("/api/export.xlsx", `${c.name.replace(/[^\w-]+/g, "_")}.xlsx`, c);
}

/** File bytes as base64 (the API takes binary files that way). */
async function base64(file: File): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

export async function importProject(file: File): Promise<void> {
  const data = JSON.parse(await file.text()) as Partial<ProjectFile>;
  const c = data.case;
  if (!c || !Array.isArray(c.bus) || !Array.isArray(c.lines)) {
    throw new Error("not a GridLens project (expected a case with bus and lines).");
  }
  setState({
    case: { name: c.name ?? file.name, bus: c.bus, lines: c.lines,
            settings: { ...DEFAULT_SETTINGS, ...(c.settings ?? {}) }, ...(c.day ? { day: c.day } : {}) },
    view: { ...state.view, ...(data.view ?? {}) }, selection: null, fileName: file.name, started: true,
    results: null, solvedCase: null, solvedSig: null, outage: null, conversion: null, messages: [],
  });
  log("info", `Imported ${file.name}: ${c.bus.length} buses, ${c.lines.length} branches. Press Run.`);
}

// ---- actions -----------------------------------------------------------

// What the toolbar does: load presets, run the study, reset.

interface CaseOut { name: string; bus: Rec[]; lines: Rec[]; settings: typeof DEFAULT_SETTINGS }

interface Imported { name: string; bus: Rec[]; lines: Rec[]; settings: Partial<Settings>;
  notes: string[]; problems: string[] }

/** Open any case file: a .gridlens.json project, a MATPOWER .m file, an IEEE
 *  common data format file, the Excel template (.xlsx) or the CSV templates
 *  (bus and line CSV together). */
export async function importCaseFiles(files: File[]): Promise<void> {
  const json = files.find((f) => /\.json$/i.test(f.name));
  if (json) return importProject(json);
  const first = files[0];
  if (!first) return;
  const xlsx = files.find((f) => /\.xlsx$/i.test(f.name));
  const texts = xlsx ? [] : await Promise.all(files.map((f) => f.text()));
  let body: Rec = xlsx ? { filename: xlsx.name, data: await base64(xlsx) } : { filename: first.name, text: texts[0] };
  if (/\.csv$/i.test(first.name)) {
    const isLines = (t: string) => /(^|,)\s*From\s*,/i.test(t.split(/\r?\n/)[0] ?? "");
    const lines = texts.find(isLines), bus = texts.find((t) => !isLines(t));
    if (!bus) throw new Error("choose the bus CSV too (Type, V, Pg, ...), with the line CSV.");
    body = { filename: first.name, text: bus, lines_text: lines ?? null };
  }
  const d = await post<Imported>("/api/import", body);
  setState({
    case: { name: d.name, bus: d.bus, lines: d.lines, settings: { ...DEFAULT_SETTINGS, ...d.settings } },
    selection: null, started: true, results: null, solvedCase: null, solvedSig: null, outage: null,
    conversion: null, messages: [], fileName: `${d.name.replace(/[^\w-]+/g, "_")}.gridlens.json`,
  });
  log("info", `Imported ${first.name}: ${d.bus.length} buses, ${d.lines.length} branches.`);
  for (const n of d.notes) log("warn", n);
  for (const p of d.problems) log("error", p);
  navigate("canvas");   // the diagram fits itself once the layout of a new case arrives
}

export async function presets(): Promise<string[]> {
  return (await get<{ cases: string[] }>("/api/cases")).cases;
}

export async function loadPreset(name: string, chosen = true): Promise<void> {
  try {
    const c = await get<CaseOut>(`/api/case/${encodeURIComponent(name)}`);
    const prev = getState().case;
    setState({
      case: { name: c.name, bus: c.bus, lines: c.lines,
              settings: prev?.settings ?? { ...DEFAULT_SETTINGS } },
      selection: null, fileName: `${c.name.replace(/[^\w-]+/g, "_")}.gridlens.json`,
      results: null, solvedCase: null, solvedSig: null, outage: null, conversion: null, messages: [],
      ...(chosen ? { started: true } : {}),
    });
    log("info", `Loaded preset ${c.name}: ${c.bus.length} buses, ${c.lines.length} branches.`);
  } catch (e) {
    report(e, "Loading the preset");
  }
}

let starting = false;   // Run pressed, job not created yet

export async function run(): Promise<void> {
  const c = getState().case;
  if (!c || job || starting) return;
  starting = true;
  dropped = false;
  const sig = caseSig(c);
  clearMessages();   // the log shows the current run only
  log("info", `Running study (${c.settings.method}) on ${c.name}...`);
  try {
    const j = await runJob(c).finally(() => { starting = false; });
    if (dropped) return;
    if (j.status === "cancelled") {
      log("warn", "Study stopped. The results shown (if any) are from the last finished run.");
      return;
    }
    const out = j.result!;
    setState({ results: out, solvedCase: c, solvedSig: sig });
    for (const n of out.notes ?? []) log("warn", n);
    const loss = out.loss.toFixed(3);
    log(out.ok ? "ok" : "error", out.ok
      ? `Solved in ${out.its} iterations (${out.solved_with}). Losses ${loss} MW, slack P ${out.slack_p.toFixed(3)} MW.`
      : `Load flow did not converge (${(out.attempts ?? []).length} attempts: ` +
        `${(out.attempts ?? []).map((a) => `${a.Method}, ${a.Start} start`).join("; ")}).`);
    if (!out.ok && out.hint) log("error", out.hint);
    if (j.elapsed >= 2) log("info", `The study took ${duration(j.elapsed)}.`);
  } catch (e) {
    if (!dropped) report(e, "The study");
  } finally {
    setJob(null);
  }
}

export async function reset(): Promise<void> {
  const c = getState().case;
  setState({ results: null, solvedCase: null, solvedSig: null, selection: null });
  log("info", "Results cleared.");
  try {
    if (c && (await presets()).includes(c.name)) await loadPreset(c.name);
  } catch (e) {
    report(e, "Reset");
  }
}

export function report(e: unknown, what: string): void {
  if (e instanceof ApiError) {
    if (e.status === 422) {
      log("error", `${what} was refused: fix the data first.`);
      for (const p of e.problems) log("error", `  • ${p}`);
      for (const n of e.notes) log("warn", `  • ${n}`);
    } else {
      for (const p of e.problems) log("error", p);
    }
  } else {
    log("error", `${what} failed: ${e instanceof Error ? e.message : String(e)}`);
  }
}

// ---- case actions ------------------------------------------------------

// Shared by the diagram (canvas.ts), the Properties panel and the Data
// tables: each one is a single setState({case}), so one undo step.
type Extra = Partial<State>;

export const NEW_BUS: Rec = { Type: "PQ", V: 1, Pg: 0, Qg: 0, Pd: 0, Qd: 0, Bs: 0 };
export const NEW_LINE: Rec = { R: 0.01, X: 0.1, B: 0, Tap: 1 };
export const NEW_TRAFO: Rec = { R: 0, X: 0.1, B: 0, Tap: 1, Kind: "trafo" };
export const isDc = (l: Rec | undefined) => String(l?.Kind ?? "").toLowerCase() === "dc";
/** A new DC link (dclink.py): 0.1 pu from From to To, rated twice that, classic (LCC). */
export const newDc = (c: CaseData): Rec => ({ R: 0, X: 0, B: 0, Tap: 1, Kind: "dc", Tech: "LCC", DcLoss: 1,
  Pdc: c.settings.units === "actual" ? 0.1 * c.settings.base : 0.1, Rate: 0.2 * c.settings.base });
// ---- cables (cables.py): a library type and a length give R, X, B and Rate
export type CableType = { name: string; kv: number; r: number; x: number; c: number; amps: number };
let cableList: Promise<CableType[]> | null = null;
/** The cable library (GET /api/cables), asked once. */
export function cableTypes(): Promise<CableType[]> {
  cableList ??= get<{ types: CableType[] }>("/api/cables").then((d) => d.types)
    .catch((e) => { cableList = null; throw e; });
  return cableList;
}
export const CABLE_KM = 2;
/** The base kV of bus row i (1-based), or null when it has none. */
export const busKv = (c: CaseData, row: number): number | null => {
  const v = Number(c.bus[row - 1]?.kV);
  return v > 0 ? v : null;
};
/** The branch patch for km of cable `type` from bus row `from` (1-based):
 *  Kind cable, Cable, Km and R, X, B, Rate from /api/cable in the case's
 *  units. A bus without a kV takes the type's own rating. */
export async function cablePatch(c: CaseData, from: number, type?: string, km = CABLE_KM): Promise<Rec> {
  const types = await cableTypes();
  const kv = busKv(c, from);
  const t = types.find((x) => x.name === type)
    ?? types.find((x) => kv !== null && Math.abs(x.kv - kv) < 0.1 * x.kv) ?? types.find((x) => x.kv === 11)!;
  const s = c.settings;
  const r = await post<Rec & { notes: string[] }>("/api/cable", { type: t.name, km, kv: kv ?? t.kv,
    base: s.base, freq: s.freq, units: s.units === "actual" ? "actual" : "pu" });
  for (const note of r.notes) log("warn", note);
  return { Kind: "cable", Cable: t.name, Km: km, R: r.R, X: r.X, B: r.B, Tap: 1, Rate: r.Rate };
}
export const isCable = (l: Rec | undefined) => String(l?.Kind ?? "").toLowerCase() === "cable";

export const DC_TECHS: [string, string][] = [["LCC", "LCC (classic, thyristors)"], ["VSC", "VSC (voltage-source)"]];

const finite = (v: unknown) => v !== null && v !== "" && v !== undefined && Number.isFinite(Number(v));

/** A diagram position right of the other buses when they all carry x, y
 *  (so a new row keeps the drawing's positions), otherwise none. */
export function spareXY(bus: Rec[]): Rec {
  if (!bus.length || !bus.every((b) => finite(b.x) && finite(b.y))) return {};
  const snap = (v: number) => Math.round(v * 2) / 2;
  const xs = bus.map((b) => Number(b.x)), ys = bus.map((b) => Number(b.y));
  const low = Math.max(...ys);
  const row = xs.filter((_, i) => ys[i]! > low - 1);   // the lowest row
  // 8 units right of that row's last bus (room for its bar, up to ~6 units with
  // a generator, and the new one's 3); four to a row, then a new row 5 units down
  return row.length < 4 ? { x: snap(Math.max(...row)) + 8.001, y: snap(low) + 0.001 }
    : { x: snap(Math.min(...xs)) + 0.001, y: snap(low) + 5.001 };
}

/** Add a PQ bus (at diagram position `at`, or at a free spot by the others
 *  when they all carry x, y: spareXY) and select it. */
export function addBus(c: CaseData, at?: { x: number; y: number }, extra: Extra = {}): void {
  const nb: Rec = { ...NEW_BUS, ...(at ?? spareXY(c.bus)) };
  setState({ case: { ...c, bus: [...c.bus, nb] }, selection: { kind: "bus", index: c.bus.length }, ...extra });
}

/** Add a line (or, with NEW_TRAFO, a transformer) From -> To and select it. */
export function addLine(c: CaseData, from = 1, to = Math.min(2, c.bus.length), data: Rec = NEW_LINE): void {
  const nl: Rec = { From: from, To: to, ...data };
  setState({ case: { ...c, lines: [...c.lines, nl] }, selection: { kind: "branch", index: c.lines.length } });
}

export function delLine(c: CaseData, i: number): void {
  setState({ case: { ...c, lines: c.lines.filter((_, k) => k !== i) }, selection: null, outage: null });
}

/** Delete a bus: its lines go too and the buses after it are renumbered. */
export function delBus(c: CaseData, i: number): void {
  const fix = (v: unknown) => (Number(v) > i + 1 ? Number(v) - 1 : Number(v));
  const lines = c.lines.filter((l) => Number(l.From) !== i + 1 && Number(l.To) !== i + 1)
    .map((l) => ({ ...l, From: fix(l.From), To: fix(l.To) }));
  setState({ case: { ...c, bus: c.bus.filter((_, k) => k !== i), lines }, selection: null, outage: null, fault: null, motor: null });
}

export function editBus(c: CaseData, i: number, patch: Rec, extra: Extra = {}): void {
  setState({ case: { ...c, bus: c.bus.map((b, k) => (k === i ? { ...b, ...patch } : b)) }, ...extra });
}

/** A slider on bus i: every step changes the case with no undo step of its
 *  own (live mode solves each one); the last step (done) leaves one undo
 *  step back to start, the case before the drag. */
export function slideBus(start: CaseData, i: number, patch: Rec, done: boolean): void {
  const c = state.case ?? start;
  const next = { ...c, bus: c.bus.map((b, k) => (k === i ? { ...b, ...patch } : b)) };
  if (done && next.bus[i] !== start.bus[i] && daySig(next) !== daySig(start)) {
    undoStack.push(start);
    if (undoStack.length > HISTORY) undoStack.shift();
    redoStack.length = 0;
  }
  setState({ case: next }, false);
}

export function editLine(c: CaseData, i: number, patch: Rec, extra: Extra = {}): void {
  setState({ case: { ...c, lines: c.lines.map((l, k) => (k === i ? { ...l, ...patch } : l)) }, ...extra });
}

/** Click on a breaker: open the line (trip it) or close it again. One undo
 *  step; in live mode the cascade that follows is played on the diagram. */
export function toggleBreaker(c: CaseData, i: number, extra: Extra = {}): void {
  const l = c.lines[i];
  if (!l) return;
  playNext = state.live;
  editLine(c, i, { InService: isOpen(l) ? 1 : 0 }, extra);
}

/** Close every open breaker (one undo step). */
export function closeBreakers(c: CaseData): void {
  if (!c.lines.some(isOpen)) return;
  setState({ case: { ...c, lines: c.lines.map((l) => (isOpen(l) ? { ...l, InService: 1 } : l)) } });
}

export interface NewCase { name: string; base: number; freq: number; units: "pu" | "actual";
  start: "draw" | "tables" }

/** A blank case: one Slack bus (V = 1.0, 0 deg). "draw" opens the diagram with
 *  the Bus tool, "tables" opens Network > Data tables. */
export function newCase(o: NewCase = { name: "New network", base: 100, freq: 50, units: "pu", start: "draw" }): void {
  const slack: Rec = { ...NEW_BUS, Type: "Slack", x: 0.001, y: 0.001,
                       ...(o.units === "actual" ? { kV: 132 } : {}) };
  setState({
    case: { name: o.name || "New network", bus: [slack], lines: [],
            settings: { ...DEFAULT_SETTINGS, base: o.base, freq: o.freq, units: o.units } },
    results: null, solvedCase: null, solvedSig: null, selection: null, outage: null, conversion: null,
    started: true, messages: [], fileName: `${(o.name || "New_network").replace(/[^\w-]+/g, "_")}.gridlens.json`,
  });
  const u = o.units === "actual" ? "MW, MVAr, kV, ohm and uS (each bus needs its base kV)"
    : `per unit on ${o.base} MVA`;
  log("info", `New case "${o.name}": data in ${u}.`);
  if (o.start === "tables") {
    navigate("case-tables");
    return;
  }
  navigate("canvas");
  window.dispatchEvent(new CustomEvent("gl:tool", { detail: "bus" }));
  window.dispatchEvent(new CustomEvent("gl:fit"));
  log("info", "Add buses with the Bus tool (B), then lines (L), generators (G) and loads (D).");
}

/** The quick blank drawing (same as New case with the defaults). */
export function newNetwork(): void {
  newCase();
}

wantLive();   // a project restored from the last session is solved at once
wantFault();
