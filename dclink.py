"""HVDC links and their converters (v3.6, roadmap item 7): the AC/DC load flow.

A DC link carries a set power from one AC bus to another through two
converters. To the AC network each converter is a load (the sending end)
or an infeed (the receiving end), and a classic converter also draws
reactive power that depends on its AC voltage. So the two are solved in
turn (the sequential method): the AC load flow with the converters as
loads, the DC equations with the AC voltages it found, again until the
converter powers stop changing.

A link is a branch row with Kind = "dc" (From = the bus it takes power
from when Pdc > 0, To = the bus it feeds). It is no part of the AC network:
the buses it joins may be separate islands, each with its own Slack.
  Pdc     power taken at the sending end (per unit like Pd; MW in actual
          units); negative = the other way
  Tech    "LCC" (line-commutated, thyristors: the classic link; default) or
          "VSC" (voltage-source, transistors)
  Rate    rating of the link (MW); without one the set-point is the rating
  DcLoss  DC line loss at rated current, % of the rating (default 1)
  Qf, Qt  VSC only: reactive power fed INTO the From / To bus (default 0)

LCC (say it as it is): the textbook converter equations in per unit of the
link's rating, per end
  vd = k (a V cos(angle) - xc / 2 id)        k so that vd = 1 at a = V = id = 1
  cos(phi) = vd / (k a V),  Q = P tan(phi)   both ends DRAW reactive power
with the commutating reactance XC, V the AC voltage, a the converter
transformer's tap. The inverter keeps its extinction angle GAMMA and its tap
holds the DC voltage at 1 pu; the rectifier's tap keeps the firing angle at
ALPHA and its current control delivers the power. Taps move without steps
between TAP_MIN and TAP_MAX; at an end stop the angle (rectifier) or the DC
voltage (inverter) gives, and when the rectifier is down to ALPHA_MIN the
link carries what it still can ("limited"). No filters or capacitor banks at
the converter stations (give the buses a shunt), no harmonics, no DC faults,
no multi-terminal grids.
VSC: P as set, Q as set at each end (limited only by a check against the
rating), CONV_LOSS of the power lost in each converter plus the line loss.
"""
import numpy as np
import pandas as pd

XC = 0.15                       # commutating reactance, pu on the converter's rating
ALPHA, ALPHA_MIN, GAMMA = 15.0, 5.0, 18.0      # deg: firing angle, its least, extinction angle
TAP_MIN, TAP_MAX = 0.85, 1.15   # converter transformer tap range
CONV_LOSS = 0.01                # VSC: share of the power lost in each converter
DC_LOSS = 1.0                   # % of the rating lost in the DC line at rated current
TECHS = ("LCC", "VSC")
ROUNDS, TOL = 30, 1e-9          # AC and DC in turn: at most, and until P and Q move less (pu)


def _col(df, name, default):
    if name not in df:
        return np.full(len(df), float(default))
    v = pd.to_numeric(df[name], errors="coerce").to_numpy(float)
    return np.where(np.isfinite(v), v, default)


def is_dc(lines):
    """Per branch row: it is a DC link."""
    if "Kind" not in lines:
        return np.zeros(len(lines), bool)
    return lines["Kind"].astype(str).str.strip().str.lower().to_numpy() == "dc"


def tech(lines):
    """Per branch row: "LCC" (also when blank) or what Tech says."""
    if "Tech" not in lines:
        return np.full(len(lines), "LCC", object)
    return np.array(["LCC" if t is None or (isinstance(t, float) and np.isnan(t))
                     or not str(t).strip() else str(t).strip().upper() for t in lines["Tech"]], object)


def prepare(lines, base):
    """prep_case's step: DC links leave the AC network (InService 0, so every
    AC routine passes them by) and remember whether they run (DcOn) and their
    rating in per unit (DcRate)."""
    dc = is_dc(lines)
    if not dc.any():
        return lines
    l = lines.copy()
    on = l["InService"].to_numpy(float) != 0
    pdc, rate = np.abs(_col(l, "Pdc", 0.0)), _col(l, "Rate", 0.0)
    l["DcOn"] = np.where(dc & on, 1.0, 0.0)
    l["DcRate"] = np.where(dc, np.where(rate > 0, rate / base, pdc), 0.0)
    l["InService"] = np.where(dc, 0.0, l["InService"].to_numpy(float))
    return l


