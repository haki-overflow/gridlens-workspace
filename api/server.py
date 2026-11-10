"""GridLens API: JSON in, JSON out. Run: ./run_api.sh (docs at /docs).

A "case" is {"bus": [records], "lines": [records], "settings": {...}}
with the same columns as the app's bus / line tables (per unit). Every
endpoint that takes a case validates it with gridcore.prep_case first and
answers 422 {"problems": [...], "notes": [...]} when the data is wrong.
Any other failure is also a 422 with a one-line problem, never a stack
trace. All maths is done by the existing modules; this file only moves
data in and out. Long studies can also run as background jobs (/api/jobs,
jobs.py): start, poll progress, cancel; an unknown job id is a 404.
"""
from pathlib import Path
from typing import Any, Literal, Optional

import numpy as np
import pandas as pd
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import base64

import cables
import cascade as cascade_study
import controls
import dclink
import excel
import gridcore
import figures
import formats
import harmonics
import jobs
import motors
import reliability
import timeline
import topics
import working as W
from gridcore import CASES
from solver import build_ybus
import iec60909
from studies import fault_analysis

from .schema import complex_in, frame, to_json

DIST = Path(__file__).resolve().parent.parent / "web" / "dist"

app = FastAPI(title="GridLens API", version="3.6",
              description="Load flow, N-1, faults and textbook tools as JSON.")


# ------------------------------------------------------------------ models
class Settings(BaseModel):
    method: str = "Newton-Raphson"
    tol: float = 1e-8
    base: float = 100.0
    vmin: float = 0.95
    vmax: float = 1.10
    qlim: bool = False
    taps: bool = False
    shunts: bool = False
    init: str = Field("flat", description='"flat" (1∠0° start) or "setpoint" (V and Va columns)')
    fallback: bool = Field(True, description="try other methods/starts when the load flow "
                           "does not converge")
    freq: float = 50.0
    units: str = Field("pu", description='"pu" (per unit on base MVA) or "actual" '
                       "(MW, MVAr, kV, ohm, uS), converted per bus base kV")


class Case(BaseModel):
    bus: list[dict[str, Any]]
    lines: list[dict[str, Any]]
    settings: Settings = Field(default_factory=Settings)
    name: Optional[str] = Field(None, description="Case name (a label only).")
    day: Optional[dict[str, Any]] = Field(None, description='The 24 h day: {"load": [24 shares '
                                          'of the entered load], "sun": [24 shares of the solar '
                                          'peak]}, hourly from 00:00; a missing curve is the '
                                          "default (GET /api/day). Only used with ?hour= and by "
                                          "/api/timeline.")


class FaultIn(BaseModel):
    case: Case
    xd: float = 0.2
    zf: float = 0.0
    kv: float = 33.0


class ShortIn(BaseModel):
    case: Case
    level: str = Field("max", description='"max" (largest currents, c = 1.10 above 1 kV) or '
                       '"min" (c = 1.00)')
    tmin: float = Field(0.1, description="Minimum time delay of the breakers (s), for Ib")
    kv: float = Field(33.0, description="Nominal kV of the buses that have none")
    bus: int = Field(1, description="The faulted bus (row, 1-based); /api/shortcircuit/fault")
    kind: str = Field("3-phase", description='"3-phase", "SLG", "LL" or "DLG"')


class MotorIn(BaseModel):
    case: Case
    bus: int = Field(1, description="The bus whose motor starts (row, 1-based)")
    kv: float = Field(33.0, description="Nominal kV of the buses that have none (for kA)")


class HarmIn(BaseModel):
    case: Case
    kv: float = Field(33.0, description="Nominal kV of the buses that have none (limits, A)")
    scan: Optional[int] = Field(None, description="Bus (row, 1-based) for a frequency scan; 0 = "
                                "the most distorted bus (bus 1 without converters)")


class CableIn(BaseModel):
    type: str = Field(..., description="A name from /api/cables")
    km: float = Field(..., description="Length in km")
    kv: float = Field(..., description="Base kV of the buses it joins")
    base: float = Field(100.0, description="System base MVA")
    freq: float = Field(50.0, description="Frequency in Hz")
    units: Literal["pu", "actual"] = "pu"


class SeqFaultIn(BaseModel):
    case: Case
    kind: str = "SLG"
    bus: int = 1
    zf: Any = 0.0
    prefault: str = Field("flat", description='"flat" (1∠0°) or "loadflow"')
    gens: Optional[list[dict[str, Any]]] = None
    branches: Optional[list[dict[str, Any]]] = None
    kv: Optional[list[float]] = None


class IterIn(BaseModel):
    case: Case
    method: Optional[str] = None
    tol: Optional[float] = None
    alpha: float = 1.0


class AnswerIn(BaseModel):
    case: Case
    show: int = 2
    conversion: Optional[dict[str, list[dict[str, Any]]]] = None


class DispatchIn(BaseModel):
    units: list[dict[str, Any]]
    PD: float
    B: Optional[list[list[float]]] = None
    B0: Optional[list[float]] = None
    B00: float = 0.0
    pu_base: Optional[float] = Field(None, description="If set, B, B0, B00 "
                                     "are per unit on this MVA base.")
    use_limits: bool = True
    tol: float = 1e-6


