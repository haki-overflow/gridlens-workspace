"""Induction motor starting (v3.6, roadmap item 5): the voltage dip.

An induction motor started direct on line draws its locked-rotor current,
about six times its rated current at a power factor near 0.3, until it has
run up to speed a few seconds later. The network sees it as a fixed
impedance at its bus, and the voltage dips at that bus and around it. Here
a start is three load flows:
  before    the case as entered, the motor off
  starting  the motor as its locked-rotor impedance; tap changers and
            switched banks held where they were before (they take tens of
            seconds to act, the start is over in a few)
  running   the motor running at its rated output (the controls act again)
Model (say it as it is): load flows at three moments, not the run-up in
time: no inertia, no acceleration time, no torque-speed curve. Generators
hold their voltage as in any load flow.

Data (optional bus columns; the load flow, Run and the short circuit ignore
them, so a motor that is already running belongs in Pd as usual):
  Motor    rated output of the motor at the bus (per unit like Pd; MW in
           actual units)
  Starter  "DOL" (direct on line, the default), "Star-delta" or
           "Autotransformer" (65 % tap)
Fixed constants: efficiency EFF and power factor PF at rated load, the
locked-rotor current ILR times the rated current at power factor PF_START,
locked-rotor torque TLR times the rated torque (all at full voltage). A
starter cuts the line current at a given voltage and the starting torque by
the same share (STARTERS): star-delta to a third, a 65 % autotransformer to
0.65^2.
What is checked: the motor's own bus must keep V_MOTOR (0.80 pu) while it
starts, the usual rule for a motor to break away and run up, and no other
bus may dip more than DIP_MAX (10 %), where lights flicker and contactors
start to drop out."""
import numpy as np
import pandas as pd

EFF, PF = 0.95, 0.88            # at rated load
ILR, PF_START = 6.0, 0.30       # locked-rotor current (times rated) and its power factor
TLR = 1.5                       # locked-rotor torque, times rated torque, at full voltage
STARTERS = {"DOL": 1.0, "Star-delta": 1 / 3, "Autotransformer": 0.65 ** 2}
V_MOTOR = 0.80                  # pu, the least the motor's bus may keep while it starts
DIP_MAX = 10.0                  # %, the most any other bus may dip
STAGES = ("before", "starting", "running")


def size(bus):
    """Per bus: the motor's rated output (pu), 0 where none."""
    if "Motor" not in bus:
        return np.zeros(len(bus))
    return pd.to_numeric(bus["Motor"], errors="coerce").fillna(0).to_numpy(float)


def starter(bus, i):
    """The starter of the motor at bus row i (0-based); DOL when not given."""
    if "Starter" not in bus:
        return "DOL"
    s = bus["Starter"].iloc[i]
    return "DOL" if s is None or (isinstance(s, float) and np.isnan(s)) or str(s).strip() == "" \
        else str(s).strip()


def check(bus):
    """Plain-language problems with the motor data (empty when fine)."""
    probs = []
    if "Motor" in bus:
        raw = pd.to_numeric(bus["Motor"], errors="coerce")
        given = bus["Motor"].notna() & (bus["Motor"].astype(str).str.strip() != "")
        bad = [i + 1 for i in np.flatnonzero((given & raw.isna()) | (raw < 0))]
        if bad:
            probs.append("Motor starting: the motor size must be a number of 0 or more "
                         "(bus rows " + ", ".join(map(str, bad)) + ").")
    m = size(bus)
    if "Starter" in bus:
        bad = [i + 1 for i in np.flatnonzero(m > 0) if starter(bus, i) not in STARTERS]
        if bad:
            probs.append("Motor starting: the starter must be " + ", ".join(STARTERS)
                         + " (bus rows " + ", ".join(map(str, bad)) + ").")
    return probs


def rated_mva(p):
    """Apparent power drawn at rated output p (same unit as p)."""
    return p / (EFF * PF)


def running(bus, i):
    """The bus table with the motor at row i running at rated output."""
    b = bus.copy()
    p = size(bus)[i] / EFF
    b["Pd"] = pd.to_numeric(b["Pd"]).astype(float)
    b["Qd"] = pd.to_numeric(b["Qd"]).astype(float)
    b.loc[b.index[i], "Pd"] += p
    b.loc[b.index[i], "Qd"] += p * np.tan(np.arccos(PF))
    return b


def locked(bus, i):
    """The motor at row i at standstill, as an admittance (pu): what it
    draws at 1 pu voltage, through its starter."""
    s = STARTERS[starter(bus, i)] * ILR * rated_mva(size(bus)[i])
    return s * PF_START - 1j * s * np.sin(np.arccos(PF_START))


