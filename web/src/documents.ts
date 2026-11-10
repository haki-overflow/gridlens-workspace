// Documents: registry, study views, textbook wizard.
// Sections follow the order of the files this one replaced; search for '// ----'.
import { CONV_SIZE, DEFAULT_SETTINGS, MOTOR_SIZE, NEW_BUS, NEW_LINE, SC_KV, STARTERS, TEACH_MAX, nth, showHarmonics, type HarmAns, addBus, addLine, clock, delBus, delLine, editBus, editDay, editLine, get, getState, isStale, log, navigate, post, report, setState, spareXY, subscribe, type CaseData, type Day, type Rec, type State, type Study } from "./app";
import { barChart, lineChart, phasorDiagram, stackedPlot } from "./charts";
import { type DocDef } from "./shell";
import { NEED_RUN, cards, cols2, csv, download, field, fmt, h, headline, matrix, notice, numIn, section, selectIn, subtabs, table, title, zip } from "./ui";

// ---- docs --------------------------------------------------------------

// Document registry: id -> title and how to mount it. The ids match the
// hash routes (#/doc/<id>).

export const DOC_TITLES: Record<string, string> = {
  canvas: "Network diagram",
  "case-tables": "Data tables",
  "load-flow": "Load flow results",
  "solver-check": "Do the 3 methods agree?",
  contingency: "If a line fails (N-1)",
  "pv-analysis": "How much more load? (PV curve)",
  "short-circuit": "Short circuit (IEC 60909)",
  "fault-levels": "Classical short circuit (3-phase)",
  faults: "Detailed short circuit (SLG, LL, DLG)",
  harmonics: "Harmonics (IEEE 519)",
  reliability: "Reliability of supply",
  ybus: "Admittance matrix (Ybus)",
  iterations: "Iterations",
  answer: "Worked answer",
  symmetrical: "Symmetrical components",
  line: "Line parameters",
  dispatch: "Economic dispatch",
  report: "Report and download",
};

type Mount = (el: HTMLElement) => void;
const mounts: Record<string, Mount> = {};

export function registerDoc(id: string, mount: Mount): void {
  mounts[id] = mount;
}

function unknown(id: string): Mount {
  return (el) => {
    el.append(h("h2", "", "Unknown document"),
      h("p", "cap", `There is no document called "${id}".`));
  };
}

function pending(id: string): Mount {
  return (el) => {
    el.append(h("h2", "", DOC_TITLES[id] ?? id),
      h("p", "cap", "Run the study to fill this view."));
  };
}

export function lookupDoc(id: string): DocDef {
  const title = DOC_TITLES[id];
  if (!title) return { id, title: id, mount: unknown(id) };
  return { id, title, flush: id === "canvas", mount: mounts[id] ?? pending(id) };
}

// ---- views -------------------------------------------------------------

// Document views. Each one renders from the last study (or its own API
// call on the solved case) and keeps showing the previous content while a
// new request runs, so the screen never blanks.

type Paint = (body: HTMLElement, r: Study, c: CaseData) => void;

/** A document drawn from the study results; redrawn only when they change. */
function resultsDoc(id: string, heading: string, cap: string, paint: Paint): void {
  registerDoc(id, (el) => {
    title(el, heading, cap);
    const stale = h("div", "headline bad");
    stale.textContent = "STALE: the case changed since these results. Press Run (F5).";
    const body = h("div");
    el.append(stale, body);
    let seen: Study | null | undefined;
    const draw = (s: State) => {
      stale.hidden = !isStale(s);
      if (s.results === seen) return;
      seen = s.results;
      body.replaceChildren();
      if (!s.results || !s.solvedCase) notice(body, NEED_RUN);
      else paint(body, s.results, s.solvedCase);
    };
    subscribe(draw);
    draw(getState());
  });
}

/** A document that calls its own endpoint on the solved case. inputs()
 *  builds the input row and returns a function giving the request body. */
const TEACHING = new Set(["ybus", "iterations", "answer"]); // Show working: small cases only

function apiDoc(id: string, heading: string, cap: string,
  inputs: (row: HTMLElement, refresh: () => void, c: CaseData) => () => Rec,
  path: string, paint: (body: HTMLElement, data: Rec, c: CaseData, req: Rec) => void,
  wrap = true): void {
  registerDoc(id, (el) => {
    title(el, heading, cap);
    const row = h("div", "inputs");
    const body = h("div");
    el.append(row, body);
    let seen: Study | null | undefined;
    let bodyFn: (() => Rec) | null = null;
    let token = 0;
    const refresh = async () => {
      const s = getState();
      if (!s.solvedCase || !bodyFn) return;
      const my = ++token;
      const big = TEACHING.has(id) && s.solvedCase.bus.length > TEACH_MAX;
      row.hidden = big;   // the method / α inputs do nothing on a case this size
      if (big) {
        body.replaceChildren(h("p", "cap", `Show working is for cases up to ${TEACH_MAX} buses; this one has `
          + `${s.solvedCase.bus.length}. The matrices and step-by-step tables would be too big to read; `
          + "the results pages have every number."));
        return;
      }
      const req = bodyFn();
      const sent = wrap ? { case: caseBody(s.solvedCase), ...req } : caseBody(s.solvedCase);
      try {
        const data = await post<Rec>(path, sent);
        if (my !== token) return; // a newer request superseded this one
        body.replaceChildren();
        paint(body, data, s.solvedCase, req);
      } catch (e) {
        report(e, heading);
      }
    };
    const draw = (s: State) => {
      if (s.results === seen) return;
      seen = s.results;
      if (!s.solvedCase) {
        row.replaceChildren();
        body.replaceChildren();
        notice(body, NEED_RUN);
        bodyFn = null;
        return;
      }
      row.replaceChildren();
      bodyFn = inputs(row, () => void refresh(), s.solvedCase);
      void refresh();
    };
    subscribe(draw);
    draw(getState());
  });
}

const caseBody = (c: CaseData) => ({ name: c.name, bus: c.bus, lines: c.lines, settings: c.settings });
const n = (x: unknown) => (typeof x === "number" ? x : NaN);

// ---------------------------------------------------------------- load flow
resultsDoc("load-flow", "Load flow results", "Bus voltages, generation, line flows and losses.",
  (el, r) => {
    const V = r.res.map((x) => n(x["V (pu)"]));
    const lo = Math.min(...V), hi = Math.max(...V);
    const busAt = (v: number) => r.res[V.indexOf(v)]?.Bus;
    el.append(cards([
      [`Slack P · bus ${r.slack_k}`, `${r.slack_p.toFixed(1)} MW`],
      ["Losses", `${r.loss.toFixed(2)} MW`, r.load ? `${(r.loss / r.load * 100).toFixed(1)} % of load` : ""],
      [`Min |V| · bus ${busAt(lo)}`, `${lo.toFixed(3)} pu`, `limit ${r.vmin}`, lo < r.vmin],
      [`Max |V| · bus ${busAt(hi)}`, `${hi.toFixed(3)} pu`, `limit ${r.vmax}`, hi > r.vmax],
    ]));
    const viol = r.res.filter((x) => n(x["V (pu)"]) < r.vmin || n(x["V (pu)"]) > r.vmax);
    el.append(section("Violations"), viol.length
      ? table(viol.map((x) => ({ Element: `Bus ${x.Bus}`, "Value (pu)": x["V (pu)"],
          "Limit (pu)": n(x["V (pu)"]) < r.vmin ? r.vmin : r.vmax })))
      : headline("No violations", "ok"));
    // bus table beside the voltage profile; branch flows (with loading) below
    const [left, right] = cols2(el);
    left.append(section("Bus results"));
    right.append(barChart(r.res.map((x) => String(x.Bus)), V, {
      title: "Voltage profile", yLabel: "|V| (pu)", digits: 4,
      lines: [{ y: r.vmin, label: `Vmin ${r.vmin}` }, { y: r.vmax, label: `Vmax ${r.vmax}` }],
      tone: (v) => (v < r.vmin || v > r.vmax ? "bad" : v < r.vmin + 0.02 || v > r.vmax - 0.02 ? "warn" : "") }));
    right.append(barChart(r.res.map((x) => String(x.Bus)), r.res.map((x) => n(x["Angle (deg)"])), {
      title: "Voltage angle", yLabel: "Angle (deg)", digits: 3 }));
    const bus = left, br = h("div");
    el.append(section("Branch flows"), br);
    bus.append(table(r.res, { scale: { P_inj: r.base, Q_inj: r.base },
      rename: { P_inj: "P inj (MW)", Q_inj: "Q inj (MVAr)" },
      digits: { "Angle (deg)": 3, P_inj: 2, Q_inj: 2 },
      bad: (x) => n(x["V (pu)"]) < r.vmin || n(x["V (pu)"]) > r.vmax }));
    const s = r.base;
    const ld = r.loading ?? [];
    const rated = ld.some((x) => n(x["Rate (MVA)"]) > 0);
    const flows = r.flows.map((f, k) => ({ ...f, "S (MVA)": ld[k]?.["S (MVA)"],
      ...(rated ? { "Loading (%)": ld[k]?.["Loading (%)"] } : {}) }));
    br.append(table(flows, {
      cols: ["From", "To", "P_ij", "Q_ij", "P_ji", "Q_ji", "Loss_P", "Loss_Q", "S (MVA)",
        ...(rated ? ["Loading (%)"] : [])],
      scale: { P_ij: s, Q_ij: s, P_ji: s, Q_ji: s, Loss_P: s, Loss_Q: s },
      rename: { P_ij: "P from (MW)", Q_ij: "Q from (MVAr)", P_ji: "P to (MW)",
        Q_ji: "Q to (MVAr)", Loss_P: "Loss (MW)", Loss_Q: "Loss (MVAr)" },
      digits: { P_ij: 2, Q_ij: 2, P_ji: 2, Q_ji: 2, Loss_P: 3, Loss_Q: 3, "S (MVA)": 2, "Loading (%)": 1 },
      bad: (x) => n(x["Loading (%)"]) > 100 }));
    if (r.dc?.length) {
      el.append(section("DC links"), table(r.dc.map((d) => ({ Link: `${r.flows[d.k]?.From}-${r.flows[d.k]?.To}`, Tech: d.tech,
        "Taken at From (MW)": d.p_from_mw, "Delivered at To (MW)": d.p_to_mw, "Loss (MW)": d.loss_mw,
        "Q drawn, From (MVAr)": d.q_from_mvar, "Q drawn, To (MVAr)": d.q_to_mvar,
        "Firing angle (°)": d.alpha ?? "-", "Tap, rectifier": d.tap_r ?? "-", "Tap, inverter": d.tap_i ?? "-",
        State: d.limited || "delivers the set power" })),
      { digits: { "Taken at From (MW)": 2, "Delivered at To (MW)": 2, "Loss (MW)": 3, "Q drawn, From (MVAr)": 2,
        "Q drawn, To (MVAr)": 2, "Firing angle (°)": 1, "Tap, rectifier": 3, "Tap, inverter": 3 }, bad: (x) => String(x.State).includes("too low") }),
      h("p", "cap", "A DC link is solved together with the AC network: each converter is a load or an infeed whose "
        + "reactive power follows from its own equations. The N-1 table and the P-V curve hold the links as they are here."));
    }
    if (r.qlog?.length) el.append(section("Generator Q limits: bus type switching"), table(r.qlog));
  });