class SymIn(BaseModel):
    abc: Optional[list[Any]] = None
    s012: Optional[list[Any]] = None


class TLineIn(BaseModel):
    model: str = "medium (π)"
    R: float = 0.1
    X: float = 0.5
    B_uS: float = 3.2
    length: float = 150.0
    VR_kV: float = 220.0
    PR_MW: float = 150.0
    pf: float = 0.85
    lagging: bool = True


class ImportIn(BaseModel):
    filename: str = Field(..., description="decides the reader: .m (MATPOWER), "
                          ".cdf / .txt (IEEE common format), .csv (GridLens templates), "
                          ".xlsx (GridLens Excel template: send it base64 in data)")
    text: str = ""
    data: Optional[str] = Field(None, description="the file's bytes, base64 (.xlsx)")
    lines_text: Optional[str] = Field(None, description="the line CSV, for CSV imports")


class ToPuIn(BaseModel):
    sbase: float
    ref_bus: int
    ref_kv: float
    buses: list[dict[str, Any]]
    lines: list[dict[str, Any]] = []
    trafos: list[dict[str, Any]] = []


# ---------------------------------------------------------- error handling
class Problems(Exception):
    def __init__(self, problems, notes=(), status=422):
        self.problems, self.notes, self.status = list(problems), list(notes), status


@app.exception_handler(Problems)
async def _problems(_, e: Problems):
    return JSONResponse(status_code=e.status,
                        content={"problems": e.problems, "notes": e.notes})


@app.exception_handler(RequestValidationError)
async def _bad_request(_, e: RequestValidationError):
    return JSONResponse(status_code=422, content={"problems": [
        f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()]})


def _guard(fn, what):
    """Run fn(); any error becomes a 422 problem instead of a traceback."""
    try:
        return fn()
    except Problems:
        raise
    except Exception as e:
        raise Problems([f"{what} failed: {e}"]) from None


# ----------------------------------------------------------------- helpers
def _cfg(case):
    return case.settings.model_dump()


def _prep(case, open_ok=False):
    """Validated per-unit tables; 422 on problems. open_ok: buses cut off
    by open breakers are accepted (see prep_case)."""
    b, l, probs, notes = _guard(lambda: gridcore.prep_case(
        frame(case.bus), frame(case.lines), _cfg(case), open_ok), "Validation")
    if probs:
        raise Problems(probs, notes)
    return b, l, notes


def _day(case):
    """The case's day curves (load, sun); a bad profile is a 422."""
    try:
        return timeline.profile(case.day)
    except ValueError as e:
        raise Problems([str(e)]) from None


def _at_hour(case, b, hour):
    """The bus table at that hour of the case's day (hour None: as entered)."""
    if hour is None:
        return b
    if not 0 <= hour <= timeline.HOURS:
        raise Problems(["hour must be from 0 to 24."])
    return timeline.at_hour(b, hour, *_day(case))


def _moment(case, b, b_at, hour, res, dead=()):
    """The day readout of one answer: what the bar under the diagram says."""
    base = case.settings.base
    load_mw, solar_mw = timeline.totals(b, hour, *_day(case), base)
    return {"hour": hour, "load_mw": load_mw, "solar_mw": solar_mw,
            "slack_mw": timeline.slack_mw(b_at, res, dead, base)}


def _loadflow(case, hour=None):
    """Main load flow as run_study does it (Q limits when on), with the tap
    changers and switched banks run (controls.py): b, l, res, flows, ok,
    hist, b_lf (bus types after Q-limit switching), qlog, ctl. b and l hold
    the controls where they ended (Tap moved, banks in Bs); ctl is their
    state as JSON (None without any). hour: solved at that hour of the
    case's day (b keeps the loads as entered)."""
    b0, l0, _ = _prep(case)
    _at_hour(case, b0, hour)            # a bad hour or day is a 422 before any solve
    s = case.settings

    def solve(b, l):
        out = gridcore.loadflow(_at_hour(case, b, hour), l, s.method, s.tol, s.qlim,
                                s.init, s.fallback)
        return (out[0]["V (pu)"].to_numpy(float) if out[2] else None), out

    def run():
        if not controls.present(b0, l0):
            return (b0, l0, *solve(b0, l0)[1][:6], None)
        b, l, out, state = controls.settle(b0, l0, solve)
        return (b, l, *out[:6], _ctl(state))
    return _guard(run, "Load flow")


def _ctl(state):
    """A controls state (controls.settle) as JSON: taps per branch (null where
    fixed), steps per bus (bank steps in, null where none, of
    controls.BANK_STEPS), log, settled."""
    return None if state is None else {
        "taps": to_json(state["taps"]),
        "steps": [None if n < 0 else int(n) for n in state["steps"]],
        "of": controls.BANK_STEPS, "log": to_json(state["log"]), "settled": state["settled"]}


def _bus_kv(b, default):
    """Base kV per bus: the bus kV column where given (> 0), else default."""
    if "kV" not in b:
        return np.full(len(b), float(default))
    kv = pd.to_numeric(b["kV"], errors="coerce").to_numpy(float)
    return np.where(np.isfinite(kv) & (kv > 0), kv, float(default))


