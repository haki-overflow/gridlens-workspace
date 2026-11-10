"""Reliability of supply (v3.6): how often and how long each bus is left
without supply when a branch fails, and what a UPS / backup supply at the
bus saves.

Model (say it as it is): first-order branch outages only. Each branch in
service fails Fail times a year and takes Repair hours to put back (the
repair time is taken as exponentially distributed with that mean). For
every branch the network is solved with it out and the overload relays
act (cascade.py, worst overload first, until nothing is above its rating);
the buses dark at the end lose supply for the repair time. Two branches
out at once, generator outages, protection that fails to act, switching
to another feeder and the time a relay takes are not modelled. A bus's
load is taken at its value as entered (the peak: energy not supplied is
the upper bound).

A UPS (battery) or standby generator at a bus carries the bus's whole load
for Ups hours. An interruption reaches the load only when the repair takes
longer: with an exponential repair time of mean r that happens with
probability exp(-T / r), and the load is then out for r exp(-T / r) hours
on average (the memoryless property)."""
import numpy as np
import pandas as pd

from cascade import cascade
from solver import _on

HOURS_YEAR = 8760.0
# typical failures per year and mean repair hours per branch kind; round
# numbers from memory of the textbook test systems (Billinton's RBTS / the
# IEEE Gold Book), not a standard: give a branch its own Fail and Repair
DEFAULTS = {"line": (0.5, 8.0), "cable": (0.1, 72.0), "trafo": (0.02, 240.0)}


def kinds(lines):
    """Per branch "line", "cable" or "trafo" (any other Kind counts as a line)."""
    if "Kind" not in lines:
        return np.full(len(lines), "line", dtype=object)
    k = lines["Kind"].astype(str).str.strip().str.lower().to_numpy(object)
    return np.where(np.isin(k, ("cable", "trafo")), k, "line")


def _col(df, name, default):
    """A numeric column with blanks filled by default (per row or one value)."""
    out = np.broadcast_to(np.asarray(default, float), (len(df),)).copy()
    if name in df:
        v = pd.to_numeric(df[name], errors="coerce").to_numpy(float)
        out = np.where(np.isfinite(v), v, out)
    return out


def rates(lines):
    """(fail per year, repair hours) per branch: the Fail and Repair columns
    where given, else DEFAULTS by kind."""
    k = kinds(lines)
    return (_col(lines, "Fail", [DEFAULTS[x][0] for x in k]),
            _col(lines, "Repair", [DEFAULTS[x][1] for x in k]))


def ups(bus):
    """UPS / backup autonomy per bus in hours (0 = none)."""
    return _col(bus, "Ups", 0.0)


def check(bus, lines):
    """Problems in the reliability columns, in plain words."""
    probs = []

    def bad(df, name, ok, what, rows="bus rows"):
        if name not in df:
            return
        v = pd.to_numeric(df[name], errors="coerce")
        given = df[name].notna() & (df[name].astype(str).str.strip() != "")
        wrong = [i + 1 for i in range(len(df)) if given.iloc[i] and not ok(v.iloc[i])]
        if wrong:
            probs.append(f"Reliability: {name} must be {what} ({rows} "
                         + ", ".join(map(str, wrong)) + ").")
    bad(bus, "Ups", lambda x: x >= 0, "0 or more hours")
    bad(lines, "Fail", lambda x: x >= 0, "0 or more failures a year", "branch rows")
    bad(lines, "Repair", lambda x: x > 0, "more than 0 hours", "branch rows")
    return probs