// -------------------------------------------------------------- solver check
resultsDoc("solver-check", "Do the 3 methods agree?", "The same case through all three load-flow methods.",
  (el, r) => {
    const ran = r.cmp.filter((x) => x.Converged !== null);   // Gauss-Seidel is not run on big cases
    const ok = ran.every((x) => x.Converged);
    el.append(headline(!ok ? "Not every method converged."
      : ran.length === r.cmp.length ? "All three methods converge to the same answer."
        : `${ran.map((x) => x.Method).join(" and ")} converge to the same answer (Gauss-Seidel, a teaching `
          + `method, runs on cases up to ${TEACH_MAX} buses).`, ok ? "ok" : "bad"));
    const [left, right] = cols2(el);
    left.append(table(r.cmp), h("p", "cap", `Main run: ${r.solved_with ?? r.method}.`),
      ...((r.attempts ?? []).length > 1 ? [section("Attempts (automatic fallback)"), table(r.attempts)] : []));
    right.append(barChart(r.cmp.map((x) => String(x.Method).replace("Newton-Raphson", "NR")
      .replace("Fast Decoupled", "FD").replace("Gauss-Seidel", "GS")), r.cmp.map((x) => n(x.Iterations)), {
      title: "Iterations to converge", yLabel: "Iterations", digits: 0, from: 0 }));
    if (r.hist?.length > 1) {
      right.append(barChart(r.hist.map((_, i) => String(i)), r.hist.map((x) => Math.log10(Math.max(x, 1e-16))), {
        title: `Largest mismatch per iteration (log10), ${r.method}`, yLabel: "log10 mismatch", digits: 2 }));
    }
  });

// --------------------------------------------------------------- contingency
resultsDoc("contingency", "If a line fails (N-1)", "Each line removed in turn, case re-solved, ranked worst first.",
  (el, r) => {
    // insecure: no solution, load cut off, or a voltage outside the limits
    const insecure = (x: Rec) => x.Status === "FAILED" || n(x["Lost load (MW)"]) > 0 || n(x.Violations) > 0;
    const bad = r.n1.filter(insecure);
    const w = r.n1[0];
    if (w) {
      const tail = `${bad.length} of ${r.n1.length} outages insecure.`;
      el.append(headline(w.Status === "FAILED"
        ? `Worst outage: line ${w.Outage} leaves the case with no solution. ${tail}`
        : n(w["Lost load (MW)"]) > 0
          ? `Worst outage: line ${w.Outage} cuts off bus ${w["Buses cut off"]} (${fmt(w["Lost load (MW)"], 1)} MW of load lost). ${tail}`
          : `Worst outage: line ${w.Outage} → min |V| ${fmt(w["Min V (pu)"], 3)} pu at bus ${w["At bus"]}. ${tail}`,
      bad.length ? "bad" : "ok"));
    }
    const rated = r.n1.some((x) => n(x.Overloads) > 0);
    const cuts = r.n1.filter((x) => x.Status === "ISLANDED");
    const lostMax = Math.max(0, ...cuts.map((x) => n(x["Lost load (MW)"])));
    const tbl = table(r.n1, { bad: (x) => insecure(x) || n(x.Overloads) > 0,
      cols: ["Outage", "Status", "Violations", "Min V (pu)", "At bus", "Loss (pu)", "Buses violating",
        ...(rated ? ["Overloads", "Lines overloaded"] : []),
        ...(cuts.length ? ["Lost load (MW)", "Buses cut off"] : [])] });
    const seen: Record<string, number> = {};
    const lines = (getState().case?.lines ?? []).map((l) => {   // the server's branch names
      const key = `${l.From}-${l.To}`;
      seen[key] = (seen[key] ?? 0) + 1;
      return seen[key] === 1 ? key : `${key} (${seen[key]})`;
    });
    Array.from(tbl.querySelectorAll("tr")).slice(1).forEach((tr, i) => {
      const k = lines.indexOf(String(r.n1[i]?.Outage));
      if (k < 0) return;
      tr.classList.add("click");
      tr.title = "Show this outage on the diagram";
      tr.addEventListener("click", () => {
        setState({ outage: getState().outage === k ? null : k });
        navigate("canvas");
      });
    });
    const ok = r.n1.filter((x) => x.Status !== "FAILED");
    const worst = [...ok].sort((a, b) => n(a["Min V (pu)"]) - n(b["Min V (pu)"])).slice(0, 24);
    const [left, right] = cols2(el);
    left.append(cards([
      ["Outages studied", String(r.n1.length)],
      ["Insecure", String(bad.length), "no solution, lost load or voltage limits", bad.length > 0],
      ["No solution", String(r.n1.length - ok.length), "diverged", r.n1.length > ok.length],
      ...(cuts.length ? [["Cut buses off", String(cuts.length), lostMax > 0
        ? `up to ${fmt(lostMax, 1)} MW of load lost` : "no load lost", lostMax > 0] as
        [string, string, string, boolean]] : []),
      ...(rated ? [["With overloads", String(r.n1.filter((x) => n(x.Overloads) > 0).length), "", true] as
        [string, string, string, boolean]] : []),
    ]), h("p", "cap", "Click a row below to show that outage on the diagram (the tripped line is dashed)."));
    if (worst.length) {
      right.append(barChart(worst.map((x) => String(x.Outage)), worst.map((x) => n(x["Min V (pu)"])), {
        title: "Lowest voltage after each outage (worst first)", yLabel: "Min |V| (pu)", digits: 4,
        lines: [{ y: r.vmin, label: `Vmin ${r.vmin}` }],
        tone: (v) => (v < r.vmin ? "bad" : v < r.vmin + 0.02 ? "warn" : "") }));
    }
    el.append(section("All outages"), tbl);
  });

// --------------------------------------------------------------- PV analysis
resultsDoc("pv-analysis", "How much more load? (PV curve)", "Loads and generation scaled by λ until the case stops solving.",
  (el, r) => {
    const lam = r.pv.lambda_max;
    const curve = r.pv.curve;
    const last = curve[curve.length - 1] ?? {};
    const buses = Object.keys(last).filter((k) => k !== "lambda");
    const weak = buses.map((b) => ({ Bus: b, "|V| at nose (pu)": n(last[b]) }))
      .sort((a, b) => a["|V| at nose (pu)"] - b["|V| at nose (pu)"]);
    el.append(headline(`Loadability ${lam.toFixed(2)}x base: ${((lam - 1) * r.load).toFixed(0)} MW of extra load. ` +
      `Weakest bus: ${weak[0]?.Bus ?? "-"} (${fmt(weak[0]?.["|V| at nose (pu)"], 3)} pu at the nose).`,
    lam >= 1.5 ? "ok" : "bad"));
    const [c1, c2] = subtabs(el, ["P-V curves", "Weakest buses"], "pv");
    const lamX = curve.map((x) => n(x.lambda));
    const weakNames = new Set(weak.slice(0, 3).map((w) => w.Bus));
    const varying = buses.filter((b) => {
      const ys = curve.map((x) => n(x[b]));
      return Math.max(...ys) - Math.min(...ys) > 1e-6;
    });
    const mk = (f: (ys: number[]) => number[]) => varying.map((b) => ({
      name: b, y: f(curve.map((x) => n(x[b]))), dim: !weakNames.has(b),
    }));
    c1!.append(stackedPlot(lamX, [
      { yLabel: "|V| (pu)", series: mk((y) => y), hline: { y: r.vmin, label: `Vmin ${r.vmin}` } },
      { yLabel: "Drop from λ=0 (pu)", series: mk((y) => y.map((v) => v - y[0]!)) },
    ], { xLabel: "Load scaling λ (all loads and generation)", panelHeight: 150,
      vline: { x: lam, label: `λ max ${lam.toFixed(2)}` } }));
    c2!.append(table(weak, { digits: { "|V| at nose (pu)": 4 } }));
  });

// ------------------------------------------------- short circuit, IEC 60909
// The currents at every bus from /api/shortcircuit (iec60909.py). No load
// flow is behind it, so it needs no Run: it follows the case as it stands,
// a moment after the last edit, while it is the document on screen.
const SC_COLS = ["Bus", "Un (kV)", "Ik3 (kA)", "ip (kA)", "Ib (kA)", "Sk (MVA)", "R/X", "Ik1 (kA)", "Ik2 (kA)", "IkE2E (kA)"];
const SC_NAMES = { "Ik3 (kA)": "Ik'' 3-phase (kA)", "ip (kA)": "Peak ip (kA)", "Ib (kA)": "Breaking Ib (kA)",
  "Sk (MVA)": "Sk'' (MVA)", "Ik1 (kA)": "Ik'' line-earth (kA)", "Ik2 (kA)": "Ik'' line-line (kA)",
  "IkE2E (kA)": "Earth current, 2 lines-earth (kA)" };

registerDoc("short-circuit", (el) => {
  title(el, "Short circuit (IEC 60909)", "The short-circuit currents at every bus, by the equivalent voltage source "
    + "at the fault. No load flow is needed: it follows the case as you edit it.");
  const row = h("div", "inputs");
  const body = h("div");
  body.dataset.testid = "sc-body";
  el.append(row, body);
  const level = selectIn(["max", "min"], "max"), tmin = numIn(0.1, "0.01"), kv = numIn(SC_KV);
  row.append(field("Currents", level), field("Breaker delay tmin (s)", tmin), field("Nominal kV (buses without one)", kv));
  let seen: CaseData | null = null, timer = 0, token = 0;
  const refresh = async () => {
    const c = getState().case;
    const my = ++token;
    if (!c) return;
    try {
      const d = await post<Rec>("/api/shortcircuit?soft=true",
        { case: caseBody(c), level: level.value, tmin: Number(tmin.value), kv: Number(kv.value) });
      if (my !== token) return;   // a newer request superseded this one
      body.replaceChildren();
      for (const note of (d.notes as string[] | undefined) ?? []) body.append(h("div", "msg warn", note));
      if (d.problems) {
        body.prepend(...(d.problems as string[]).map((p) => h("div", "msg error", p)));
        return;
      }
      const t = d.table as Rec[];
      const top = [...t].sort((a, b) => n(b["Ik3 (kA)"]) - n(a["Ik3 (kA)"]))[0];
      const cf = d.level === "max" ? "largest currents, c = 1.10 above 1 kV" : "smallest currents, c = 1.00 above 1 kV";
      if (top) {
        body.prepend(headline(`Highest fault level: bus ${top.Bus}, Ik'' ${fmt(top["Ik3 (kA)"], 2)} kA, peak ip `
          + `${fmt(top["ip (kA)"], 2)} kA, Sk'' ${fmt(top["Sk (MVA)"], 0)} MVA (${cf})`));
      }
      const [left, right] = cols2(body);
      left.append(table(t, { cols: SC_COLS, rename: SC_NAMES, digits: { "Un (kV)": 1, "Ik3 (kA)": 2, "ip (kA)": 2,
        "Ib (kA)": 2, "Sk (MVA)": 0, "R/X": 3, "Ik1 (kA)": 2, "Ik2 (kA)": 2, "IkE2E (kA)": 2 } }));
      const names = t.map((x) => String(x.Bus)), hi = Math.max(...t.map((x) => n(x["Ik3 (kA)"])));
      right.append(barChart(names, t.map((x) => n(x["Ik3 (kA)"])), {
        title: "Initial short-circuit current Ik'' per bus (three-phase)", yLabel: "kA", digits: 2, from: 0,
        tone: (v) => (v === hi ? "warn" : "") }),
      barChart(names, t.map((x) => n(x["ip (kA)"])), {
        title: "Peak current ip per bus (three-phase)", yLabel: "kA", digits: 2, from: 0 }));
      body.append(h("p", "cap", "Method: IEC 60909-0. Every generator and grid connection is shorted behind its own "
        + "impedance, loads, line charging and shunts are left out, transformers sit on their rated ratio, and one source "
        + "c Un / √3 at the faulted bus drives the network. Peak ip by the 20 Hz equivalent frequency (method c); "
        + `breaking current Ib at tmin = ${fmt(d.tmin, 2)} s; corrections KG (generators) and KT (transformers). Not `
        + "included: motors, power-station units (KS), the steady-state current Ik. The numbers match closed forms worked "
        + "by hand; they have not been checked against the examples of IEC TR 60909-4."),
      h("p", "cap", "Short-circuit data (grid connections, generator ratings and x''d, zero-sequence ratios, vector "
        + "groups) is under Network > Data tables > Short circuit and Branches. To see one fault on the diagram, pick "
        + "the Fault tool (F) there and click a bus."));
    } catch (e) {
      report(e, "Short circuit");
    }
  };
  const ask = (wait: number) => {
    clearTimeout(timer);
    timer = window.setTimeout(() => void refresh(), wait);
  };
  for (const i of [level, tmin, kv]) i.addEventListener("change", () => ask(0));
  const draw = (s: State) => {
    if (s.activeDoc !== "short-circuit" || s.case === seen) return;
    const first = seen === null;
    seen = s.case;
    if (!s.case) {
      token += 1;
      body.replaceChildren();
      notice(body, "No case loaded.");
    } else ask(first ? 0 : 300);
  };
  subscribe(draw);
  draw(getState());
});