# --------------------------------------------------------------- endpoints
@app.get("/api/cases")
def cases():
    return {"cases": list(CASES)}


@app.get("/api/case/{name}")
def case(name: str):
    if name not in CASES:
        return JSONResponse(status_code=404, content={
            "problems": [f"No preset called {name!r}."], "cases": list(CASES)})
    bus, lines = CASES[name]
    return {"name": name, "bus": to_json(bus), "lines": to_json(lines),
            "settings": Settings().model_dump()}


@app.post("/api/import")
def import_case(body: ImportIn):
    """A case file -> a GridLens case (per unit, taps and shunts on; an Excel
    template keeps the units and frequency of its Settings sheet)."""
    if body.filename.lower().endswith(".xlsx"):
        def read():
            if not body.data:
                raise ValueError("send the .xlsx bytes base64 in data.")
            return excel.read(base64.b64decode(body.data), body.filename.rsplit(".", 1)[0])
        c = _guard(read, "Import")
    else:
        c = _guard(lambda: formats.read_case(body.filename, body.text, body.lines_text), "Import")
    settings = Settings(base=c["base"], taps=True, shunts=True, **c.get("settings", {})).model_dump()
    b, l, probs, notes = _guard(lambda: gridcore.prep_case(c["bus"], c["lines"], settings),
                                "Validation")
    return {"name": c["name"], "bus": to_json(c["bus"]), "lines": to_json(c["lines"]),
            "settings": settings, "notes": c["notes"] + notes, "problems": probs}


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _xlsx(data, filename):
    return Response(data, media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.get("/api/template.xlsx")
def template_xlsx():
    """The Excel case template (excel.py), filled with the 5-bus demo as an
    example: Settings, Buses, Branches and a Read me sheet. Fill it in and
    open it with /api/import (or File > Open in the workspace)."""
    return _xlsx(excel.template(), "gridlens-template.xlsx")


@app.post("/api/export.xlsx")
def export_xlsx(case: Case):
    """The case as an Excel template, to edit in Excel and open again."""
    data = _guard(lambda: excel.template(dict(
        name=case.name, bus=case.bus, lines=case.lines, settings=case.settings.model_dump())),
        "Excel export")
    stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in (case.name or "case"))
    return _xlsx(data, f"{stem}.xlsx")


@app.post("/api/validate")
def validate(case: Case, open_ok: bool = False):
    """open_ok: buses cut off only by open breakers are a note, not a
    problem (the diagram draws them dark)."""
    b, l, probs, notes = _guard(lambda: gridcore.prep_case(
        frame(case.bus), frame(case.lines), _cfg(case), open_ok), "Validation")
    return {"problems": probs, "notes": notes}


def _study(case, b, l, notes, progress=None):
    """The full study (run_study) on validated tables, as JSON."""
    s = case.settings
    out = _guard(lambda: gridcore.run_study(b, l, s.method, s.tol, s.base,
                                            s.vmin, s.vmax, s.qlim, s.init,
                                            s.fallback, progress), "Study")
    pv, lam = out.pop("pv")
    if out["ok"] and len(out["attempts"]) > 1:
        notes = notes + [f"{s.method} ({s.init} start) did not converge; solved with "
                         f"{out['solved_with']}. See Solve > Do the 3 methods agree?"]
    return {**to_json(out), "pv": {"curve": to_json(pv), "lambda_max": lam},
            "notes": notes}


def _held(case, b, l, notes):
    """Tables with the tap changers and banks where the load flow leaves
    them, for the studies that hold them there (N-1, P-V curve)."""
    if not controls.present(b, l):
        return b, l, notes
    b, l, *_, ctl = _loadflow(case)
    if not ctl["settled"]:
        notes = notes + ["The tap changers and switched banks did not come to rest; the study "
                         "holds them where they stopped."]
    return b, l, notes


@app.post("/api/study")
def study(case: Case):
    """The full study. Tap changers and switched banks act in the load flow
    and are then held where they ended for the N-1 table and the P-V curve."""
    b, l, notes = _prep(case)
    return _study(case, *_held(case, b, l, notes))


@app.post("/api/loadflow")
def loadflow(case: Case, soft: bool = False, hour: Optional[float] = None):
    """Live mode: the main load flow alone (the fallback chain and Q limits
    as in /api/study, same res and flows), without the method check, N-1 or
    the P-V curve, so it can run again after every edit. loading is the %
    of Rate per branch, in flows order (null where a branch has no Rate).
    With ?soft=true bad data is answered 200 {"problems", "notes"} instead of
    422: the diagram asks after every edit of a drawing in progress, and a
    browser logs every 4xx as an error.
    ?hour= (0 to 24): the load flow at that hour of the case's day
    (timeline.py: loads scaled, solar fed in); the answer then has day
    {hour, load_mw, solar_mw, slack_mw}. Without it the case as entered.
    Tap changers and switched banks (controls.py) act before the answer;
    controls is then their state (taps, steps, log, settled)."""
    try:
        b, l, res, flows, ok, hist, _, _, ctl = _loadflow(case, hour)
    except Problems as e:
        if not soft:
            raise
        return {"problems": e.problems, "notes": e.notes}
    base = case.settings.base
    out = {
        "res": to_json(res), "flows": to_json(flows), "ok": bool(ok),
        "iterations": len(hist) - 1, "base": base,
        "loss_mw": float(flows["Loss_P"].sum() * base),
        "loading": to_json(gridcore.line_loading(flows, l, base)["Loading (%)"].to_numpy())}
    if ctl:
        out["controls"] = ctl
    if dclink.present(l) and ok:
        out["dc"] = to_json(dclink.states(l, res, base))
    if hour is not None:
        out["day"] = _moment(case, b, _at_hour(case, b, hour), hour, res)
    # a ready JSONResponse: FastAPI's own encoder would walk every number again
    return JSONResponse(out)