def running(lines):
    """Rows of the DC links in service (after prepare)."""
    return np.flatnonzero(_col(lines, "DcOn", 0.0) != 0)


def present(lines):
    return len(running(lines)) > 0


def ac_on(lines):
    """Per branch row: in service, a DC link that runs counted in."""
    on = _col(lines, "InService", 1.0) != 0
    return on | (_col(lines, "DcOn", 0.0) != 0) if "DcOn" in lines else on


def check(bus, lines):
    """Plain-language problems with the DC link data (after prepare)."""
    dc = is_dc(lines)
    if not dc.any():
        return []
    probs, rows = [], lambda m: ", ".join(str(k + 1) for k in np.flatnonzero(m))
    raw = pd.to_numeric(lines["Pdc"], errors="coerce") if "Pdc" in lines else None
    if raw is not None:
        given = lines["Pdc"].notna() & (lines["Pdc"].astype(str).str.strip() != "")
        bad = dc & (given & raw.isna()).to_numpy()
        if bad.any():
            probs.append(f"DC link: Pdc must be a number (branch rows {rows(bad)}).")
    bad = dc & ~np.isin(tech(lines), TECHS)
    if bad.any():
        probs.append(f"DC link: Tech must be LCC or VSC (branch rows {rows(bad)}).")
    bad = dc & (lines["From"].to_numpy() == lines["To"].to_numpy())
    if bad.any():
        probs.append(f"DC link: From and To must be two different buses (branch rows {rows(bad)}).")
    loss = _col(lines, "DcLoss", DC_LOSS)
    bad = dc & ((loss < 0) | (loss > 20))
    if bad.any():
        probs.append(f"DC link: DcLoss must be from 0 to 20 % (branch rows {rows(bad)}).")
    p, rate = np.abs(_col(lines, "Pdc", 0.0)), _col(lines, "DcRate", 0.0)
    vsc = tech(lines) == "VSC"
    q = np.maximum(np.abs(_col(lines, "Qf", 0.0)), np.abs(_col(lines, "Qt", 0.0)))
    s = np.where(vsc, np.hypot(p, q), p)
    bad = dc & (s > rate * (1 + 1e-9))
    if bad.any():
        probs.append("DC link: the set-point is above the rating (Rate); for a VSC link P and Q "
                     f"together count (branch rows {rows(bad)}).")
    return probs


def _current(p, r, a0, b0):
    """DC current that delivers p at the rectifier when the inverter's DC
    voltage is a0 - b0 id and the line drops r id: (a0 + (r - b0) id) id = p.
    Returns (id, short): short when no current gives that power."""
    c = r - b0
    if abs(c) < 1e-12:
        return p / a0, False
    disc = a0 * a0 + 4 * c * p
    if disc < 0:
        return a0 / (-2 * c), True
    return (-a0 + np.sqrt(disc)) / (2 * c), False


def lcc(p, r, vs, ve):
    """One LCC link in per unit of its rating: p = power wanted at the
    rectifier (>= 0), r = line resistance, vs / ve = AC voltage at the
    rectifier / inverter. Returns a dict: id, vd_r, vd_i, p_r, p_i, q_r, q_i
    (both drawn from the AC side), alpha, gamma (deg), tap_r, tap_i, limited
    ("" or why the link carries less than asked)."""
    ca, cmin, cg = (np.cos(np.radians(x)) for x in (ALPHA, ALPHA_MIN, GAMMA))
    kr, ki, d = 1 / (ca - XC / 2), 1 / (cg - XC / 2), XC / 2
    limited = ""
    # inverter: its tap holds vd_i = 1; at an end stop vd_i = a0 - b0 id
    a0, b0 = 1.0, 0.0
    idc, _ = _current(p, r, a0, b0)
    tap_i = (1 / ki + d * idc) / (ve * cg)
    if not TAP_MIN <= tap_i <= TAP_MAX:
        tap_i = float(np.clip(tap_i, TAP_MIN, TAP_MAX))
        a0, b0 = ki * tap_i * ve * cg, ki * d
        idc, short = _current(p, r, a0, b0)
        if short:
            limited = "the inverter's AC voltage is too low for this power"
    vd_i = a0 - b0 * idc
    vd_r = vd_i + r * idc
    # rectifier: its tap holds alpha; at an end stop alpha gives, down to ALPHA_MIN
    tap_r = float(np.clip((vd_r / kr + d * idc) / (vs * ca), TAP_MIN, TAP_MAX))
    cos_a = (vd_r / kr + d * idc) / (tap_r * vs)
    if cos_a > cmin:                      # not enough voltage: the current falls
        c0 = kr * tap_r * vs * cmin       # vd_r = c0 - kr d id
        idc = max((c0 - a0) / (kr * d - b0 + r), 0.0)
        vd_i = a0 - b0 * idc
        vd_r = vd_i + r * idc
        cos_a = cmin
        limited = "the rectifier's AC voltage is too low for this power"
        if b0 == 0:
            tap_i = float(np.clip((1 / ki + d * idc) / (ve * cg), TAP_MIN, TAP_MAX))
    p_r, p_i = vd_r * idc, vd_i * idc
    phi_r = np.arccos(min(vd_r / (kr * tap_r * vs), 1.0))
    phi_i = np.arccos(min(vd_i / (ki * tap_i * ve), 1.0))
    return dict(id=float(idc), vd_r=float(vd_r), vd_i=float(vd_i), p_r=float(p_r), p_i=float(p_i),
                q_r=float(p_r * np.tan(phi_r)), q_i=float(p_i * np.tan(phi_i)),
                alpha=float(np.degrees(np.arccos(min(cos_a, 1.0)))), gamma=GAMMA,
                tap_r=tap_r, tap_i=float(tap_i), limited=limited)