// ---------------------------------------------------------------- reliability
// How often and how long each bus loses supply when a branch fails, and what
// a UPS saves, from /api/reliability (reliability.py). Needs no Run: it follows
// the case a moment after the last edit while it is on screen.
interface RelAns {
  problems?: string[]; notes: string[]; base: number;
  buses: Rec[]; outages: Rec[]; lost: Record<string, number[]>; dark: number[]; over: number[];
  summary: { ens_mwh: number; load_mw: number; avg_hours: number; outages_cutting: number; outages: number;
    worst_bus: number | null; words: string };
  defaults: Record<string, { fail: number; repair: number }>;
}
const REL_COLS = ["Bus", "Load (MW)", "UPS (h)", "Failures (/yr)", "Without supply (h/yr)", "Reaching load (/yr)",
  "Load out (h/yr)", "Availability (%)", "ENS (MWh/yr)"];
const REL_NAMES = { "Failures (/yr)": "Loses supply (/yr)", "Reaching load (/yr)": "Load interrupted (/yr)",
  "ENS (MWh/yr)": "Energy not supplied (MWh/yr)" };
const OUT_COLS = ["From", "To", "Kind", "Fail (/yr)", "Repair (h)", "Trips", "Buses lost", "Lost load (MW)", "ENS (MWh/yr)"];

registerDoc("reliability", (el) => {
  title(el, "Reliability of supply", "How often and how long each bus is left without supply when a line, cable or "
    + "transformer fails, how much energy that costs a year, and what a UPS or standby generator at a bus saves. "
    + "It follows the case as you edit it.");
  const body = h("div");
  body.dataset.testid = "rel-body";
  el.append(body);
  let seen: CaseData | null = null, timer = 0, token = 0;
  const refresh = async () => {
    const c = getState().case;
    const my = ++token;
    if (!c) return;
    body.querySelector(".rel-wait")?.remove();
    body.prepend(h("p", "cap rel-wait", "Working: every branch out in turn..."));
    try {
      const d = await post<RelAns>("/api/reliability?soft=true", caseBody(c));
      if (my !== token) return;   // a newer request superseded this one
      body.replaceChildren();
      for (const note of d.notes ?? []) body.append(h("div", "msg warn", note));
      if (d.problems) {
        body.prepend(...d.problems.map((p) => h("div", "msg error", p)));
        return;
      }
      const sm = d.summary;
      body.prepend(headline(sm.words, sm.outages_cutting ? "bad" : "ok"));
      const worst = sm.worst_bus ? d.buses[sm.worst_bus - 1]! : null;
      body.append(cards([
        ["Energy not supplied", `${fmt(sm.ens_mwh, 1)} MWh/yr`, `of ${fmt(sm.load_mw, 1)} MW load`, sm.ens_mwh > 0],
        ["Average outage", `${fmt(sm.avg_hours, 2)} h/yr`, "per MW of load"],
        ["Outages that cut supply", String(sm.outages_cutting), `of ${sm.outages} branches`, sm.outages_cutting > 0],
        ["Out longest", worst ? `bus ${sm.worst_bus}` : "none", worst ? `${fmt(worst["Load out (h/yr)"], 2)} h/yr` : ""],
      ]));
      const load = d.buses.filter((r) => Number(r["Load (MW)"]) > 0 || Number(r["UPS (h)"]) > 0);
      const [left, right] = cols2(body);
      left.append(section("Buses with load"), table(load, { cols: REL_COLS, rename: REL_NAMES, maxHeight: 520,
        bad: (r) => Number(r["Load out (h/yr)"]) > 0,
        digits: { "Load (MW)": 1, "UPS (h)": 1, "Failures (/yr)": 3, "Without supply (h/yr)": 2, "Reaching load (/yr)": 3,
          "Load out (h/yr)": 2, "Availability (%)": 4, "ENS (MWh/yr)": 1 } }));
      right.append(barChart(load.map((r) => String(r.Bus)), load.map((r) => Number(r["Load out (h/yr)"]) || 0), {
        title: "Hours a year the load is out (after its UPS)", yLabel: "h/yr", digits: 2, from: 0,
        tone: (v) => (v > 0 ? "bad" : "") }));
      const hit = d.outages.filter((r) => r["Buses lost"]);
      body.append(section("Branch outages that cut supply"), hit.length
        ? table(hit, { cols: OUT_COLS, rename: { "Fail (/yr)": "Failures (/yr)", "ENS (MWh/yr)": "Energy not supplied (MWh/yr)" },
          maxHeight: 420, digits: { "Fail (/yr)": 3, "Repair (h)": 1, "Lost load (MW)": 1, "ENS (MWh/yr)": 1 } })
        : h("p", "cap", "None: every bus has a second path and nothing trips after an outage."));
      const save = h("button", "pbtn", "Save the outage table (CSV)");
      save.type = "button";
      save.dataset.testid = "rel-csv";
      save.addEventListener("click", () => download(new Blob([csv(d.outages)], { type: "text/csv" }), "reliability_outages.csv"));
      body.append(save);
      const dl = (k: string) => `${k} ${d.defaults[k]!.fail} a year, ${d.defaults[k]!.repair} h to repair`;
      body.append(h("p", "cap", "Method: each branch in service fails on its own (first-order outages), the overload "
        + "relays then act as in a cascade (worst overload trips first), and the buses left dark are out for the "
        + "branch's repair time. Per bus: how often it loses supply, hours a year without it, and what reaches the load "
        + "past its UPS: a UPS of T hours carries outages shorter than T, so with a repair time of mean r the load is "
        + "interrupted in e^(-T/r) of them, for r e^(-T/r) hours on average. Energy not supplied = load x hours out, "
        + "at the load as entered (the peak: an upper bound). A branch already above its rating is taken to be allowed "
        + "that loading. Not included: two outages at once, generator outages, switching to another feeder, relay "
        + "times. DC links do not fail."),
      h("p", "cap", `Typical values used where a branch has none (round numbers, not a standard): line ${dl("line")}; `
        + `cable ${dl("cable")}; transformer ${dl("trafo")}. Give a branch its own in Network > Data tables > `
        + "Branches (Fail, Repair) or its Properties; a UPS in Data tables > Backup supply or the bus's Properties."));
    } catch (e) {
      body.querySelector(".rel-wait")?.remove();
      report(e, "Reliability");
    }
  };
  const draw = (s: State) => {
    if (s.activeDoc !== "reliability" || s.case === seen) return;
    const first = seen === null;
    seen = s.case;
    clearTimeout(timer);
    if (!s.case) {
      token += 1;
      body.replaceChildren();
      notice(body, "No case loaded.");
    } else timer = window.setTimeout(() => void refresh(), first ? 0 : 300);
  };
  subscribe(draw);
  draw(getState());
});

// ------------------------------------------------------------------ harmonics
// The voltage distortion the converter loads cause, from /api/harmonics
// (harmonics.py). It runs its own load flow, so it needs no Run: it follows
// the case as it stands, a moment after the last edit, while it is on screen.
const HARM_COLS = ["Bus", "kV", "V1 (pu)", "THD (%)", "Limit (%)", "Largest", "Largest (%)", "Limit one (%)", "OK"];
const HARM_NAMES = { kV: "Nominal kV", "V1 (pu)": "Voltage (pu)", "Limit (%)": "THD limit (%)", Largest: "Largest order",
  "Largest (%)": "Its size (%)", "Limit one (%)": "Limit, one order (%)", OK: "Within limits" };

registerDoc("harmonics", (el) => {
  title(el, "Harmonics (IEEE 519)", "What the converter loads do to the voltage: the distortion at every bus against the "
    + "IEEE 519 limits, and a frequency scan that shows where the network resonates. It follows the case as you edit it.");
  const row = h("div", "inputs");
  const body = h("div");
  body.dataset.testid = "harm-body";
  el.append(row, body);
  const at = numIn(0, "1"), kv = numIn(SC_KV);
  at.dataset.testid = "harm-scan-bus";
  const show = h("button", "pbtn", "Show on the diagram");
  show.type = "button";
  show.dataset.testid = "harm-show";
  show.addEventListener("click", () => { showHarmonics(null); navigate("canvas"); });
  row.append(field("Frequency scan at bus (0 = the most distorted)", at), field("Nominal kV (buses without one)", kv), show);
  let seen: CaseData | null = null, timer = 0, token = 0;
  const refresh = async () => {
    const c = getState().case;
    const my = ++token;
    if (!c) return;
    try {
      const d = await post<HarmAns>("/api/harmonics?soft=true", { case: caseBody(c), kv: Number(kv.value), scan: Number(at.value) || 0 });
      if (my !== token) return;   // a newer request superseded this one
      body.replaceChildren();
      for (const note of d.notes ?? []) body.append(h("div", "msg warn", note));
      if (d.problems) {
        body.prepend(...d.problems.map((p) => h("div", "msg error", p)));
        return;
      }
      const sm = d.summary, t = d.buses, sc = d.scan!;
      body.prepend(headline(sm.words, sm.verdict === "over" ? "bad" : sm.verdict === "ok" ? "ok" : ""));
      if (sm.verdict !== "none") {
        const worst = t[sm.worst_bus! - 1]!;
        body.append(cards([
          ["Converters", String(d.converters.length), `${fmt(d.converters.reduce((a, x) => a + x.mw, 0), 1)} MW in all`],
          ["Worst THD", `${fmt(sm.worst_thd, 2)} %`, `bus ${sm.worst_bus}, limit ${sm.limit} %`, sm.worst_thd! > sm.limit!],
          ["Buses over a limit", String(sm.over.length), `of ${t.length}`, sm.over.length > 0],
          ["Largest order there", nth(n(worst.Largest)), `${fmt(worst["Largest (%)"], 2)} % (limit ${fmt(worst["Limit one (%)"], 1)} %)`,
            n(worst["Largest (%)"]) > n(worst["Limit one (%)"])],
        ]));
        const [left, right] = cols2(body);
        left.append(table(t.map((r) => ({ ...r, Largest: nth(n(r.Largest)), OK: r.OK ? "yes" : "no" })), { cols: HARM_COLS,
          rename: HARM_NAMES, bad: (r) => r.OK === "no", maxHeight: 560,
          digits: { kV: 1, "V1 (pu)": 3, "THD (%)": 2, "Limit (%)": 1, "Largest (%)": 2, "Limit one (%)": 1 } }));
        const names = t.map((x) => String(x.Bus));
        const lims = [...new Set(t.map((x) => n(x["Limit (%)"])))];
        right.append(barChart(names, t.map((x) => n(x["THD (%)"])), {
          title: "Voltage distortion (THD) per bus", yLabel: "THD (%)", digits: 2, from: 0,
          lines: lims.length === 1 ? [{ y: lims[0]!, label: `limit ${lims[0]} %` }] : [],
          tone: (_v, i) => (t[i]!.OK ? "" : "bad") }));
        const j = sc.bus - 1, one = n(t[j]!["Limit one (%)"]);
        right.append(barChart(d.orders.map(String), d.vh[j]!, {
          title: `Spectrum at bus ${sc.bus}: each order's share of the voltage`, yLabel: "% of the voltage", digits: 2, from: 0,
          lines: [{ y: one, label: `limit ${one} %` }], tone: (v) => (v > one ? "bad" : "") }));
      }
      body.append(section(`Frequency scan at bus ${sc.bus}`), h("p", "cap", sc.words),
        lineChart(sc.h, [{ name: `Bus ${sc.bus}`, y: sc.z_ohm }], {
          xLabel: `Order (multiples of ${d.freq} Hz)`, yLabel: "Impedance (ohm)", height: 300 }),
        h("p", "cap", "The impedance the network shows to a current fed in at that bus, order by order. A peak is a "
          + "parallel resonance, usually a capacitor bank against the supply's reactance (near order √(Sk / Qc)): a harmonic "
          + "current close to it makes a large voltage. Without capacitors or cables the curve only rises."));
      if (sc.peaks.length) {
        body.append(table(sc.peaks.map((p) => ({ Order: p.h, "Frequency (Hz)": p.h * d.freq, "Impedance (ohm)": p.z_ohm })),
          { digits: { Order: 1, "Frequency (Hz)": 0, "Impedance (ohm)": 2 } }));
      }
      if (d.converters.length) {
        body.append(section("Converters"), table(d.converters.map((x) => ({ Bus: x.bus, "Load (MW)": x.mw, Pulses: x.pulse,
          [`Current at ${d.freq} Hz (A)`]: x.i1_a, "Current distortion (%)": x.thd_i })),
        { digits: { "Load (MW)": 2, [`Current at ${d.freq} Hz (A)`]: 1, "Current distortion (%)": 1 } }));
      }
      body.append(h("p", "cap", "Method: harmonic penetration. The load flow gives every converter's current; each "
        + "converter then feeds in the currents of an ideal converter, I1 / h at orders 5, 7, 11, 13 ... (6-pulse) or 11, "
        + "13, 23, 25 ... (12-pulse) up to the 49th, and the network is solved once at every order: lines and transformers "
        + "R + jhX with their charging, capacitors, the rest of every load as a resistance beside a reactance, generators "
        + "behind x''d and grid connections behind their fault level (Data tables > Short circuit). Limits: IEEE 519 "
        + "voltage limits by nominal voltage (8 % THD up to 1 kV, 5 % to 69 kV, 2.5 % to 161 kV, 1.5 % above; one order "
        + "5 / 3 / 1.5 / 1 %). 1 / h is the upper bound of a real converter, so real distortion is somewhat lower. Not "
        + "included: skin effect, long-line corrections, triplen and even orders, filters."),
      h("p", "cap", "Converter loads are under Network > Data tables > Converters, or the Converter tool (H) on the "
        + "diagram, which also shows the distortion and the harmonic currents there."));
    } catch (e) {
      report(e, "Harmonics");
    }
  };
  const ask = (wait: number) => {
    clearTimeout(timer);
    timer = window.setTimeout(() => void refresh(), wait);
  };
  for (const i of [at, kv]) i.addEventListener("change", () => ask(0));
  const draw = (s: State) => {
    if (s.activeDoc !== "harmonics" || s.case === seen) return;
    const first = seen === null;
    seen = s.case;
    if (!s.case) {
      token += 1;
      body.replaceChildren();
      notice(body, "No case loaded.");
    } else ask(first ? 0 : 300);
  };
  subscribe(draw);
  draw(getState());
});