@app.post("/api/cascade")
def cascade(case: Case, soft: bool = False, hour: Optional[float] = None):
    """Trip + cascade (cascade.py): the states the network goes through once
    the overload relays act, worst overload first, until nothing is above
    its rating. steps[0] is the case as given (its open breakers out; buses
    they cut off are dark, not an error); every later step has the branch
    that tripped (trip: row, 0-based; trip_pct: its loading). Per step: res,
    flows and loading as /api/loadflow, dead (bus numbers without supply),
    collapsed (parts lost to voltage collapse), lost_mw, loss_mw. open lists
    the rows out of service in the case itself. ?soft=true and ?hour= as
    /api/loadflow (day is the readout of the last step). Tap changers and
    banks act in every step, from where they were in the step before."""
    try:
        b0, l, notes = _prep(case, open_ok=True)
        b = _at_hour(case, b0, hour)
        ops = dclink.points(l)                 # the DC links at 1 pu, held through the cascade
        b = dclink.fold(b, l, ops)
    except Problems as e:
        if not soft:
            raise
        return {"problems": e.problems, "notes": e.notes}
    base = case.settings.base
    steps = _guard(lambda: cascade_study.cascade(b, l, base, case.settings.qlim), "The cascade")
    day = {} if hour is None else {
        "day": _moment(case, b0, b, hour, steps[-1]["res"], steps[-1]["dead"])}
    return JSONResponse({
        **day, "base": base, "notes": notes,
        "open": [int(k) for k in np.flatnonzero(~dclink.ac_on(l))],
        "steps": [{"trip": s["trip"], "trip_pct": s["trip_pct"], "res": to_json(s["res"]),
                   "flows": to_json(dclink.fill(s["flows"], ops)), "loading": to_json(s["loading"]),
                   "dead": [int(i) + 1 for i in s["dead"]],
                   "collapsed": [[i + 1 for i in part] for part in s["collapsed"]],
                   "lost_mw": s["lost_mw"], "loss_mw": s["loss_mw"],
                   **({"controls": _ctl(s["controls"])} if s["controls"] else {})}
                  for s in steps]})


@app.get("/api/day")
def day_default():
    """The default day: 24 hourly shares of the entered load and of the solar peak."""
    return {"load": list(timeline.LOAD), "sun": list(timeline.SUN), "step": timeline.STEP}


@app.post("/api/timeline")
def day_summary(case: Case, soft: bool = False):
    """The whole day in one answer (timeline.day): a row every quarter of an
    hour from 00:00 to 24:00 with load_mw, solar_mw, slack_mw, loss_mw, vmin,
    vmax, max_loading, over, low, high, dead, lost_mw, trips and ok; null
    where an hour has no solution. Each row is what /api/loadflow?hour=
    (with a breaker open: /api/cascade?hour=) gives at that hour. load and
    sun are the curves used. ?soft=true as /api/loadflow."""
    try:
        b, l, _ = _prep(case, open_ok=True)
        load, sun = _day(case)
    except Problems as e:
        if not soft:
            raise
        return {"problems": e.problems, "notes": e.notes}
    s = case.settings
    rows = _guard(lambda: timeline.day(b, l, s.base, s.vmin, s.vmax, load, sun, method=s.method,
                                       tol=s.tol, qlim=s.qlim, init=s.init, fallback=s.fallback),
                  "The day")
    return JSONResponse({"base": s.base, "load": load.tolist(), "sun": sun.tolist(),
                         "rows": to_json(rows)})


# -------------------------------------------------------------------- jobs
class JobIn(BaseModel):
    kind: Literal["study", "layout"] = Field(
        "study", description='"study": everything /api/study returns (load flow, method '
        'check, N-1, P-V curve); "layout": what /api/layout returns (minutes for a big case '
        "without bus positions)")
    case: Case


JOBS = {"study": _study, "layout": lambda case, b, l, notes, progress: _layout(b, l, progress)}


def _job(job_id, snap):
    if snap is None:
        raise Problems([f"No job {job_id!r}: it finished long ago or the server restarted."],
                       status=404)
    return snap