def study(bus, lines, base=100.0, qlim=False, load=None, progress=None):
    """Every branch outage and what it costs. bus / lines: prepared tables
    (prep_case; DC links held as loads, dclink.held); load: MW per bus for
    the energy (default Pd x base); progress(done, total) after each outage.
    Returns dict: buses (DataFrame, see BUS_COLUMNS), outages (one row per
    branch that can fail, OUTAGE_COLUMNS), lost (branch row -> bus rows
    that lose supply), dark (bus rows already without supply in the case as
    given), summary (ens_mwh, load_mw, avg_hours, outages_cutting, worst_bus,
    words)."""
    n = len(bus)
    load = np.maximum(bus["Pd"].to_numpy(float) * base if load is None else load, 0.0)
    fail, rep = rates(lines)
    t_ups = ups(bus)
    first = cascade(bus, lines, base, qlim)[0]
    before = np.zeros(n, bool)
    before[first["dead"]] = True
    lines, over = _tolerate(lines, first["loading"])
    on = np.flatnonzero(_on(lines))
    out = on[fail[on] > 0]
    freq, hours, freq_u, hours_u = (np.zeros(n) for _ in range(4))
    rows, lost = [], {}
    k_kind = kinds(lines)
    for j, k in enumerate(out):
        l2 = lines.copy()
        l2.loc[l2.index[k], "InService"] = 0.0
        steps = cascade(bus, l2, base, qlim)
        dead = np.zeros(n, bool)
        dead[steps[-1]["dead"]] = True
        cut = np.flatnonzero(dead & ~before)
        lost[int(k)] = cut
        lam, r = fail[k], rep[k]
        reach = np.exp(-t_ups[cut] / r)            # share of the failures that outlast the UPS
        freq[cut] += lam
        hours[cut] += lam * r
        freq_u[cut] += lam * reach
        hours_u[cut] += lam * r * reach
        rows.append({"Branch": int(k) + 1, "From": int(lines["From"].iloc[k]),
                     "To": int(lines["To"].iloc[k]), "Kind": k_kind[k],
                     "Fail (/yr)": lam, "Repair (h)": r, "Trips": len(steps) - 1,
                     "Buses lost": ", ".join(str(i + 1) for i in cut),
                     "Lost load (MW)": float(load[cut].sum()),
                     "ENS (MWh/yr)": float((load[cut] * lam * r * reach).sum())})
        if progress:
            progress(j + 1, len(out))
    outages = pd.DataFrame(rows, columns=OUTAGE_COLUMNS)
    if len(outages):
        outages = outages.sort_values(["ENS (MWh/yr)", "Lost load (MW)"], ascending=False,
                                      kind="stable").reset_index(drop=True)
    ens = load * hours_u
    buses = pd.DataFrame({
        "Bus": np.arange(1, n + 1), "Load (MW)": load, "UPS (h)": t_ups,
        "Failures (/yr)": freq, "Without supply (h/yr)": hours,
        "Reaching load (/yr)": freq_u, "Load out (h/yr)": hours_u,
        "Availability (%)": 100.0 * (1.0 - hours_u / HOURS_YEAR),
        "ENS (MWh/yr)": ens}, columns=BUS_COLUMNS)
    buses.loc[before, ["Failures (/yr)", "Without supply (h/yr)", "Reaching load (/yr)",
                       "Load out (h/yr)", "ENS (MWh/yr)"]] = np.nan
    buses.loc[before, "Availability (%)"] = 0.0
    summary = _summary(buses, outages, before, load)
    if len(over):
        summary["words"] += (" Already above their rating in the case as given (their relays "
                             "are taken to allow that loading): branch(es) "
                             + ", ".join(str(k + 1) for k in over) + ".")
    return {"buses": buses, "outages": outages, "lost": lost, "over": over,
            "dark": np.flatnonzero(before), "summary": summary}


def _tolerate(lines, loading):
    """Branches above their Rate in the case as given would trip whatever
    fails; rate them at that loading so that only a rise trips them (as
    live mode lets an overload glow until a breaker opens). Returns (lines,
    their rows)."""
    over = np.flatnonzero(np.nan_to_num(loading) > 100 + 1e-9)
    if not len(over):
        return lines, over
    lines = lines.copy()
    rate = pd.to_numeric(lines["Rate"], errors="coerce").to_numpy(float).copy()
    rate[over] *= loading[over] / 100 * (1 + 1e-6)
    lines["Rate"] = rate
    return lines, over


BUS_COLUMNS = ["Bus", "Load (MW)", "UPS (h)", "Failures (/yr)", "Without supply (h/yr)",
               "Reaching load (/yr)", "Load out (h/yr)", "Availability (%)", "ENS (MWh/yr)"]
OUTAGE_COLUMNS = ["Branch", "From", "To", "Kind", "Fail (/yr)", "Repair (h)", "Trips",
                  "Buses lost", "Lost load (MW)", "ENS (MWh/yr)"]


def _summary(buses, outages, before, load):
    ens = float(np.nansum(buses["ENS (MWh/yr)"]))
    total = float(load[~before].sum())
    cutting = int((outages["Buses lost"] != "").sum()) if len(outages) else 0
    hours = buses["Load out (h/yr)"].to_numpy(float)
    served = np.where((load > 0) & np.isfinite(hours), hours, 0.0)
    worst = int(np.argmax(served)) + 1 if served.max(initial=0) > 0 else None   # load buses only
    avg = ens / total if total > 0 else 0.0
    if not len(outages):
        words = "No branch can fail (none in service with a failure rate above 0)."
    elif cutting == 0:
        words = (f"None of the {len(outages)} branch outages leaves a bus without supply: "
                 "every bus has a second path and nothing trips after.")
    else:
        words = (f"{cutting} of {len(outages)} branch outages leave buses without supply: "
                 f"{ens:.1f} MWh a year not supplied, {avg:.2f} h a year for the average MW "
                 "of load (at the load as entered, the peak)."
                 + (f" Bus {worst} is out longest: {hours[worst - 1]:.2f} h a year."
                    if worst else ""))
    if before.any():
        words += f" {int(before.sum())} bus(es) are without supply in the case as given."
    return {"ens_mwh": ens, "load_mw": total, "avg_hours": avg, "outages_cutting": cutting,
            "outages": int(len(outages)), "worst_bus": worst, "words": words}