// -------------------------------------------------------------- fault levels
apiDoc("fault-levels", "Classical short circuit (3-phase)", "Three-phase fault current at every bus from the Zbus.",
  (row, refresh) => {
    const xd = numIn(0.2), zf = numIn(0), kv = numIn(33);
    row.append(field("Generator Xd'' (pu)", xd), field("Fault Zf (pu)", zf),
      field("Base kV (buses without one)", kv));
    for (const i of [xd, zf, kv]) i.addEventListener("change", refresh);
    return () => ({ xd: Number(xd.value), zf: Number(zf.value), kv: Number(kv.value) });
  },
  "/api/fault", (el, d, _c, req) => {
    const t = d.table as Rec[];
    const top = [...t].sort((a, b) => n(b["Fault I (pu)"]) - n(a["Fault I (pu)"]))[0];
    if (top) {
      el.append(headline(`Highest fault level: bus ${top.Bus}, ${fmt(top["Fault I (pu)"], 2)} pu = ` +
        `${fmt(top["Fault I (kA)"], 1)} kA (${fmt(top["Fault MVA"], 0)} MVA)`));
    }
    const [left, right] = cols2(el);
    left.append(table(t));
    const hi = Math.max(...t.map((x) => n(x["Fault MVA"])));
    right.append(barChart(t.map((x) => String(x.Bus)), t.map((x) => n(x["Fault MVA"])), {
      title: "Fault level per bus", yLabel: "Fault MVA", digits: 0, from: 0,
      tone: (v) => (v === hi ? "warn" : "") }),
    barChart(t.map((x) => String(x.Bus)), t.map((x) => n(x["Fault I (kA)"])), {
      title: `Fault current per bus (kA; base kV from each bus, else ${req.kv} kV)`, yLabel: "kA", digits: 2, from: 0 }));
  });

// ----------------------------------------------------- unsymmetrical faults
let seqOverride: { gens?: Rec[]; branches?: Rec[] } = {};
let seqRefresh: () => void = () => {};

apiDoc("faults", "Detailed short circuit (SLG, LL, DLG)", "SLG, LL, DLG and three-phase faults from sequence networks.",
  (row, refresh, c) => {
    const kind = selectIn(["3-phase", "SLG", "LL", "DLG"], "SLG");
    const bus = selectIn(c.bus.map((_, i) => String(i + 1)), "1");
    const zr = numIn(0), zx = numIn(0);
    const pre = selectIn(["flat", "loadflow"], "flat");
    row.append(field("Fault type", kind), field("Fault bus", bus), field("Zf R (pu)", zr),
      field("Zf X (pu)", zx), field("Prefault", pre));
    for (const i of [kind, bus, zr, zx, pre]) i.addEventListener("change", refresh);
    seqRefresh = refresh;
    seqOverride = {};
    return () => ({ kind: kind.value, bus: Number(bus.value), zf: { re: Number(zr.value), im: Number(zx.value) },
      prefault: pre.value, ...seqOverride });
  },
  "/api/seqfault", (el, d, _c, req) => {
    const kA = d.kA as number[], I = d.Iabc as Rec[], kv = d.kv as number[];
    const imax = Math.max(...I.map((z) => Math.hypot(n(z.re), n(z.im))));
    el.append(headline(`${req.kind} fault at bus ${req.bus}: ${imax.toFixed(2)} pu = ` +
      `${Math.max(...kA).toFixed(1)} kA at ${kv[n(req.bus) - 1]} kV`));
    const [p1, p2, p3, p4] = subtabs(el, ["Fault currents", "Bus voltages", "Branch currents", "Sequence data"], "sf");
    const I012 = d.I012 as Rec[];
    p1!.append(table([
      { "": "Sequence 0 / 1 / 2 (pu)", "0 / a": I012[0], "1 / b": I012[1], "2 / c": I012[2] },
      { "": "Phase a / b / c (pu)", "0 / a": I[0], "1 / b": I[1], "2 / c": I[2] },
      { "": "Phase a / b / c (kA)", "0 / a": kA[0], "1 / b": kA[1], "2 / c": kA[2] },
    ]), section(`${req.kind} fault level at every bus`), table(d.table as Rec[]));
    const V = d.V012 as Rec[][], Vp = d.Vabc as Rec[][];
    const mag = (z?: Rec) => Math.hypot(n(z?.re), n(z?.im));
    p2!.append(stackedPlot(V.map((_, i) => i + 1), [{ yLabel: "Phase |V| (pu)", digits: 3, series: [
      { name: "Va", y: Vp.map((v) => mag(v[0])) }, { name: "Vb", y: Vp.map((v) => mag(v[1])) },
      { name: "Vc", y: Vp.map((v) => mag(v[2])) }] }], { xLabel: "Bus number", panelHeight: 220 }));
    p2!.append(table(V.map((v, i) => ({ Bus: i + 1, V0: v[0], V1: v[1], V2: v[2],
      Va: Vp[i]?.[0], Vb: Vp[i]?.[1], Vc: Vp[i]?.[2] }))));
    p3!.append(table(d.lines as Rec[]));
    const Z = d.Zth as Rec[];
    const gens = d.gens as Rec[], brs = d.branches as Rec[];
    const apply = () => { seqOverride = { gens, branches: brs }; seqRefresh(); };
    p4!.append(table([{ "Z1 (pu)": Z[1], "Z2 (pu)": Z[2], "Z0 (pu)": Z[0] }]),
      h("p", "cap", "Edit the sequence reactances below; the fault is recalculated."),
      section("Generators"), rowEditor(gens, Object.keys(gens[0] ?? {}), apply),
      section("Lines and transformers"), rowEditor(brs, Object.keys(brs[0] ?? {}), apply));
  });

// ---------------------------------------------------------------------- ybus
apiDoc("ybus", "Admittance matrix (Ybus)", "The bus admittance matrix and the terms that form each element.",
  () => () => ({}), "/api/ybus", (el, d, c) => {
    const labels = c.bus.map((_, i) => String(i + 1));
    const [p1, p2] = subtabs(el, ["Matrix (polar, pu)", "How each element is formed"], "yb");
    p1!.append(matrix(d.Y as unknown[][], labels));
    p2!.append(table(d.parts as Rec[], { cols: ["Element", "Source", "Value"] }));
  }, false);

// ---------------------------------------------------------------- iterations
apiDoc("iterations", "Iterations", "Step-by-step Newton-Raphson, Gauss-Seidel or Fast Decoupled working.",
  (row, refresh, c) => {
    const m = selectIn(["Newton-Raphson", "Gauss-Seidel", "Fast Decoupled"], c.settings.method);
    const alpha = numIn(1, "0.1");
    row.append(field("Method", m), field("Acceleration α (GS)", alpha));
    for (const i of [m, alpha]) i.addEventListener("change", refresh);
    return () => ({ method: m.value, alpha: Number(alpha.value) });
  },
  "/api/iterations", (el, d, c) => {
    const tr = d.trace as Rec;
    const lab = c.bus.map((_, i) => String(i + 1));
    el.append(headline(`${d.method}: ${tr.ok ? "converged" : "did not converge"} (tolerance ${d.tol}).`,
      tr.ok ? "ok" : "bad"));
    if (d.method === "Gauss-Seidel") {
      const Vh = tr.V as Rec[][], dmax = tr.dmax as number[];
      el.append(table(Vh.map((v, k) => {
        const r: Rec = { Iter: k };
        v.forEach((z, i) => (r[`V${lab[i]}`] = z));
        r["max |ΔV|"] = k ? (dmax[k - 1] ?? NaN).toExponential(2) : "-";
        return r;
      }), { maxHeight: 520 }));
      return;
    }
    const its = tr.its as Rec[];
    el.append(table(its.map((it) => ({ Iter: it.done ? "check" : it.k, "max mismatch": n(it.err).toExponential(3) }))));
    if (d.method === "Newton-Raphson") {
      for (const it of its.filter((x) => !x.done)) {
        el.append(section(`Iteration ${it.k}: mismatch and corrections`));
        const dP = it.dP as number[], dQ = it.dQ as number[];
        const dth = it.dth as number[], dV = it.dV as number[];
        el.append(table([{ "": "ΔP / ΔQ", ...Object.fromEntries([...dP, ...dQ].map((v, i) => [`m${i + 1}`, v])) },
          { "": "Δδ (rad) / Δ|V|", ...Object.fromEntries([...dth, ...dV].map((v, i) => [`m${i + 1}`, v])) }],
        { digits: {} }));
      }
    }
  });

// -------------------------------------------------------------- worked answer
apiDoc("answer", "Worked answer", "The solution written out as text, ready to copy.",
  (row, refresh) => {
    const show = numIn(2, "1", 60);
    row.append(field("Iterations written out", show));
    show.addEventListener("change", refresh);
    return () => ({ show: Math.max(1, Math.min(10, Number(show.value) || 2)),
      conversion: getState().conversion ?? undefined });
  },
  "/api/answer", (el, d) => {
    const text = String(d.text);
    const bar = h("div", "inputs");
    const copy = h("button", "btn primary", "Copy");
    const dl = h("button", "btn", "Download .txt");
    copy.addEventListener("click", () => void navigator.clipboard.writeText(text)
      .then(() => (copy.textContent = "Copied")).catch(() => (copy.textContent = "Copy failed")));
    dl.addEventListener("click", () => {
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
      a.download = "gridlens_answer.txt";
      a.click();
      URL.revokeObjectURL(a.href);
    });
    bar.append(copy, dl);
    el.append(bar, h("pre", "answer", text));
  });