@app.post("/api/jobs", status_code=202)
def job_start(body: JobIn):
    """Start a study in the background (the data is checked first: bad data
    is a 422 here, not a failed job). Poll GET /api/jobs/{id} for progress
    and, once status is "done", the result."""
    b, l, notes = _prep(body.case, open_ok=body.kind == "layout")
    if body.kind == "study":
        b, l, notes = _held(body.case, b, l, notes)
    work = JOBS[body.kind]
    return jobs.start(body.kind, lambda progress: work(body.case, b, l, notes, progress))


@app.get("/api/jobs")
def job_list():
    """Every job the server still keeps (queued, running, the last finished), no results."""
    return {"jobs": jobs.listing()}


@app.get("/api/jobs/{job_id}")
def job_get(job_id: str):
    """status queued / running / done / failed / cancelled; stage, done of
    total (null when unknown), elapsed and eta in seconds; result when done,
    problems when failed."""
    return _job(job_id, jobs.get(job_id))


@app.delete("/api/jobs/{job_id}")
def job_cancel(job_id: str):
    """Cancel a job: its status is "cancelled" at once and the next job of its
    kind starts; the work itself stops within one outage, load flow or layout
    step."""
    return _job(job_id, jobs.cancel(job_id))


def _layout(b, l, progress=None):
    edges = [(int(f) - 1, int(t) - 1) for f, t in zip(l["From"], l["To"])]
    return to_json(_guard(lambda: figures.layout(len(b), edges, b, progress=progress), "Layout"))


@app.post("/api/layout")
def layout(case: Case):
    b, l, _ = _prep(case, open_ok=True)   # a drawing: buses behind open breakers included
    return _layout(b, l)


@app.post("/api/outage/{k}")
def outage(k: int, case: Case):
    b, l, _ = _prep(case)
    if not 0 <= k < len(l):
        raise Problems([f"Line index k must be 0 to {len(l) - 1} (row order)."])
    res, flows, ok, hist, cut = _guard(lambda: gridcore.outage(b, l, k, case.settings.qlim),
                                       "Outage")
    return {"line": f"{int(l['From'][k])}-{int(l['To'][k])}", "res": to_json(res),
            "flows": to_json(flows), "ok": bool(ok), "hist": to_json(hist),
            "cut_off": [int(i) + 1 for i in cut],
            "lost_load": float(b["Pd"].to_numpy(float)[cut].sum() * case.settings.base)}


@app.post("/api/fault")
def fault(body: FaultIn):
    b, l, res, *_ = _loadflow(body.case)
    kv = _bus_kv(b, body.kv)
    tbl, Z, V0, If = _guard(lambda: fault_analysis(
        b, l, res, body.xd, body.zf, body.case.settings.base,
        body.kv if np.all(kv == body.kv) else kv), "Fault analysis")
    out = {"table": to_json(tbl), "V0": to_json(V0), "If": to_json(If)}
    if len(b) <= W.TEACH_MAX:     # the dense Zbus only where someone could read it
        out["Z"] = to_json(Z)
    return out


def _short(body):
    """Tables for the IEC 60909 study: open breakers are fine (no load flow is
    run), bad short-circuit data is a 422."""
    b, l, notes = _prep(body.case, open_ok=True)
    probs = iec60909.check(b, l)
    if not body.tmin > 0:
        probs.append("Short circuit: the minimum time delay must be greater than 0 s.")
    if body.level not in iec60909.CASES:
        probs.append('Short circuit: the case must be "max" or "min".')
    if probs:
        raise Problems(probs, notes)
    return b, l, notes, _bus_kv(b, body.kv)


@app.post("/api/shortcircuit")
def shortcircuit(body: ShortIn, soft: bool = False):
    """IEC 60909 short-circuit currents at every bus (iec60909.py): Ik'' for a
    three-phase, line-to-earth, line-to-line and two-line-to-earth fault, the
    peak ip, the breaking current Ib at tmin and the fault power Sk''. The
    equivalent voltage source at the fault: no load flow, loads left out.
    notes name the defaults that were used. ?soft=true as /api/loadflow."""
    try:
        b, l, notes, kv = _short(body)
        tbl, more = _guard(lambda: iec60909.table(b, l, body.case.settings.base, kv, body.level,
                                                  body.tmin), "Short circuit")
    except Problems as e:
        if not soft:
            raise
        return {"problems": e.problems, "notes": e.notes}
    return JSONResponse({"table": to_json(tbl), "notes": notes + more, "level": body.level,
                         "tmin": body.tmin, "base": body.case.settings.base})


@app.post("/api/shortcircuit/fault")
def shortcircuit_fault(body: ShortIn, soft: bool = False):
    """One fault at one bus: the currents at the fault (kA), the share of its
    voltage every bus keeps (per phase), the current at each end of every
    branch (kA; Dir 1 = From to To, -1 = To to From, 0 = none) and what each
    source feeds in. ?soft=true as /api/loadflow."""
    try:
        b, l, notes, kv = _short(body)
        if not 1 <= body.bus <= len(b):
            raise Problems([f"Short circuit: there is no bus {body.bus}."], notes)
        f = _guard(lambda: iec60909.fault(b, l, body.case.settings.base, kv, body.bus, body.kind,
                                          body.level, body.tmin), "Short circuit")
    except Problems as e:
        if not soft:
            raise
        return {"problems": e.problems, "notes": e.notes}
    f["notes"] = notes + f["notes"]
    return JSONResponse(to_json(f))