def points(lines, v=None):
    """The operating point of every running link at AC voltages v (per bus;
    None = 1 pu everywhere), in per unit on the case base. Per link a dict:
    k (branch row), tech, p_from / q_from (drawn from the From bus), p_to /
    q_to (drawn from the To bus; p_to < 0 = fed in), loss, and for an LCC
    link the converter's own numbers (lcc)."""
    out = []
    pdc, rate, loss = _col(lines, "Pdc", 0.0), _col(lines, "DcRate", 0.0), _col(lines, "DcLoss", DC_LOSS)
    qf, qt, kind = _col(lines, "Qf", 0.0), _col(lines, "Qt", 0.0), tech(lines)
    for k in running(lines):
        f, t = int(lines["From"].iloc[k]) - 1, int(lines["To"].iloc[k]) - 1
        s, e = (f, t) if pdc[k] >= 0 else (t, f)          # sending, receiving bus
        p, sr, r = abs(pdc[k]), rate[k], loss[k] / 100
        op = dict(k=int(k), tech=kind[k], send=s + 1, receive=e + 1)
        if kind[k] == "VSC":
            lost = 2 * CONV_LOSS * p + (r * p * p / sr if sr > 0 else 0.0)
            ps, pe, qs, qe = p, -(p - lost), -(qf[k] if s == f else qt[k]), -(qt[k] if s == f else qf[k])
        elif sr <= 0 or p <= 0:
            ps = pe = qs = qe = 0.0
            op["lcc"] = None
        else:
            vs, ve = (1.0, 1.0) if v is None else (float(v[s]), float(v[e]))
            c = lcc(p / sr, r, vs, ve) if vs > 0 and ve > 0 else None
            op["lcc"] = c
            ps, pe, qs, qe = (c["p_r"] * sr, -c["p_i"] * sr, c["q_r"] * sr, c["q_i"] * sr) if c \
                else (0.0, 0.0, 0.0, 0.0)
        (op["p_from"], op["q_from"], op["p_to"], op["q_to"]) = (ps, qs, pe, qe) if s == f else (pe, qe, ps, qs)
        op["loss"] = ps + pe
        out.append(op)
    return out


def fold(bus, lines, ops):
    """The bus table with every converter as a load at its bus."""
    b = bus.copy()
    pd_, qd = b["Pd"].to_numpy(float).copy(), b["Qd"].to_numpy(float).copy()
    for op in ops:
        f, t = int(lines["From"].iloc[op["k"]]) - 1, int(lines["To"].iloc[op["k"]]) - 1
        pd_[f] += op["p_from"]
        qd[f] += op["q_from"]
        pd_[t] += op["p_to"]
        qd[t] += op["q_to"]
    b["Pd"], b["Qd"] = pd_, qd
    return b