// ---------------------------------------------------------------------- report
resultsDoc("report", "Report and download", "The solver's summary, an optional plain-English write-up, and the results as files.",
  (el, r) => {
    const pre = h("pre", "answer", r.summary);
    const exp = h("div", "inputs");
    const zipB = h("button", "btn primary", "Download results (.zip)");
    zipB.title = "Bus report, branch report, solver check, N-1 and the summary as CSV / text";
    zipB.addEventListener("click", () => {
      const c = getState().case;
      const k = r.base;
      const busRows = r.res.map((x, i) => ({ Bus: x.Bus, Type: c?.bus[i]?.Type, "V (pu)": x["V (pu)"],
        "Angle (deg)": x["Angle (deg)"], "P inj (MW)": n(x.P_inj) * k, "Q inj (MVAr)": n(x.Q_inj) * k }));
      const brRows = r.flows.map((f) => ({ From: f.From, To: f.To, "P from (MW)": n(f.P_ij) * k,
        "Q from (MVAr)": n(f.Q_ij) * k, "P to (MW)": n(f.P_ji) * k, "Q to (MVAr)": n(f.Q_ji) * k,
        "Loss (MW)": n(f.Loss_P) * k, "Loss (MVAr)": n(f.Loss_Q) * k }));
      const name = (c?.name ?? "case").replace(/[^\w-]+/g, "_");
      download(zip([
        { name: "bus_report.csv", text: csv(busRows) }, { name: "branch_report.csv", text: csv(brRows) },
        { name: "solver_check.csv", text: csv(r.cmp) }, { name: "n1_contingency.csv", text: csv(r.n1) },
        { name: "summary.txt", text: r.summary }]), `${name}_results.zip`);
    });
    exp.append(zipB);

    const sec = section("Plain-English write-up (local model, LM Studio)");
    const note = h("div", "cap", "The model only rephrases the numbers above; it does no calculation. " +
      "Start LM Studio, load a model and start its server first.");
    const row = h("div", "inputs");
    const model = h("select");
    const typed = h("input");
    typed.placeholder = "model id";
    typed.hidden = true;
    const gen = h("button", "btn", "Generate write-up");
    const out = h("div");
    row.append(field("Model", model), typed, gen);
    const loadModels = async () => {
      try {
        const m = (await get<{ models: string[] }>("/api/lm/models")).models;
        model.replaceChildren(...m.map((x) => new Option(x, x)));
        const g = m.findIndex((x) => x.toLowerCase().includes("gemma"));
        if (g >= 0) model.selectedIndex = g;
        const none = m.length === 0;
        model.hidden = none;
        typed.hidden = !none;
        if (none) note.textContent = "LM Studio was not detected at 127.0.0.1:1234. Start its server, or type a model id.";
      } catch (e) {
        report(e, "Listing LM Studio models");
      }
    };
    gen.addEventListener("click", async () => {
      const id = model.hidden ? typed.value.trim() : model.value;
      if (!id) { out.replaceChildren(h("div", "gl-bad", "Pick or type a model id first.")); return; }
      gen.disabled = true;
      out.replaceChildren(h("div", "cap", "Writing..."));
      try {
        const t = (await post<{ text: string }>("/api/report", { summary: r.summary, model: id })).text;
        const dl = h("button", "btn", "Download .md");
        dl.addEventListener("click", () => download(new Blob([t], { type: "text/markdown" }), "gridlens_report.md"));
        out.replaceChildren(h("pre", "answer wrap", t), dl);
      } catch (e) {
        out.replaceChildren(h("div", "gl-bad", e instanceof Error ? e.message : String(e)));
      } finally {
        gen.disabled = false;
      }
    });
    el.append(exp, section("Study summary"), pre, sec, note, row, out);
    void loadModels();
  });

// -------------------------------------------------- calculators (no case needed)
function calcDoc(id: string, heading: string, cap: string,
  inputs: (row: HTMLElement, refresh: () => void) => () => Rec, path: string,
  paint: (el: HTMLElement, d: Rec, req: Rec) => void): void {
  registerDoc(id, (el) => {
    title(el, heading, cap);
    const row = h("div", "inputs");
    const body = h("div");
    el.append(row, body);
    let token = 0;
    const refresh = async () => {
      const my = ++token;
      const req = get();
      try {
        const d = await post<Rec>(path, req);
        if (my !== token) return;
        body.replaceChildren();
        paint(body, d, req);
      } catch (e) {
        report(e, heading);
      }
    };
    const get = inputs(row, () => void refresh());
    void refresh();
  });
}

calcDoc("symmetrical", "Symmetrical components", "Phase quantities to sequence components and back.",
  (row, refresh) => {
    const ins = [["|Va|", 1], ["∠Va (°)", 0], ["|Vb|", 0.8], ["∠Vb (°)", -110], ["|Vc|", 1.1], ["∠Vc (°)", 125]]
      .map(([l, v]) => [l as string, numIn(v as number)] as const);
    for (const [l, i] of ins) {
      row.append(field(l, i));
      i.addEventListener("change", refresh);
    }
    return () => ({ abc: [0, 2, 4].map((k) => ({ mag: Number(ins[k]![1].value), deg: Number(ins[k + 1]![1].value) })) });
  },
  "/api/symcomp", (el, d, req) => {
    const s = d.s012 as Rec[];
    const m = (z: Rec | undefined) => Math.hypot(n(z?.re), n(z?.im));
    el.append(headline(`Unbalance V2/V1 = ${(m(s[2]) / Math.max(m(s[1]), 1e-12) * 100).toFixed(2)} %`));
    const abc = (req.abc as { mag: number; deg: number }[]).map((z, i) => ({
      name: ["Va", "Vb", "Vc"][i]!, re: z.mag * Math.cos(z.deg * Math.PI / 180),
      im: z.mag * Math.sin(z.deg * Math.PI / 180) }));
    const seq = s.map((z, i) => ({ name: ["V0", "V1", "V2"][i]!, re: n(z?.re), im: n(z?.im) }));
    const row = h("div", "phasor-row");
    row.append(phasorDiagram("Phase voltages", abc), phasorDiagram("Sequence components", seq),
      table([{ Component: "V0 (zero)", Value: s[0] }, { Component: "V1 (positive)", Value: s[1] },
        { Component: "V2 (negative)", Value: s[2] }]));
    el.append(row);
  });

calcDoc("line", "Line parameters", "ABCD constants, regulation and efficiency of a transmission line.",
  (row, refresh) => {
    const model = selectIn(["short", "medium (π)", "long"], "medium (π)");
    const vals: [string, string, number][] = [["R", "R (Ω/km)", 0.1], ["X", "X (Ω/km)", 0.5],
      ["B_uS", "B (µS/km)", 3.2], ["length", "Length (km)", 150], ["VR_kV", "V_R (kV, line)", 220],
      ["PR_MW", "P_R (MW)", 150], ["pf", "pf", 0.85]];
    const ins = vals.map(([k, , v]) => [k, numIn(v)] as const);
    const lag = selectIn(["lagging", "leading"], "lagging");
    row.append(field("Model", model));
    ins.forEach(([, i], k) => row.append(field(vals[k]![1], i)));
    row.append(field("Power factor", lag));
    for (const i of [model, lag, ...ins.map(([, i]) => i)]) i.addEventListener("change", refresh);
    return () => ({ model: model.value, lagging: lag.value === "lagging",
      ...Object.fromEntries(ins.map(([k, i]) => [k, Number(i.value)])) });
  },
  "/api/tline", (el, d) => {
    const p = d.performance as Rec, a = d.abcd as Rec;
    el.append(headline(`Sending end ${fmt(p.VS_LL, 2)} kV · regulation ${fmt(p.reg, 2)} % · ` +
      `efficiency ${fmt(p.eff, 2)} % (loss ${fmt(p.loss, 2)} MW)`));
    el.append(table(["A", "B", "C", "D"].map((k) => ({ Constant: k, Value: a[k] }))),
      section("Both ends"), table([
        { Quantity: "S sending (MVA)", Value: p.SS }, { Quantity: "S receiving (MVA)", Value: p.SR },
        { Quantity: "I sending (kA)", Value: p.IS }, { Quantity: "AD − BC", Value: p.check }]));
  });

calcDoc("dispatch", "Economic dispatch", "Least-cost generation at equal incremental cost, with limits and B-coefficient losses.",
  (row, refresh) => {
    const pd = numIn(150);
    const loss = selectIn(["B-coefficients", "None"], "B-coefficients");
    const lim = selectIn(["On", "Off"], "On");
    row.append(field("Demand PD (MW)", pd), field("Losses", loss), field("Unit limits", lim));
    for (const i of [pd, loss, lim]) i.addEventListener("change", refresh);
    const units: Rec[] = [
      { a: 200, b: 7.0, c: 0.008, Pmin: 10, Pmax: 85 },
      { a: 180, b: 6.3, c: 0.009, Pmin: 10, Pmax: 80 },
      { a: 140, b: 6.8, c: 0.007, Pmin: 10, Pmax: 70 }];
    row.after(h("p", "cap", "Units: cost = a + b·P + c·P² ($/h, P in MW). Edit any value; the B-coefficient matrix assumes 3 units."),
      rowEditor(units, ["a", "b", "c", "Pmin", "Pmax"], () => void refresh()));
    return () => ({ units, PD: Number(pd.value), use_limits: lim.value === "On",
      ...(loss.value === "None" ? {} : {
        B: [[0.0218, 0.0093, 0.0028], [0.0093, 0.0228, 0.0017], [0.0028, 0.0017, 0.0179]],
        B0: [0.0003, 0.0031, 0.0015], B00: 0.00030523, pu_base: 100 }) });
  },
  "/api/dispatch", (el, d, req) => {
    el.append(headline(`λ = ${fmt(d.lam, 4)} $/MWh · cost ${fmt(d.cost, 2)} $/h · losses ${fmt(d.PL, 3)} MW` +
      ` · PD = ${req.PD} MW`, d.ok ? "ok" : "bad"));
    const [p1, p2] = subtabs(el, ["Optimal dispatch", "λ iterations"], "ed");
    p1!.append(table(d.table as Rec[]));
    p2!.append(table(d.its as Rec[], { maxHeight: 480 }));
  });

// ---- small editable table (case tables, dispatch units, sequence data) ---

export interface RowEditorOpts {
  addable?: boolean; // "+ Add row" and a delete button per row
  index?: boolean; // a leading read-only "#" column
  name?: string; // data-t on every cell, so callers can mark bad cells
  select?: Record<string, string[]>; // columns edited with a <select>
  numeric?: string[]; // number columns (default: guessed from the values)
  cell?: (row: number, col: string, value: unknown) => void; // instead of writing rows[row][col]
  onAdd?: () => void; // instead of copying the last row
  onDelete?: (row: number) => void; // instead of splicing the row out
  onPaste?: (row: number, col: number, block: string[][]) => void; // col -1 = the "#" cell
  readonly?: string[]; // columns shown but not editable
  labels?: Record<string, string>; // header text per column (default: the column name)
  addLabel?: string; // text of the add button
}

const show = (v: unknown) => v === null || v === undefined ? ""
  : typeof v === "number" ? String(+v.toPrecision(12)) : String(v);

/** A block copied from Excel (tabs) or a PDF / CSV (commas, or spaces) as rows of cells. */
export function parseBlock(text: string): string[][] {
  const lines = text.replace(/\r/g, "").split("\n").map((l) => l.trim()).filter((l) => l !== "");
  const sep = lines.some((l) => l.includes("\t")) ? /\t/ : lines.some((l) => l.includes(",")) ? /\s*,\s*/ : /\s+/;
  return lines.map((l) => l.split(sep).map((x) => x.trim()));
}

/** Without `cell`, edits `rows` in place: numbers stay numbers, text stays
 *  text. With `numeric`, an empty cell becomes null and a non-number is kept
 *  as typed so the server's validation can name it. */
