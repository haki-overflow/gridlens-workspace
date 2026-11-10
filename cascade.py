"""Trip + cascade (v3.1): what overload protection does after a breaker opens.

A steady state is solved, the branch loaded furthest above its Rate trips
(the more a relay sees above its setting, the sooner it acts), the flows
shift onto what is left and the next state is solved, until nothing is
above its rating. Buses left with no path to a Slack bus go dark, and so
does a part of the network whose load flow has no solution any more
(voltage collapse). Each state is a phasor load flow, as everywhere in
GridLens: the sequence of trips is modelled, not the seconds between them.
The Slack bus of each part covers whatever generation is lost with the
rest (no generator MW limits, no load shedding)."""
import numpy as np
import pandas as pd

import controls
from gridcore import line_loading
from solver import _on, islands
from studies import _solve

RES = ("V (pu)", "Angle (deg)", "P_inj", "Q_inj")
FLOW = ("P_ij", "Q_ij", "P_ji", "Q_ji", "Loss_P", "Loss_Q")


def steady(bus, lines, qlim=False):
    """The load flow of every part of the network that has a Slack bus:
    (res, flows, dead, collapsed) over the whole case. dead marks the buses
    without supply (V = 0, no flow on their branches): those with no path
    to a Slack, and those in collapsed, the parts (lists of bus rows) whose
    load flow did not converge."""
    n = len(bus)
    slack = bus["Type"].to_numpy() == "Slack"
    res = pd.DataFrame({"Bus": np.arange(1, n + 1), **{c: np.zeros(n) for c in RES}})
    flows = pd.DataFrame({"From": lines["From"].to_numpy(int), "To": lines["To"].to_numpy(int),
                          **{c: np.zeros(len(lines)) for c in FLOW}})
    parts = [np.array(p) for p in islands(n, lines) if slack[p].any()]
    dead, collapsed = np.ones(n, bool), []
    if not parts:
        return res, flows, dead, collapsed
    together = np.sort(np.concatenate(parts))
    if _part(bus, lines, together, qlim, res, flows):
        dead[together] = False
        return res, flows, dead, collapsed
    for p in parts if len(parts) > 1 else []:     # which part is it that fails?
        if _part(bus, lines, p, qlim, res, flows):
            dead[p] = False
        else:
            collapsed.append([int(i) for i in p])
    return res, flows, dead, collapsed or [[int(i) for i in together]]


def _part(bus, lines, keep, qlim, res, flows):
    """Solve the buses keep (rows) with the branches among them and write
    the answer into res and flows; False when it does not converge."""
    row = np.full(len(bus), -1)
    row[keep] = np.arange(len(keep))
    f, t = lines["From"].to_numpy(int) - 1, lines["To"].to_numpy(int) - 1
    inside = (row[f] >= 0) & (row[t] >= 0)
    sub = bus.iloc[keep].reset_index(drop=True)
    if not (inside & _on(lines)).any():           # Slack buses on their own: nothing to solve
        res.loc[keep, "V (pu)"] = sub["V"].to_numpy(float)
        return True
    try:
        r, fl, ok, _ = _solve(sub, lines[inside].assign(From=row[f[inside]] + 1, To=row[t[inside]] + 1)
                              .reset_index(drop=True), qlim)
    except (ArithmeticError, ValueError, np.linalg.LinAlgError, RuntimeError):
        return False
    if not ok or not np.isfinite(r[list(RES)].to_numpy(float)).all():
        return False
    res.iloc[keep, 1:] = r[list(RES)].to_numpy(float)
    flows.iloc[np.flatnonzero(inside), 2:] = fl[list(FLOW)].to_numpy(float)
    return True


def settled(bus, lines, qlim=False, start=None):
    """steady with the tap changers and banks run (controls.py) from start:
    ((res, flows, dead, collapsed), state). Dark buses are left alone."""
    def solve(b, l):
        out = steady(b, l, qlim)
        return out[0]["V (pu)"].to_numpy(float), out
    *_, out, state = controls.settle(bus, lines, solve, start)
    return out, state


def cascade(bus, lines, base=100.0, qlim=False):
    """The states the network goes through, as a list of dicts: first the
    case as given (its own open branches out), then one per relay trip.
    trip: the branch row (0-based) that tripped to give this state, None in
    the first; trip_pct: the loading that tripped it; res, flows: over the
    whole case; loading: % of Rate per branch (nan without a Rate, or out);
    dead: bus rows without supply; collapsed: the parts lost to voltage
    collapse; lost_mw: load on the dead buses; loss_mw: line losses.
    With tap changers or banks in the case (controls.py) they act in every
    state, from where they ended in the state before; controls: their
    state (None without any)."""
    lines = lines.copy()
    lines["InService"] = _on(lines).astype(float)
    pd_mw = bus["Pd"].to_numpy(float) * base
    steps, trip, trip_pct, ctl = [], None, None, None
    act = controls.present(bus, lines)
    while True:
        if act:
            (res, flows, dead, collapsed), ctl = settled(
                bus, lines, qlim, ctl and (ctl["taps"], ctl["steps"]))
        else:
            res, flows, dead, collapsed = steady(bus, lines, qlim)
        pct = np.where(_on(lines), line_loading(flows, lines, base)["Loading (%)"], np.nan)
        steps.append(dict(trip=trip, trip_pct=trip_pct, res=res, flows=flows, loading=pct,
                          dead=np.flatnonzero(dead), collapsed=collapsed,
                          lost_mw=float(pd_mw[dead].sum()),
                          loss_mw=float(flows["Loss_P"].sum() * base), controls=ctl))
        over = np.flatnonzero(np.nan_to_num(pct) > 100 + 1e-9)
        if not len(over):
            return steps
        trip = int(over[np.argmax(pct[over])])
        trip_pct = float(pct[trip])
        lines.loc[lines.index[trip], "InService"] = 0.0