@app.post("/api/motorstart")
def motorstart(body: MotorIn, soft: bool = False):
    """Induction motor starting (motors.py): the motor at one bus starts,
    and three load flows say what the network goes through: before (the
    case as entered, the motor off), starting (the motor at standstill as
    its locked-rotor impedance, tap changers and banks held where they
    were) and running (the motor at rated output). stages: per stage ok,
    res, flows, loading, loss_mw (and controls when the case has any); dip:
    % per bus from before to starting; the motor's numbers (start_ka,
    torque in % of rated, ...) and the verdict ("ok", "deep" or "fails")
    with words. ?soft=true as /api/loadflow."""
    case = body.case
    try:
        b, l, notes = _prep(case)
        probs = motors.check(b)
        if not 1 <= body.bus <= len(b):
            probs.append(f"Motor starting: there is no bus {body.bus}.")
        elif not motors.size(b)[body.bus - 1] > 0:
            probs.append(f"Motor starting: bus {body.bus} has no motor. Give it one with the "
                         "Motor tool (M) or the Motor column.")
        if probs:
            raise Problems(probs, notes)
    except Problems as e:
        if not soft:
            raise
        return {"problems": e.problems, "notes": e.notes}
    s, base, i = case.settings, case.settings.base, body.bus - 1

    def solve(bb, ll):
        try:
            out = gridcore.loadflow(bb, ll, s.method, s.tol, s.qlim, s.init, s.fallback)
        except ValueError:          # singular: no solution, as a load flow that diverged
            return None, None
        return motors.voltages(out), out

    def run():
        settle = controls.settle if controls.present(b, l) else None
        stages, states = motors.start(b, l, i, solve, settle)
        return stages, states, motors.summary(b, i, [v for v, _ in stages], _bus_kv(b, body.kv),
                                              base)
    stages, states, out = _guard(run, "Motor starting")

    def stage(k):
        v, lf = stages[k]
        if v is None:
            return {"ok": False}
        flows = lf[1]
        st = {"ok": True, "res": to_json(lf[0]), "flows": to_json(flows),
              "loss_mw": float(flows["Loss_P"].sum() * base),
              "loading": to_json(gridcore.line_loading(flows, l, base)["Loading (%)"].to_numpy())}
        if states:
            st["controls"] = _ctl(states[k])
        return st
    return JSONResponse(to_json({**out, "stages": [stage(k) for k in range(3)],
                                 "notes": notes, "base": base}))


@app.post("/api/harmonics")
def harmonic_study(body: HarmIn, soft: bool = False):
    """Harmonics from converter loads (harmonics.py): the load flow of the
    case as entered, then the network solved once at every order the
    converters feed in (bus column Conv = the part of Pd drawn through a
    converter, Pulse 6 or 12). buses: per bus the nominal kV, V1, THD (%),
    its largest order and the IEEE 519 limits; vh: % per bus and order;
    branches: A per branch (i_rms, ih per order, i1 at 50 / 60 Hz) and the
    way the harmonic power flows (dir, dir_h); converters; summary (verdict
    "none", "ok" or "over", words). scan: also the impedance against the
    order at that bus (bus, h, z_ohm, peaks = resonances). ?soft=true as
    /api/loadflow."""
    case, base = body.case, body.case.settings.base
    try:
        b0, _, notes = _prep(case)
        probs = harmonics.check(b0)
        if body.scan is not None and not 0 <= body.scan <= len(b0):
            probs.append(f"Harmonics: there is no bus {body.scan}.")
        if probs:
            raise Problems(probs, notes)
        b, l, res, _, ok, *_ = _loadflow(case)
        if not ok:
            raise Problems(["Harmonics: the load flow did not converge, so there is no "
                            f"{case.settings.freq:g} Hz answer to start from."], notes)
        kv = _bus_kv(b, body.kv)
        out = _guard(lambda: harmonics.study(b, l, res, base, kv), "Harmonics")
        scan = None
        if body.scan is not None:
            at = (body.scan or out["summary"]["worst_bus"] or 1) - 1
            scan = {"bus": at + 1, **_guard(
                lambda: harmonics.scan(b, l, res, base, kv, at), "Harmonics")}
    except Problems as e:
        if not soft:
            raise
        return {"problems": e.problems, "notes": e.notes}
    buses = pd.DataFrame({
        "Bus": np.arange(1, len(b) + 1), "kV": kv, "V1 (pu)": res["V (pu)"].to_numpy(float),
        "THD (%)": out["thd"], "Limit (%)": out["limit_thd"], "Largest": out["worst_h"],
        "Largest (%)": out["worst_vh"], "Limit one (%)": out["limit_one"], "OK": out["ok"]})
    branches = {"From": l["From"].astype(int).tolist(), "To": l["To"].astype(int).tolist(),
                **{k: out[k] for k in ("i_rms", "i1", "ih", "dir", "dir_h")}}
    return JSONResponse(to_json({
        "orders": out["orders"], "buses": buses, "vh": out["vh"], "branches": branches,
        "converters": out["converters"], "summary": out["summary"], "scan": scan,
        "notes": notes, "base": base, "freq": case.settings.freq}))