function rowEditor(rows: Rec[], cols: string[], onChange: () => void, o: RowEditorOpts = {}): HTMLElement {
  const wrap = h("div", "wz-table");
  const isNum = (c: string, v: unknown) => !o.select?.[c] && (o.numeric ? o.numeric.includes(c) : typeof v !== "string");
  const write = (i: number, c: string, v: unknown) => {
    if (o.cell) o.cell(i, c, v);
    else {
      rows[i]![c] = v;
      onChange();
    }
  };
  const tag = (el: HTMLElement, i: number, c: string) => {
    el.dataset.r = String(i);
    el.dataset.c = c;
    if (o.name) el.dataset.t = o.name;
  };
  const paste = (e: ClipboardEvent, i: number, ci: number) => {
    const text = e.clipboardData?.getData("text/plain") ?? "";
    if (!o.onPaste || (!/[\t\n]/.test(text.trim()) && text.split(",").length < 3)) return; // one value: normal paste
    e.preventDefault();
    o.onPaste(i, ci, parseBlock(text));
  };
  const draw = () => {
    const tb = h("table", "grid");
    const head = h("tr");
    head.append(...(o.index ? [h("th", "", "#")] : []), ...cols.map((c) => h("th", "", o.labels?.[c] ?? c)),
      ...(o.addable ? [h("th", "", "")] : []));
    tb.replaceChildren(head);
    rows.forEach((r, i) => {
      const tr = h("tr");
      if (o.index) {
        const idx = h("input", "idx");
        idx.readOnly = true;
        idx.defaultValue = String(i + 1);
        idx.title = "Paste a block here to fill the rows from this one";
        tag(idx, i, "#");
        idx.addEventListener("paste", (e) => paste(e, i, -1));
        const td = h("td", "s");
        td.append(idx);
        tr.append(td);
      }
      cols.forEach((c, ci) => {
        const td = h("td", "s");
        const cur = r[c];
        const opts = o.select?.[c];
        let inp: HTMLInputElement | HTMLSelectElement;
        if (opts) {
          const s = h("select");
          const val = cur === undefined || cur === null || cur === "" ? opts[0]! : String(cur);
          for (const x of opts.includes(val) ? opts : [...opts, val]) s.append(new Option(x, x, false, x === val));
          s.addEventListener("change", () => write(i, c, s.value));
          inp = s;
        } else {
          const t = h("input");
          t.defaultValue = show(cur);
          t.style.width = isNum(c, cur) ? "64px" : "92px";
          if (o.readonly?.includes(c)) t.readOnly = true;
          t.addEventListener("change", () => {
            const raw = t.value.trim();
            t.defaultValue = t.value; // committed: Ctrl+Z now undoes the case
            if (!isNum(c, cur)) return write(i, c, t.value);
            if (raw === "" && o.numeric) return write(i, c, null);
            if (raw !== "" && Number.isFinite(Number(raw))) {
              t.classList.remove("bad");
              return write(i, c, Number(raw));
            }
            if (o.numeric) return write(i, c, raw);
            t.classList.add("bad");
          });
          inp = t;
        }
        tag(inp, i, c);
        inp.addEventListener("paste", (e) => paste(e as ClipboardEvent, i, ci));
        td.append(inp);
        tr.append(td);
      });
      if (o.addable) {
        const del = h("button", "btn rowdel", "×");
        del.type = "button";
        del.title = `Delete row ${i + 1}`;
        del.setAttribute("aria-label", `Delete row ${i + 1}`);
        del.addEventListener("click", () => {
          if (o.onDelete) return o.onDelete(i);
          rows.splice(i, 1);
          draw();
          onChange();
        });
        const td = h("td", "");
        td.append(del);
        tr.append(td);
      }
      tb.append(tr);
    });
    wrap.replaceChildren(tb);
    if (o.addable) {
      const add = h("button", "btn", o.addLabel ?? "+ Add row");
      add.type = "button";
      add.addEventListener("click", () => {
        if (o.onAdd) return o.onAdd();
        rows.push({ ...(rows[rows.length - 1] ?? {}) });
        draw();
        onChange();
      });
      wrap.append(add);
    }
  };
  draw();
  return wrap;
}

// ---- case tables ---------------------------------------------------------

// Network > Data tables: the bus and line tables of the case, like the
// Streamlit Problem input. Every edit goes through the shared case actions
// (one undo step each), so the diagram follows at once and the other way
// round. Bad cells are marked from the prep_case messages of /api/validate.

const BUS_TYPES = ["Slack", "PV", "PQ"];
const LINE_KINDS = ["line", "cable", "trafo", "dc"];
const IN_SERVICE = ["yes", "no"];
const LINE_COLS = ["From", "To", "R", "X", "B", "Tap", "Ctrl", "Vref", "Shift", "Rate", "InService", "Kind", "K0", "Vector",
  "Pdc", "Tech", "DcLoss", "Qf", "Qt",    // DC links (Kind dc, dclink.py)
  "Cable", "Km", "Fail", "Repair"];       // a cable's type and length (cables.py), reliability (reliability.py)
const busCols = (c: CaseData) => ["Num", "Name", "Type", "kV", "V", "Pd", "Qd", "Pg", "Qg",
  ...(c.settings.qlim ? ["Qmin", "Qmax"] : []), "Gs", "Bs", "Bank"];
const GEN_COLS = ["Bus", "Type", "V", "Pg", "Qg", "Qmin", "Qmax"];
const LOAD_COLS = ["Bus", "Pd", "Qd"];
const SHUNT_COLS = ["Bus", "Gs", "Bs"];
const SOLAR_COLS = ["Bus", "Solar"];
const SC_BUS_COLS = ["Bus", "Type", "Sk", "Sr", "Xd", "K0"];   // short-circuit data of the sources (iec60909.py)
const MOTOR_COLS = ["Bus", "Motor", "Starter"];                  // induction motors to start (motors.py)
const CONV_COLS = ["Bus", "Pd", "Conv", "Pulse"];                 // converter loads (harmonics.py)
const UPS_COLS = ["Bus", "Pd", "Ups"];                            // UPS / backup supply (reliability.py)
const DAY_COLS = ["Hour", "Load %", "Sun %"];

/** Column headers with the units of the case (per unit or actual). */
function unitLabels(c: CaseData): Record<string, string> {
  const act = c.settings.units === "actual";
  const p = act ? "MW" : "pu", q = act ? "MVAr" : "pu";
  return {
    Num: "No.", kV: "Base kV", V: "V set (pu)", Pd: `Pd (${p})`, Qd: `Qd (${q})`, Pg: `Pg (${p})`,
    Qg: `Qg (${q})`, Qmin: `Qmin (${q})`, Qmax: `Qmax (${q})`, Gs: `Gs (${act ? "MW" : "pu"})`,
    Bs: `Bs (${act ? "MVAr" : "pu"})`, R: `R (${act ? "Ω" : "pu"})`, X: `X (${act ? "Ω" : "pu"})`,
    B: `B (${act ? "µS" : "pu"})`, Tap: "Tap", Shift: "Shift (°)", Rate: "Rate (MVA)",
    InService: "In service", Kind: "Kind", Solar: `Solar peak (${p})`,
    Ctrl: "Tap holds bus", Vref: "Target V (pu)", Bank: `Switched bank (${act ? "MVAr" : "pu"})`,
    Motor: `Motor rated (${p})`, Starter: "Starter", Conv: `Converter load (${p})`, Pulse: "Pulses (6 or 12)",
    Pdc: `DC power (${p})`, Tech: "DC tech (LCC / VSC)", DcLoss: "DC loss (%)", Qf: `VSC Q into From (${q})`,
    Qt: `VSC Q into To (${q})`, Cable: "Cable type", Km: "Length (km)", Fail: "Failures (/yr)", Repair: "Repair (h)",
    Ups: "UPS / backup (h)",
    Sk: "Grid Sk'' (MVA)", Sr: "Rating Sr (MVA)", Xd: "x''d (pu on Sr)", K0: "Z0 / Z1", Vector: "Vector group",
  };
}

const normType = (s: string) => /^(sl|sw|ref|3$)/i.test(s) ? "Slack" : /^(pv|gen|2$)/i.test(s) ? "PV"
  : /^(pq|load|[01]$)/i.test(s) ? "PQ" : s;
const normKind = (s: string) => (/^(dc|hvdc)/i.test(s) ? "dc" : /^(t|x)/i.test(s) ? "trafo" : /^l/i.test(s) || s === "" ? "line" : s);

/** A pasted cell as stored: Type / Kind words normalised, numbers as numbers,
 *  anything else kept as typed (validation names it). */
function pasteValue(col: string, raw: string): unknown {
  if (col === "Type") return normType(raw);
  if (col === "Kind") return normKind(raw);
  if (col === "Name") return raw;
  const t = raw.replace(/[−–]/g, "-");
  if (t === "") return null;
  return Number.isFinite(Number(t)) ? Number(t) : raw;
}

const isNumText = (s: string) => s !== "" && Number.isFinite(Number(s.replace(/[−–]/g, "-")));

/** prep_case messages -> bad cells ("bus:<row>:<col>" -> message). */
function cellMarks(problems: string[], c: CaseData): Map<string, string> {
  const m = new Map<string, string>();
  const put = (t: string, r: number, col: string, msg: string) => m.set(`${t}:${r}:${col}`, msg);
  const rows = (s: string) => s.split(",").map((x) => Number(x.trim()) - 1).filter((x) => x >= 0);
  for (const p of problems) {
    let g: RegExpExecArray | null;
    if ((g = /^Bus row (\d+): column (\w+) is not a number/.exec(p))) put("bus", Number(g[1]) - 1, g[2]!, p);
    else if ((g = /^Line row (\d+): column (\w+) is not a number/.exec(p))) put("line", Number(g[1]) - 1, g[2]!, p);
    else if ((g = /^Bus Type must be .*\(row\(s\) ([\d, ]+)\)/.exec(p))) rows(g[1]!).forEach((r) => put("bus", r, "Type", p));
    else if ((g = /^Line (From|To) must be whole .*\(rows ([\d, ]+)\)/.exec(p))) rows(g[2]!).forEach((r) => put("line", r, g![1]!, p));
    else if ((g = /^More than one Slack bus \(buses ([\d, ]+)\)/.exec(p))) rows(g[1]!).forEach((r) => put("bus", r, "Type", p));
    else if ((g = /more than one Slack bus \(([\d, ]+)\)/.exec(p))) rows(g[1]!).forEach((r) => put("bus", r, "Type", p));
    else if ((g = /^Base kV must be greater than 0 \(bus rows ([\d, ]+)\)/.exec(p))) rows(g[1]!).forEach((r) => put("bus", r, "kV", p));
    else if ((g = /missing or not positive at bus rows ([\d, ]+)/.exec(p))) rows(g[1]!).forEach((r) => put("bus", r, "kV", p));
    else if ((g = /^Duplicate bus numbers: ([\d, ]+)/.exec(p))) {
      const dup = new Set(g[1]!.split(",").map((x) => Number(x)));
      c.bus.forEach((b, r) => { if (dup.has(Number(b.Num))) put("bus", r, "Num", p); });
    } else if (p.startsWith("Lines reference buses that do not exist")) {
      for (const x of p.matchAll(/row (\d+): (From|To) =/g)) put("line", Number(x[1]) - 1, x[2]!, p);
    } else if (p.startsWith("Series impedance must not be zero")) {
      c.lines.forEach((l, r) => {
        if (Number(l.R ?? 0) === 0 && Number(l.X ?? 0) === 0) { put("line", r, "R", p); put("line", r, "X", p); }
      });
    } else if ((g = /buses ([\d, ]+) have no path to a Slack/.exec(p))) rows(g[1]!).forEach((r) => put("bus", r, "#", p));
    else if (p.startsWith("Tap control:")) {   // name the branches by From-To
      const col = p.includes("Vref") ? "Vref" : "Ctrl";
      for (const x of p.matchAll(/(\d+)-(\d+)/g)) {
        c.lines.forEach((l, r) => { if (Number(l.From) === Number(x[1]) && Number(l.To) === Number(x[2])) put("line", r, col, p); });
      }
    }
  }
  return m;
}

