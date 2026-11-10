"""24 h day (v3.2): the load follows a daily profile, solar follows the sun.

The case as entered is the peak: every load at 100 % and no sun. A day is
two curves of 24 hourly values (00:00, 01:00, ...), read in a straight line
between the hours and joined up at midnight:
  load  the share of each bus's entered load (Pd and Qd, so the power
        factor stays), 1.0 = as entered;
  sun   the share of each bus's solar peak (the bus column Solar, per unit
        like Pd) that is produced, 1.0 = clear sky at noon.
Solar feeds in at unity power factor, as a negative load. Generators stay
at their set-points and the Slack bus covers the rest. Each moment is a
phasor load flow of its own (quasi-static): nothing is carried from one
hour to the next, so there is no storage, no ramp limit and no dispatch."""
import numpy as np
import pandas as pd

import cascade as cascade_study
import controls
import dclink
import gridcore
from solver import _on

HOURS = 24
STEP = 0.25     # h between the points of the day summary
# a working day of a mixed town feeder: night valley, morning rise, evening peak at 19:00
LOAD = (0.62, 0.58, 0.56, 0.55, 0.56, 0.60, 0.68, 0.78, 0.85, 0.88, 0.90, 0.91,
        0.90, 0.89, 0.88, 0.88, 0.90, 0.94, 0.98, 1.00, 0.97, 0.90, 0.80, 0.70)
# clear sky, sunrise 06:00, sunset 18:00: sin(pi (h - 6) / 12)
SUN = (0, 0, 0, 0, 0, 0, 0, 0.26, 0.50, 0.71, 0.87, 0.97,
       1.00, 0.97, 0.87, 0.71, 0.50, 0.26, 0, 0, 0, 0, 0, 0)


def profile(day=None):
    """(load, sun) as arrays of 24 from {"load": [...], "sun": [...]}; a
    missing curve is the default one. ValueError says what is wrong."""
    out = []
    for key, default in (("load", LOAD), ("sun", SUN)):
        given = (day or {}).get(key)
        try:
            a = np.array(default if given is None else given, float)
        except (TypeError, ValueError):
            raise ValueError(f"Day profile: {key} must be 24 numbers.") from None
        if a.shape != (HOURS,) or not np.isfinite(a).all():
            raise ValueError(f"Day profile: {key} needs 24 hourly numbers (00:00 to 23:00).")
        if (a < 0).any():
            raise ValueError(f"Day profile: {key} must not be negative.")
        out.append(a)
    return tuple(out)


def share(curve, hour):
    """The curve's value at hour (0 to 24, fractions between the hours)."""
    h = float(hour) % HOURS
    i = int(h)
    return float(curve[i] + (curve[(i + 1) % HOURS] - curve[i]) * (h - i))


def solar(bus):
    """Solar peak per bus (per unit, 0 where none is given)."""
    if "Solar" not in bus:
        return np.zeros(len(bus))
    return pd.to_numeric(bus["Solar"], errors="coerce").fillna(0).clip(lower=0).to_numpy(float)


def at_hour(bus, hour, load=LOAD, sun=SUN):
    """The bus table at that hour: Pd and Qd times the load share, less the
    solar produced (Pd goes negative where solar exceeds the load)."""
    b = bus.copy()
    k = share(load, hour)
    b["Pd"] = b["Pd"].to_numpy(float) * k - solar(bus) * share(sun, hour)
    b["Qd"] = b["Qd"].to_numpy(float) * k
    return b


def state(bus, lines, base, method="Newton-Raphson", tol=1e-8, qlim=False, init="flat",
          fallback=True):
    """What the diagram shows for these tables: the load flow (as
    gridcore.loadflow), or with a breaker open the end of the cascade
    (cascade.py); tap changers and banks act in either (controls.py).
    (res, flows, loading %, dead bus rows, relay trips, ok)."""
    if dclink.ac_on(lines).all():
        def solve(b, l):
            out = gridcore.loadflow(b, l, method, tol, qlim, init, fallback)
            return (out[0]["V (pu)"].to_numpy(float) if out[2] else None), out
        res, flows, ok, *_ = controls.settle(bus, lines, solve)[2] \
            if controls.present(bus, lines) else solve(bus, lines)[1]
        pct = gridcore.line_loading(flows, lines, base)["Loading (%)"].to_numpy(float)
        return res, flows, pct, np.zeros(0, int), 0, bool(ok)
    steps = cascade_study.cascade(bus, lines, base, qlim)
    last = steps[-1]
    return last["res"], last["flows"], last["loading"], last["dead"], len(steps) - 1, True


def slack_mw(bus, res, dead=(), base=100.0):
    """What the Slack buses still supplied generate (MW): their injection
    plus their own load. bus: the table of that moment (at_hour)."""
    on = (bus["Type"] == "Slack").to_numpy().copy()
    on[np.asarray(dead, int)] = False
    return float((res["P_inj"].to_numpy(float) + bus["Pd"].to_numpy(float))[on].sum() * base)


def totals(bus, hour, load=LOAD, sun=SUN, base=100.0):
    """(load_mw, solar_mw) at that hour: the demand and the solar produced."""
    return (float(bus["Pd"].to_numpy(float).sum() * share(load, hour) * base),
            float(solar(bus).sum() * share(sun, hour) * base))


COLUMNS = ("hour", "load_mw", "solar_mw", "slack_mw", "loss_mw", "vmin", "vmax", "max_loading",
           "over", "low", "high", "dead", "lost_mw", "trips", "ok")


def day(bus, lines, base=100.0, vmin=0.95, vmax=1.10, load=LOAD, sun=SUN, step=STEP, **solver):
    """The whole day, one row every step hours from 00:00 to 24:00:
    load_mw (demand), solar_mw (produced), slack_mw (what the Slack buses
    generate), loss_mw, vmin / vmax (lowest and highest bus voltage, pu),
    max_loading (% of Rate, nan without ratings), over (branches above
    100 %), low / high (buses outside the limits), dead (buses without
    supply), lost_mw (their load), trips (relay trips, with a breaker open),
    ok (the load flow converged). solver: state's keyword arguments."""
    rows = []
    for hour in np.arange(0, HOURS + step / 2, step):
        b = at_hour(bus, hour, load, sun)
        row = dict.fromkeys(COLUMNS, np.nan)
        load_mw, solar_mw = totals(bus, hour, load, sun, base)
        row.update(hour=float(hour), load_mw=load_mw, solar_mw=solar_mw, ok=False)
        try:
            res, flows, pct, dead, trips, ok = state(b, lines, base, **solver)
        except (ArithmeticError, ValueError, np.linalg.LinAlgError, RuntimeError):
            ok = False
        if ok:
            on = np.ones(len(b), bool)
            on[dead] = False
            v = res["V (pu)"].to_numpy(float)[on]
            net = b["Pd"].to_numpy(float)
            row.update(
                ok=True, trips=trips, dead=len(dead), lost_mw=float(net[~on].sum() * base),
                slack_mw=slack_mw(b, res, dead, base),
                loss_mw=float(flows["Loss_P"].sum() * base),
                vmin=float(v.min()) if len(v) else np.nan, vmax=float(v.max()) if len(v) else np.nan,
                max_loading=float(np.nanmax(pct)) if np.isfinite(pct).any() else np.nan,
                over=int((np.nan_to_num(pct) > 100 + 1e-9).sum()),
                low=int((v < vmin - 1e-9).sum()), high=int((v > vmax + 1e-9).sum()))
        rows.append(row)
    return pd.DataFrame(rows, columns=list(COLUMNS))