@app.get("/api/cables")
def cable_types():
    """The cable library (cables.py): name, rated kV, r and x (ohm/km, x at
    50 Hz), c (uF/km), amps."""
    return {"types": [{"name": k, "kv": v[0], "r": v[1], "x": v[2], "c": v[3], "amps": v[4]}
                      for k, v in cables.TYPES.items()]}


@app.post("/api/cable")
def cable(body: CableIn):
    """R, X, B and Rate (MVA) of km of a library cable, in the case's units
    (per unit on base MVA, or ohm and uS), and notes (a type rated for
    another voltage). A bad type, length or kV is a 422."""
    try:
        out = cables.params(body.type, body.km, body.kv, body.base, body.freq, body.units)
    except ValueError as e:
        raise Problems([str(e)]) from None
    return {**out, "notes": cables.notes(body.type, body.kv)}


@app.post("/api/reliability")
def reliability_study(case: Case, soft: bool = False):
    """Reliability of supply (reliability.py): every branch in service fails
    (branch columns Fail per year and Repair hours, defaults by kind), the
    overload relays act (as /api/cascade), and the buses left dark lose
    supply for the repair. buses: per bus the load, UPS hours (bus column
    Ups), failures and hours a year without supply, what reaches the load
    past the UPS, availability and energy not supplied; outages: per branch
    (ranked by energy not supplied) the buses it cuts off; lost: branch row
    (1-based) -> bus numbers; dark: buses without supply in the case as
    given; over: branches above their rating as given; summary; defaults
    (fail, repair per kind). Open breakers are accepted; DC links are held
    at 1 pu as in the cascade and do not fail. ?soft=true as /api/loadflow."""
    base = case.settings.base
    try:
        b0, l, notes = _prep(case, open_ok=True)
        probs = reliability.check(b0, l)
        if probs:
            raise Problems(probs, notes)
        b = dclink.fold(b0, l, dclink.points(l))
    except Problems as e:
        if not soft:
            raise
        return {"problems": e.problems, "notes": e.notes}
    out = _guard(lambda: reliability.study(b, l, base, case.settings.qlim,
                                           load=b0["Pd"].to_numpy(float) * base), "Reliability")
    return JSONResponse(to_json({
        "buses": out["buses"], "outages": out["outages"],
        "lost": {str(k + 1): [int(i) + 1 for i in v] for k, v in out["lost"].items()},
        "dark": [int(i) + 1 for i in out["dark"]], "over": [int(k) + 1 for k in out["over"]],
        "summary": out["summary"], "notes": notes, "base": base,
        "defaults": {k: {"fail": f, "repair": r} for k, (f, r) in reliability.DEFAULTS.items()}}))


@app.post("/api/seqfault")
def seqfault(body: SeqFaultIn):
    b, l, res, *_ = _loadflow(body.case)
    n = len(b)
    g0, b0 = topics.seed_tables(b, l)
    gens = frame(body.gens) if body.gens is not None else g0
    br = frame(body.branches) if body.branches is not None else b0
    kv = np.asarray(body.kv, float) if body.kv is not None else _bus_kv(b, 33.0)
    vf = np.ones(n, complex) if body.prefault == "flat" else \
        res["V (pu)"].to_numpy() * np.exp(1j * np.radians(res["Angle (deg)"].to_numpy()))
    zf, base = complex_in(body.zf), body.case.settings.base

    def run():
        r = topics.solve_fault(body.kind, body.bus, gens, br, vf, zf, base, kv)
        return r, topics.fault_table(body.kind, gens, br, vf, zf, base, kv)
    r, tab = _guard(run, "Sequence fault")
    return {**to_json(r), "table": to_json(tab), "gens": to_json(gens),
            "branches": to_json(br), "kv": to_json(kv)}


def _teaching_size(case):
    """Show working builds dense matrices and step-by-step tables: small cases
    only, refused before any load flow is run."""
    if len(case.bus) > W.TEACH_MAX:
        raise Problems([f"Show working is for cases up to {W.TEACH_MAX} buses; this one has "
                        f"{len(case.bus)}. The matrices and step-by-step tables would be too big to "
                        "read; the results pages have every number."])


@app.post("/api/ybus")
def ybus(case: Case):
    _teaching_size(case)
    _, l, _, _, _, _, b_lf, *_ = _loadflow(case)
    parts = _guard(lambda: W.ybus_parts(b_lf, l), "Ybus")
    return {"parts": to_json(parts), "Y": to_json(build_ybus(len(b_lf), l, b_lf))}


@app.post("/api/iterations")
def iterations(body: IterIn):
    _teaching_size(body.case)
    _, l, _, _, _, _, b_lf, *_ = _loadflow(body.case)
    method = body.method or body.case.settings.method
    tol = body.tol or (1e-6 if method == "Gauss-Seidel" else 1e-8)

    def run():
        if method == "Gauss-Seidel":
            return W.gauss_seidel_trace(b_lf, l, body.alpha, tol, 2000)
        if method == "Fast Decoupled":
            return W.fast_decoupled_trace(b_lf, l, tol)
        if method == "Newton-Raphson":
            return W.newton_trace(b_lf, l, tol)
        raise ValueError(f"unknown method {method!r}")
    return {"method": method, "tol": tol, "trace": to_json(_guard(run, "Trace"))}