registerDoc("case-tables", (el) => {
  const head = h("div");
  const probs = h("div", "tbl-probs");
  const [busBox, lineBox, genBox, loadBox, shuntBox, solarBox, motorBox, convBox, upsBox, scBox, dayBox] = subtabs(el, ["Buses",
    "Branches", "Generators", "Loads", "Shunts", "Solar", "Motors", "Converters", "Backup supply", "Short circuit", "Day profile"],
  "tables") as [HTMLElement, HTMLElement, HTMLElement, HTMLElement, HTMLElement, HTMLElement, HTMLElement, HTMLElement, HTMLElement,
    HTMLElement, HTMLElement];
  // the default day (GET /api/day): what a case without curves of its own follows
  let dayDefault: Required<Day> | null = null;
  get<Required<Day>>("/api/day").then((d) => {
    dayDefault = d;
    if (shown) buildDay(shown);
  }).catch((e) => report(e, "The default day"));
  el.prepend(head, probs);
  const foot = h("p", "cap");
  const wiz = h("button", "btn", "Enter textbook data...");
  wiz.type = "button";
  wiz.addEventListener("click", () => void openWizard());
  foot.append("A whole question in MVA, kV and ohms with transformers between voltage levels? ", wiz);
  el.append(foot);

  let shown: CaseData | null = null;
  let writing = false; // a cell edit from this table: keep the DOM (and the focus)
  let marks = new Map<string, string>();
  let checked: CaseData | null = null;
  let timer = 0, token = 0;
  const cur = () => getState().case!;
  const act = (fn: () => void, keep = false) => {
    writing = keep;
    try { fn(); } finally { writing = false; }
  };

  const applyMarks = () => {
    for (const inp of el.querySelectorAll<HTMLElement>("[data-t]")) {
      const why = marks.get(`${inp.dataset.t}:${inp.dataset.r}:${inp.dataset.c}`);
      inp.classList.toggle("bad", !!why);
      if (why) inp.title = why;
      else if (inp.dataset.c !== "#") inp.removeAttribute("title");
    }
  };

  const pasteRows = (t: "bus" | "line", i: number, ci: number, block: string[][]) => {
    const c = cur();
    const cols = t === "bus" ? busCols(c) : LINE_COLS;
    let grid = block;
    if (grid.length && !grid[0]!.some(isNumText)) grid = grid.slice(1); // a header row
    let start = Math.max(ci, 0);
    if (ci < 0 && grid.length) {
      // pasted on "#": drop a leading row-number column (1, 2, 3, ...)
      const first = grid.map((r) => Number(r[0]));
      if (first.every((v, k) => Number.isInteger(v) && v === first[0]! + k) && grid.every((r) => r.length > 1)) {
        grid = grid.map((r) => r.slice(1));
      }
      start = 0;
    }
    const rows = (t === "bus" ? c.bus : c.lines).map((r) => ({ ...r }));
    grid.forEach((cells, j) => {
      const k = i + j;
      if (k >= rows.length) {
        rows.push(t === "bus" ? { ...NEW_BUS, ...spareXY(rows) }
          : { From: 1, To: Math.min(2, Math.max(c.bus.length, 1)), ...NEW_LINE });
      }
      cells.forEach((raw, m) => {
        const col = cols[start + m];
        if (col) rows[k]![col] = pasteValue(col, raw);
      });
    });
    setState({ case: t === "bus" ? { ...c, bus: rows } : { ...c, lines: rows }, outage: null });
    log("info", `Pasted ${grid.length} row(s) into the ${t === "bus" ? "bus" : "branch"} table from row ${i + 1}.`);
  };

  /** A view over some bus rows (generators, loads, shunts): one table row per
   *  bus that has one; edits go to that bus; "add" puts one on a chosen bus. */
  const busView = (box: HTMLElement, c: CaseData, kind: string, cols: string[], has: (b: Rec) => boolean,
    blank: Rec, clear: (b: Rec) => Rec, labels: Record<string, string>) => {
    const at = c.bus.map((b, i) => [b, i] as const).filter(([b]) => has(b)).map(([, i]) => i);
    const rows = at.map((i) => ({ ...c.bus[i]!, Bus: i + 1 }));
    const ed = rowEditor(rows, cols, () => {}, {
      addable: true, name: kind, readonly: kind === "grid" ? ["Bus", "Type"] : kind === "conv" || kind === "ups" ? ["Bus", "Pd"] : ["Bus"], labels,
      select: kind === "gen" ? { Type: ["Slack", "PV", "PQ"] } : kind === "motor" ? { Starter: STARTERS.map(([id]) => id) } : {},
      numeric: cols.filter((x) => x !== "Type" && x !== "Starter"),
      cell: (r, col, v) => act(() => editBus(cur(), at[r]!, { [col]: v }), true),
      onDelete: (r) => act(() => editBus(cur(), at[r]!, clear(cur().bus[at[r]!]!))),
      onAdd: () => pick.focus(),
    });
    for (const inp of ed.querySelectorAll<HTMLElement>("[data-r]")) inp.dataset.r = String(at[Number(inp.dataset.r)]);
    const pick = h("select", "tb-select");
    const free = c.bus.map((b, i) => [b, i] as const).filter(([b]) => !has(b));
    pick.append(new Option(`Add ${kind === "gen" ? "a generator" : kind === "solar" ? "solar"
      : kind === "grid" ? "a grid connection" : `a ${kind}`} at bus...`, ""),
      ...free.map(([b, i]) => new Option(`Bus ${i + 1}${b.Name ? ` (${String(b.Name)})` : ""}`, String(i))));
    pick.addEventListener("change", () => {
      const i = Number(pick.value);
      if (pick.value !== "") act(() => editBus(cur(), i, { ...blank, ...(kind === "gen" && !cur().bus.some((b) => b.Type === "Slack") ? { Type: "Slack" } : {}) }));
    });
    ed.querySelector(":scope > .btn")?.remove();   // "+ Add row": the bus picker below adds one
    const row = h("div", "tbl-add");
    row.append(pick);
    box.replaceChildren(rows.length ? ed : h("p", "cap", `No ${kind === "gen" ? "generators" : kind === "solar" ? "solar"
      : kind === "grid" ? "generators or grid connections" : kind + "s"} yet.`), row);
  };

  /** Day profile: 24 rows, the share of the entered load and of the solar
   *  peak at each hour, in %. An edit gives the case curves of its own. */
  const buildDay = (c: CaseData) => {
    if (!dayDefault) return;
    const load = c.day?.load ?? dayDefault.load, sun = c.day?.sun ?? dayDefault.sun;
    const pct = (v: number) => +(v * 100).toFixed(2);
    const rows = load.map((v, k) => ({ Hour: clock(k), "Load %": pct(v), "Sun %": pct(sun[k] ?? 0) }));
    const ed = rowEditor(rows, DAY_COLS, () => {}, {
      name: "day", readonly: ["Hour"], numeric: ["Load %", "Sun %"],
      cell: (k, col, v) => {
        if (typeof v !== "number" || v < 0) return buildDay(cur());   // not a share: the old value comes back
        const now = cur(), key = col === "Load %" ? "load" : "sun";
        const next = { load: [...(now.day?.load ?? dayDefault!.load)], sun: [...(now.day?.sun ?? dayDefault!.sun)] };
        next[key][k] = v / 100;
        act(() => editDay(now, next), true);
      },
    });
    const reset = h("button", "btn", "Reset to the default day");
    reset.type = "button";
    reset.disabled = !c.day;
    reset.dataset.testid = "day-reset";
    reset.addEventListener("click", () => act(() => editDay(cur(), undefined)));
    const row = h("div", "tbl-add");
    row.append(reset);
    dayBox.replaceChildren(h("p", "cap", "The 24 h day (Day in the toolbar). Load %: the share of every load as "
      + "entered, so 100 % is the case itself. Sun %: the share of each bus's solar peak that is produced. Between "
      + "the hours the values follow a straight line. Run and the studies always use the case as entered."), ed, row);
  };

  const build = (c: CaseData) => {
    const f = document.activeElement as HTMLElement | null;
    const at = f && el.contains(f) ? [f.dataset.t, f.dataset.r, f.dataset.c] : null;
    const L = unitLabels(c);
    const act_ = c.settings.units === "actual";
    head.replaceChildren(h("h2", "", "Data tables"), h("p", "cap", act_
      ? `Actual units: MW, MVAr, kV, Ω and µS on a ${c.settings.base} MVA system; every bus needs its base kV `
        + "(branch ohms are taken on the From bus base). Change in Properties > Study settings > Data units."
      : `Per unit on ${c.settings.base} MVA. Edit any cell, add or delete rows, or paste a block copied from `
        + "Excel or a textbook PDF into a cell to fill the rows from there. The diagram follows at once."));
    const bcols = busCols(c);
    busBox.replaceChildren(rowEditor(c.bus, bcols, () => {}, {
      index: true, addable: true, name: "bus", select: { Type: BUS_TYPES }, labels: L,
      numeric: bcols.filter((x) => x !== "Type" && x !== "Name"),
      cell: (i, col, v) => act(() => editBus(cur(), i, { [col]: v }), true),
      onAdd: () => act(() => addBus(cur())),
      onDelete: (i) => act(() => delBus(cur(), i)),
      onPaste: (i, ci, b) => act(() => pasteRows("bus", i, ci, b)),
    }));
    const lines = c.lines.map((l) => ({ ...l, InService: l.InService === undefined || l.InService === null
      || Number(l.InService) !== 0 ? "yes" : "no" }));
    lineBox.replaceChildren(rowEditor(lines, LINE_COLS, () => {}, {
      index: true, addable: true, name: "line", labels: L, select: { Kind: LINE_KINDS, InService: IN_SERVICE },
      numeric: LINE_COLS.filter((x) => !["InService", "Kind", "Vector", "Tech", "Cable"].includes(x)),
      cell: (i, col, v) => act(() => editLine(cur(), i, { [col]: col === "InService" ? (v === "no" ? 0 : 1) : v }), true),
      onAdd: () => act(() => addLine(cur())),
      onDelete: (i) => act(() => delLine(cur(), i)),
      onPaste: (i, ci, b) => act(() => pasteRows("line", i, ci, b)),
    }));
    const n = (v: unknown) => Number(v) || 0;
    busView(genBox, c, "gen", GEN_COLS, (b) => b.Type !== "PQ" || n(b.Pg) !== 0 || n(b.Qg) !== 0,
      { Type: "PV", Pg: 0, V: 1 }, (b) => ({ Type: b.Type === "Slack" ? "Slack" : "PQ", Pg: 0, Qg: 0 }), L);
    busView(loadBox, c, "load", LOAD_COLS, (b) => n(b.Pd) !== 0 || n(b.Qd) !== 0,
      { Pd: 0, Qd: 0 }, () => ({ Pd: 0, Qd: 0 }), L);
    busView(shuntBox, c, "shunt", SHUNT_COLS, (b) => n(b.Gs) !== 0 || n(b.Bs) !== 0,
      { Bs: 0, Gs: 0 }, () => ({ Gs: 0, Bs: 0 }), L);
    busView(solarBox, c, "solar", SOLAR_COLS, (b) => n(b.Solar) > 0,
      { Solar: act_ ? 0.2 * c.settings.base : 0.2 }, () => ({ Solar: 0 }), L);
    busView(motorBox, c, "motor", MOTOR_COLS, (b) => n(b.Motor) > 0,
      { Motor: act_ ? MOTOR_SIZE * c.settings.base : MOTOR_SIZE, Starter: "DOL" }, () => ({ Motor: 0, Starter: null }), L);
    motorBox.prepend(h("p", "cap", "Induction motors to start: rated output and starter (DOL = direct on line, about "
      + "6 x rated current; Star-delta a third of it; Autotransformer at 65 %, 0.42 of it). The load flow and Run leave "
      + "them out: a motor already running belongs in Pd. Start one with the Motor tool (M) on the diagram or its bus's "
      + "Properties."));
    busView(convBox, c, "conv", CONV_COLS, (b) => n(b.Conv) > 0,
      { Conv: act_ ? CONV_SIZE * c.settings.base : CONV_SIZE, Pulse: 6 }, () => ({ Conv: 0, Pulse: null }), L);
    convBox.prepend(h("p", "cap", "Converter loads: how much of each bus's load (Pd) is drawn through a converter, and its "
      + "pulse number. It is part of Pd, so it cannot be more than Pd and the load flow does not change. See what the "
      + "harmonics do under Power quality > Harmonics, or with the Converter tool (H) on the diagram."));
    busView(upsBox, c, "ups", UPS_COLS, (b) => n(b.Ups) > 0, { Ups: 4 }, () => ({ Ups: null }), L);
    upsBox.prepend(h("p", "cap", "A UPS (battery) or standby generator at a bus: how many hours it carries the bus's "
      + "whole load when the supply is lost. Only the reliability study uses it (Power quality > Reliability of supply); "
      + "a standby generator with fuel for a day is 24 h."));
    // short circuit: what feeds a fault. A generator row is every Slack / PV bus; a grid
    // connection (Sk) can sit on any bus and replaces the machine there
    busView(scBox, c, "grid", SC_BUS_COLS, (b) => b.Type !== "PQ" || n(b.Sk) > 0,
      { Sk: 1000 }, () => ({ Sk: null, Sr: null, Xd: null, K0: null }), L);
    scBox.prepend(h("p", "cap", "What feeds a short circuit (IEC 60909). A generator: its rating Sr (empty = the base "
      + "MVA) and x''d on that rating (empty = 0.2). A grid connection: its fault power Sk'' in MVA, on any bus; it "
      + "replaces the generator there. Z0 / Z1: the source's zero-sequence impedance over its positive one (empty = 1, "
      + "0 = neutral not earthed). Branches have Z0 / Z1 (empty = 3 for a line, 1 for a transformer) and a "
      + "transformer's vector group (YNyn, YNd, Dyn, Yy; empty = YNyn). None of this changes the load flow."));
    buildDay(c);
    applyMarks();
    if (at) el.querySelector<HTMLElement>(`[data-t="${at[0]}"][data-r="${at[1]}"][data-c="${at[2]}"]`)?.focus();
  };

  const validate = (c: CaseData) => {
    clearTimeout(timer);
    timer = window.setTimeout(async () => {
      const my = ++token;
      try {
        const r = await post<{ problems: string[]; notes: string[] }>("/api/validate", c);
        if (my !== token) return;
        checked = c;
        marks = cellMarks(r.problems, c);
        applyMarks();
        probs.replaceChildren(...(r.problems.length || r.notes.length
          ? [...r.problems.map((p) => h("div", "msg error", p)), ...r.notes.map((n) => h("div", "msg warn", n))]
          : [h("div", "msg ok", "No problems found. Press Run (F5) to solve.")]));
      } catch (e) {
        report(e, "Checking the tables");
      }
    }, 250);
  };

  const paint = (s: State) => {
    if (s.case !== shown) {
      const prev = shown;
      shown = s.case;
      if (!s.case) {
        for (const b of [busBox, lineBox, genBox, loadBox, shuntBox, solarBox, motorBox, convBox, scBox, dayBox]) b.replaceChildren();
        notice(probs, "No case loaded.");
        return;
      }
      const sameShape = !!prev && prev.bus.length === s.case.bus.length && prev.lines.length === s.case.lines.length
        && prev.settings.qlim === s.case.settings.qlim && prev.settings.units === s.case.settings.units
        && prev.bus.every((b, i) => ["Type", "Pd", "Qd", "Pg", "Qg", "Gs", "Bs", "Solar", "Bank", "Motor", "Conv"].every((k) =>
          (Number(b[k]) === 0) === (Number(s.case!.bus[i]?.[k]) === 0) && (k !== "Type" || b[k] === s.case!.bus[i]?.[k])));
      if (!(writing && sameShape)) build(s.case);
    }
    if (s.case && s.activeDoc === "case-tables" && checked !== s.case) validate(s.case);
  };
  subscribe(paint);
  paint(getState());
});