def starting(bus, i):
    """The bus table with the motor at row i at standstill: its locked-rotor
    admittance added to the bus shunt (Gs, Bs)."""
    b = bus.copy()
    y = locked(bus, i)
    for c, add in (("Gs", y.real), ("Bs", y.imag)):
        b[c] = (pd.to_numeric(b[c]).fillna(0).astype(float) if c in b else 0.0)
        b.loc[b.index[i], c] += add
    return b


def start(bus, lines, i, solve, settle=None):
    """The three load flows of a start of the motor at bus row i. solve(b,
    l) -> (v, out) as controls.settle wants it (v None when it did not
    converge). settle: controls.settle when the case has tap changers or
    banks, else None. Returns (stages, states): stages = three (v, out),
    before / starting / running; states = the controls state on each stage
    (None without settle). Starting is solved with the controls held where
    before left them; running lets them act again from there. With settle,
    out must be what solve's out is for controls.settle and v is read back
    with voltages(out)."""
    if settle is None:
        return [solve(bus, lines), solve(starting(bus, i), lines),
                solve(running(bus, i), lines)], None
    b0, l0, out0, st0 = settle(bus, lines, solve)
    during = solve(starting(b0, i), l0)
    _, _, out2, st2 = settle(running(bus, i), lines, solve, start=(st0["taps"], st0["steps"]))
    return [(voltages(out0), out0), during, (voltages(out2), out2)], [st0, st0, st2]


def voltages(out):
    """Bus voltages from a gridcore.loadflow answer, None when it failed."""
    return out[0]["V (pu)"].to_numpy(float) if out is not None and out[2] else None


def summary(bus, i, v, kv, base):
    """What a start means, from the bus voltages of the three stages (v:
    before, starting, running; an entry None when that load flow failed).
    kv: base kV per bus. Returns dict(dip: % per bus (NaN where unknown),
    motor..., verdict: "ok" / "deep" / "fails", words)."""
    v0, v1, v2 = v
    p = size(bus)[i]
    kind = starter(bus, i)
    share = STARTERS[kind]
    y = abs(locked(bus, i))
    ir = rated_mva(p) * base / (np.sqrt(3) * kv[i])     # rated current, kA
    out = dict(bus=i + 1, starter=kind, share=share, motor_mw=p * base,
               rated_ka=float(ir), start_mva_full=float(y * base),
               v_before=None, v_starting=None, v_running=None, start_ka=None,
               start_mva=None, torque=None, dip=[None] * len(bus), worst=None, worst_dip=None)
    for key, vv in (("v_before", v0), ("v_starting", v1), ("v_running", v2)):
        if vv is not None:
            out[key] = float(vv[i])
    if v1 is None or v0 is None:
        out["verdict"] = "fails"
        out["words"] = ("The network cannot supply the starting current: the load flow has no "
                        "solution with the motor at standstill (voltage collapse). The motor "
                        "would not start; try a starter or a stronger supply.")
        return out
    vm = float(v1[i])
    out["start_ka"] = float(y * vm * base / (np.sqrt(3) * kv[i]))
    out["start_mva"] = float(y * vm ** 2 * base)
    out["torque"] = float(100 * share * vm ** 2 * TLR)  # % of rated torque
    dip = np.where(v0 > 0, 100 * (1 - v1 / np.where(v0 > 0, v0, 1)), np.nan)
    out["dip"] = [None if not np.isfinite(d) else float(d) for d in dip]
    others = np.delete(np.arange(len(bus)), i)
    if len(others):
        j = others[np.nanargmax(np.where(np.isfinite(dip[others]), dip[others], -np.inf))]
        out["worst"], out["worst_dip"] = int(j) + 1, float(dip[j])
    deep = []
    if vm < V_MOTOR:
        deep.append(f"bus {i + 1} keeps only {vm:.3f} pu (the motor needs {V_MOTOR:.2f} pu "
                    "to break away and run up)")
    far = [int(j) + 1 for j in others if np.isfinite(dip[j]) and dip[j] > DIP_MAX]
    if far:
        deep.append(f"bus{'es' if len(far) > 1 else ''} {', '.join(map(str, far[:6]))}"
                    f"{', ...' if len(far) > 6 else ''} dip more than {DIP_MAX:.0f} %")
    out["verdict"] = "deep" if deep else "ok"
    torque = f"starting torque {out['torque']:.0f} % of rated"
    out["words"] = ("Too deep: " + "; ".join(deep) + f" ({torque})." if deep else
                    f"Starts: bus {i + 1} keeps {vm:.3f} pu, {torque}; no other bus dips more "
                    f"than {DIP_MAX:.0f} %.")
    if v2 is None:
        out["words"] += " Running, the load flow has no solution."
    return out