@app.post("/api/answer")
def answer(body: AnswerIn):
    _teaching_size(body.case)
    _, l, res, flows, _, _, b_lf, *_ = _loadflow(body.case)
    s = body.case.settings
    conv = None if body.conversion is None else \
        {k: frame(v) for k, v in body.conversion.items()}
    text = _guard(lambda: W.answer_text(
        b_lf, l, res, flows, s.base, s.method,
        W.trace_lines(s.method, b_lf, l, tol=s.tol, show=body.show),
        conversion=conv), "Answer")
    return {"text": text}


@app.post("/api/dispatch")
def dispatch(body: DispatchIn):
    def run():
        B, B0, B00 = body.B, body.B0, body.B00
        if body.pu_base and B is not None:
            B, B0, B00 = topics.b_from_pu(B, B0 if B0 is not None else [0.0] * len(B),
                                     B00, body.pu_base)
        return topics.dispatch(frame(body.units), body.PD, B, B0, B00,
                          use_limits=body.use_limits, tol=body.tol)
    return to_json(_guard(run, "Dispatch"))


@app.post("/api/symcomp")
def symcomp(body: SymIn):
    if body.abc is None and body.s012 is None:
        raise Problems(['Give "abc" (phase -> sequence) or "s012" '
                        "(sequence -> phase), three phasors each."])
    out = {}
    if body.abc is not None:
        out["s012"] = to_json(_guard(lambda: topics.to_sequence(
            [complex_in(v) for v in body.abc]), "to_sequence"))
    if body.s012 is not None:
        out["abc"] = to_json(_guard(lambda: topics.to_phase(
            [complex_in(v) for v in body.s012]), "to_phase"))
    return out


@app.post("/api/tline")
def tline(body: TLineIn):
    p = body.model_dump()

    def run():
        A, B, C, Dd = topics.abcd(p["model"], p["R"], p["X"], p["B_uS"], p["length"])
        return dict(abcd=dict(A=A, B=B, C=C, D=Dd), performance=topics.performance(**p))
    return to_json(_guard(run, "Line calculation"))


@app.post("/api/topu")
def topu(body: ToPuIn):
    r = _guard(lambda: topics.to_pu(body.sbase, body.ref_bus, body.ref_kv,
                                   frame(body.buses), frame(body.lines),
                                   frame(body.trafos)), "Per-unit conversion")
    return to_json(r)


@app.get("/api/units/example")
def units_example():
    """The textbook example (real units) that the input wizard starts from."""
    ex = topics.UNITS_EXAMPLE
    return to_json({"sbase": ex["sbase"], "ref_bus": ex["ref_bus"], "ref_kv": ex["ref_kv"],
                    "buses": ex["buses"], "lines": ex["lines"], "trafos": ex["trafos"],
                    "z_units": list(topics.Z_UNITS), "b_units": list(topics.B_UNITS)})


# --------------------------------------------------------------- AI write-up
class ReportIn(BaseModel):
    summary: str
    model: str


@app.get("/api/lm/models")
def lm_models_ep():
    """Models loaded in LM Studio (empty when the server is not running)."""
    import gridcore as ai_report
    return {"models": ai_report.lm_models(), "url": ai_report.LMSTUDIO_URL}


@app.post("/api/report")
def report(body: ReportIn):
    """Plain-English write-up of the solver's own summary by a local model;
    the model only rephrases the numbers it is given."""
    import gridcore as ai_report
    import requests
    try:
        return {"text": ai_report.ai_report(body.summary, body.model)}
    except requests.ConnectionError:
        raise Problems([f"LM Studio is not reachable at {ai_report.LMSTUDIO_URL}. Open LM Studio, "
                        "load a model and start the server (Developer tab)."])
    except requests.HTTPError as e:
        raise Problems([f"LM Studio refused the request ({e.response.status_code}). Check that "
                        f"the model id \"{body.model}\" is loaded."])
    except Exception as e:  # noqa: BLE001 - reported to the user, never a stack trace
        raise Problems([f"The write-up failed: {e}"])


# ------------------------------------------------------------ static web app
class _Web(StaticFiles):
    """web/dist (the workspace built by `npm run build`) at "/". Checked on
    every request, so a build made while the server runs is picked up;
    until it exists "/" redirects to the API docs."""

    async def check_config(self):
        # StaticFiles checks its directory before the first request; with no
        # build yet there is nothing to check (get_response redirects)
        if (DIST / "index.html").is_file():
            self.directory = DIST
            await super().check_config()

    async def get_response(self, path, scope):
        if not (DIST / "index.html").is_file():
            return RedirectResponse("/docs")
        self.directory = DIST
        self.all_directories = [DIST]
        return await super().get_response(path, scope)


app.mount("/", _Web(directory=DIST, html=True, check_dir=False), name="web")