// ---- wizard ------------------------------------------------------------

// "New from textbook data": enter a question's data in real units (MVA, kV,
// ohm, ohm/km, uS, MW, MVAr), check the per-unit conversion, load it as the
// project case. The conversion itself is units.to_pu on the server.

interface Example {
  sbase: number; ref_bus: number; ref_kv: number;
  buses: Rec[]; lines: Rec[]; trafos: Rec[]; z_units: string[]; b_units: string[];
}
interface ToPu { bus: Rec[]; lines: Rec[]; zones: Rec[]; table: Rec[] }

const STEPS = ["System", "Buses", "Lines", "Transformers", "Review"] as const;
const COLS: Record<"buses" | "lines" | "trafos", { key: string; label: string; sel?: "z" | "b" | "type" }[]> = {
  buses: [{ key: "Type", label: "Type", sel: "type" }, { key: "V", label: "V (pu)" }, { key: "Pg", label: "Pg (MW)" },
    { key: "Qg", label: "Qg (MVAr)" }, { key: "Pd", label: "Pd (MW)" }, { key: "Qd", label: "Qd (MVAr)" },
    { key: "Qmin", label: "Qmin (MVAr)" }, { key: "Qmax", label: "Qmax (MVAr)" }, { key: "Shunt", label: "Shunt (MVAr)" }],
  lines: [{ key: "From", label: "From" }, { key: "To", label: "To" }, { key: "R", label: "R" }, { key: "X", label: "X" },
    { key: "Z unit", label: "Z unit", sel: "z" }, { key: "Length", label: "Length (km)" }, { key: "B", label: "B" },
    { key: "B unit", label: "B unit", sel: "b" }],
  trafos: [{ key: "From", label: "From" }, { key: "To", label: "To" }, { key: "kV From", label: "kV From" },
    { key: "kV To", label: "kV To" }, { key: "MVA", label: "MVA" }, { key: "R", label: "R (pu own)" },
    { key: "X", label: "X (pu own)" }, { key: "Tap", label: "Tap" }],
};

function editTable(kind: keyof typeof COLS, rows: Rec[], ex: Example, onChange: () => void): HTMLElement {
  const wrap = h("div", "wz-table");
  const draw = () => {
    const t = h("table", "grid");
    const head = h("tr");
    head.append(h("th", "", "#"), ...COLS[kind].map((c) => h("th", "", c.label)), h("th", "", ""));
    t.append(head);
    rows.forEach((r, i) => {
      const tr = h("tr");
      tr.append(h("td", "s", String(i + 1)));
      for (const c of COLS[kind]) {
        const td = h("td", "s");
        const cur = r[c.key];
        if (c.sel) {
          const opts = c.sel === "z" ? ex.z_units : c.sel === "b" ? ex.b_units : ["Slack", "PV", "PQ"];
          const s = selectIn(opts, String(cur ?? opts[0]));
          s.addEventListener("change", () => { r[c.key] = s.value; onChange(); });
          td.append(s);
        } else {
          const inp = numIn(typeof cur === "number" ? cur : 0, "any", 78);
          inp.addEventListener("change", () => {
            const v = Number(inp.value);
            if (Number.isFinite(v)) { r[c.key] = v; onChange(); } else inp.classList.add("bad");
          });
          td.append(inp);
        }
        tr.append(td);
      }
      const del = h("button", "btn", "×");
      del.title = "Delete this row";
      del.addEventListener("click", () => { rows.splice(i, 1); draw(); onChange(); });
      tr.append(h("td", "").appendChild(del).parentElement!);
      t.append(tr);
    });
    const add = h("button", "btn", "+ Add row");
    add.addEventListener("click", () => {
      const base = rows[rows.length - 1] ?? Object.fromEntries(COLS[kind].map((c) => [c.key, 0]));
      rows.push({ ...base });
      draw();
      onChange();
    });
    wrap.replaceChildren(t, add);
  };
  draw();
  return wrap;
}

export async function openWizard(): Promise<void> {
  let ex: Example;
  try {
    ex = await get<Example>("/api/units/example");
  } catch (e) {
    report(e, "Opening the textbook input");
    return;
  }
  const d = h("dialog", "wizard");
  const sys = { sbase: ex.sbase, ref_bus: ex.ref_bus, ref_kv: ex.ref_kv };
  let step = 0;
  let result: ToPu | null = null;
  let problem = "";

  const head = h("div", "wz-head");
  const body = h("div", "wz-body");
  const foot = h("div", "wz-foot");
  d.append(head, body, foot);
  document.body.append(d);

  const convert = async () => {
    problem = "";
    try {
      result = await post<ToPu>("/api/topu", { ...sys, buses: ex.buses, lines: ex.lines, trafos: ex.trafos });
    } catch (e) {
      result = null;
      problem = e instanceof Error ? e.message : String(e);
    }
  };

  const draw = async () => {
    head.replaceChildren(h("div", "wz-title", "New from textbook data"),
      h("div", "wz-steps", ""));
    const steps = head.querySelector(".wz-steps")!;
    STEPS.forEach((s, i) => steps.append(h("span", i === step ? "on" : i < step ? "done" : "", `${i + 1}  ${s}`)));
    body.replaceChildren();
    if (step === 0) {
      body.append(h("p", "cap", "Enter the data the way the question gives it. Buses are numbered by row; " +
        "transformers start a new voltage zone."));
      const sb = numIn(sys.sbase), rb = numIn(sys.ref_bus, "1", 70), rk = numIn(sys.ref_kv);
      sb.addEventListener("change", () => (sys.sbase = Number(sb.value)));
      rb.addEventListener("change", () => (sys.ref_bus = Number(rb.value)));
      rk.addEventListener("change", () => (sys.ref_kv = Number(rk.value)));
      const row = h("div", "inputs");
      row.append(label("System base (MVA)", sb), label("Reference bus", rb), label("Its base kV", rk));
      body.append(row);
    } else if (step <= 3) {
      const kind = (["buses", "lines", "trafos"] as const)[step - 1]!;
      body.append(h("p", "cap", kind === "buses" ? "Loads and generation in MW / MVAr; V in pu. Qmin / Qmax in MVAr (±9999 = no limit)."
        : kind === "lines" ? "R, X in ohm or ohm/km; B in uS, uS/km or total MVAr charging."
          : "kV From / kV To are the rated voltages; R and X are per unit on the transformer's own MVA."));
      body.append(editTable(kind, ex[kind], ex, () => { result = null; }));
    } else {
      await convert();
      if (!result) {
        body.append(h("div", "gl-bad", problem || "The data could not be converted."));
      } else {
        body.append(h("p", "cap", "Check these against your hand calculation, then load them as the project."));
        const tabs = h("div", "wz-review");
        tabs.append(h("div", "sec", "Base values per zone"), table(result.zones),
          h("div", "sec", "Every converted value"), table(result.table, { maxHeight: 220, digits: { "Per unit": 6 } }));
        body.append(tabs);
      }
    }
    foot.replaceChildren();
    const cancel = h("button", "btn", "Cancel");
    cancel.addEventListener("click", () => d.close());
    const back = h("button", "btn", "Back");
    back.disabled = step === 0;
    back.addEventListener("click", () => { step--; void draw(); });
    const next = h("button", "btn primary", step === 4 ? "Load into project" : "Next");
    next.disabled = step === 4 && !result;
    next.addEventListener("click", async () => {
      if (step < 4) { step++; void draw(); return; }
      if (!result) return;
      setState({
        case: { name: "Textbook case", bus: result.bus, lines: result.lines,
                settings: { ...DEFAULT_SETTINGS, base: sys.sbase } },
        results: null, solvedCase: null, solvedSig: null, selection: null, outage: null, started: true,
        conversion: { zones: result.zones, table: result.table },
        fileName: "textbook_case.gridlens.json",
      });
      log("info", `Loaded textbook case: ${result.bus.length} buses, ${result.lines.length} branches (base ${sys.sbase} MVA). Press Run.`);
      d.close();
    });
    foot.append(cancel, h("span", "fill"), back, next);
  };
  d.addEventListener("close", () => d.remove());
  await draw();
  d.showModal();
}

function label(text: string, input: HTMLElement): HTMLLabelElement {
  const l = h("label", "field");
  l.append(h("span", "", text), input);
  return l;
}
export { fmt };