def fill(flows, ops):
    """Write each link's powers into its row of a flows table (as a branch:
    P_ij leaves the From bus, P_ji leaves the To bus)."""
    flows = flows.copy()
    for op in ops:
        flows.loc[flows.index[op["k"]], ["P_ij", "Q_ij", "P_ji", "Q_ji", "Loss_P", "Loss_Q"]] = [
            op["p_from"], op["q_from"], op["p_to"], op["q_to"], op["loss"], op["q_from"] + op["q_to"]]
    return flows


def held(bus, lines, res=None):
    """The bus table with the links as constant loads: at the voltages of a
    load flow (res), or at 1 pu. For the studies that hold them (N-1, the P-V
    curve, the cascade)."""
    if not present(lines):
        return bus
    v = None if res is None else res["V (pu)"].to_numpy(float)
    return fold(bus, lines, points(lines, v))


def _moved(a, b):
    return max((abs(x[c] - y[c]) for x, y in zip(a, b)
                for c in ("p_from", "q_from", "p_to", "q_to")), default=0.0)


def settle(bus, lines, solve):
    """The AC/DC load flow. solve(b) -> gridcore's load-flow answer (res,
    flows, ok, ...) for a bus table. Unknowns: the AC voltages x at the
    links' buses. With x assumed, the DC equations give the converter loads
    and the AC load flow gives the voltages back; the answer is where they
    agree. A few rounds of feeding the voltages straight back (enough
    whenever no converter is at a limit, where its powers do not depend on
    the voltage at all), then Newton's method on the mismatch with a
    Jacobian by differences: at a limit the straight way can swing between
    two states for ever. Returns the load-flow answer with the links' rows
    of flows filled in; ok False when it finds no such point."""
    rows = running(lines)
    ends = np.unique(np.concatenate([lines["From"].to_numpy(int)[rows], lines["To"].to_numpy(int)[rows]]) - 1)
    n = len(bus)

    def at(x):
        v = np.ones(n)
        v[ends] = x
        return points(lines, v)

    def gap(x):
        """(voltages found - voltages assumed, the AC answer, the links)."""
        ops = at(x)
        out = solve(fold(bus, lines, ops))
        if not out[2]:
            return None, out, ops
        return out[0]["V (pu)"].to_numpy(float)[ends] - x, out, ops

    x = np.ones(len(ends))
    f, out, ops = gap(x)
    for rnd in range(ROUNDS):
        if f is None:
            return out
        if np.abs(f).max() < TOL or _moved(ops, at(x + f)) < TOL:
            return (out[0], fill(out[1], ops), *out[2:])
        if rnd < 3:
            x = x + f
            f, out, ops = gap(x)
            continue
        h = 1e-5
        jac = np.empty((len(x), len(x)))
        for j in range(len(x)):
            fj = gap(x + h * (np.arange(len(x)) == j))[0]
            if fj is None:
                return (out[0], out[1], False, *out[3:])
            jac[:, j] = (fj - f) / h
        try:
            step = np.linalg.solve(jac, -f)
        except np.linalg.LinAlgError:
            step = f
        t = 1.0
        while True:                                # shorter steps until the mismatch falls
            trial = gap(np.clip(x + t * step, 0.05, 2.0))
            if trial[0] is not None and np.abs(trial[0]).max() < np.abs(f).max():
                x = np.clip(x + t * step, 0.05, 2.0)
                f, out, ops = trial
                break
            t /= 2
            if t < 1e-3:
                return (out[0], out[1], False, *out[3:])
    return (out[0], out[1], False, *out[3:])


def states(lines, res, base):
    """What each running link does at the load flow's voltages, in MW / MVAr
    for the screen: k, tech, send, receive, p_from_mw (taken at From), p_to_mw
    (delivered at To), q_from_mvar, q_to_mvar (drawn; negative = fed in),
    loss_mw and, for LCC, alpha, gamma, tap_r, tap_i, vd_r, vd_i, id, limited."""
    out = []
    for op in points(lines, res["V (pu)"].to_numpy(float)):
        row = dict(k=op["k"], tech=op["tech"], send=op["send"], receive=op["receive"],
                   p_from_mw=op["p_from"] * base, p_to_mw=-op["p_to"] * base,
                   q_from_mvar=op["q_from"] * base, q_to_mvar=op["q_to"] * base,
                   loss_mw=op["loss"] * base)
        if op.get("lcc"):
            row.update({c: op["lcc"][c] for c in ("alpha", "gamma", "tap_r", "tap_i", "vd_r", "vd_i",
                                                 "id", "limited")})
        out.append(row)
    return out
