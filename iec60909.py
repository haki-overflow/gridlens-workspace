"""Short-circuit currents to IEC 60909-0 (v3.6), on a sparse LU.

The method (say it as it is): the equivalent voltage source at the fault. Every
generator and grid connection is shorted behind its own impedance, loads, line
charging and bus shunts are left out, transformers sit on their rated ratio
(tap 1, no phase shift), and one source c * Un / sqrt(3) at the faulted bus
drives the network. No load flow is needed. All values are per unit on the
case base; kA and MVA use each bus's nominal kV.

What is in: the initial current Ik'' for a three-phase, line-to-earth (Ik1),
line-to-line (Ik2) and two-line-to-earth fault (earth current IkE2E), the peak
ip (kappa from the 20 Hz equivalent frequency, method c), the breaking current
Ib at tmin (mu per machine, the meshed-network formula) and the fault power
Sk''. Corrections: KG for generators, KT for two-winding transformers.

What is not: motors, power-station-unit factors (KS), the steady-state current
Ik, the thermal current, and for the minimum case the warmer conductors and the
smaller plant the standard asks for (only c changes). Negative sequence = positive
sequence. Phase shifts across D-Y transformers are not applied to the currents.

Optional data (a case without them uses the defaults):
  bus     Sk   MVA   grid connection (network feeder) with this fault power
          Sr   MVA   generator rating (Slack / PV bus without Sk); default: base
          Xd   pu    generator x''d on its rating; default XD
          K0   -     source Z0 / Z1; default 1; 0 = neutral not earthed
  branch  K0   -     Z0 / Z1; default 3 for a line, 1 for a transformer
          Vector     transformer vector group (YNyn, YNd, Dyn, Yy, ...);
                     default YNyn. Zero-sequence current needs an earthed star.
"""
import re

import numpy as np
import pandas as pd
import scipy.sparse as sp

from solver import _lu, _on
from topics import A_SEQ, TYPES, fault_currents

XD = 0.2                 # x''d when a generator has none (pu on its rating)
PF = 0.85                # rated power factor of every generator (for KG)
FEEDER_RX = 0.1          # R / X of a grid connection; X = 0.995 Z
FC = 0.4                 # 20 Hz / 50 Hz (24 / 60): the equivalent frequency of method c
OPEN = 1e9               # stand-in impedance for "no path" (pu)
CASES = ("max", "min")
# breaking current: mu = a + b exp(-k r) at these minimum time delays (s), r = I''kG / IrG
MU = ((0.02, 0.84, 0.26, 0.26), (0.05, 0.71, 0.51, 0.30),
      (0.10, 0.62, 0.72, 0.32), (0.25, 0.56, 0.94, 0.38))
COLUMNS = ["Bus", "Un (kV)", "c", "Ik3 (kA)", "ip (kA)", "Ib (kA)", "Sk (MVA)", "R/X", "kappa",
           "Ik1 (kA)", "Ik2 (kA)", "IkE2E (kA)", "Ik3 (pu)"]
_VECTOR = re.compile(r"(YN|Y|D)(yn|y|d)\d*")


def c_factor(kv, case="max"):
    """Voltage factor c (IEC 60909-0 table 1) per bus: above 1 kV 1.10 / 1.00,
    up to 1 kV 1.05 / 0.95 (systems with a 6 % tolerance)."""
    if case not in CASES:
        raise ValueError(f"Short circuit: the case must be one of {CASES}.")
    hv = np.asarray(kv, float) > 1.0
    return np.where(hv, 1.10, 1.05) if case == "max" else np.where(hv, 1.00, 0.95)


def mu(r, tmin):
    """Decay factor of a synchronous machine's current at tmin (IEC 60909-0
    eq. 70): 1 when its share r = I''kG / IrG is at most 2; straight line
    between the four tabulated delays."""
    r = np.asarray(r, float)
    t = [m[0] for m in MU]
    curves = [np.minimum(a + b * np.exp(-k * r), 1.0) for _, a, b, k in MU]
    j = int(np.clip(np.searchsorted(t, tmin) - 1, 0, len(t) - 2))
    w = float(np.clip((tmin - t[j]) / (t[j + 1] - t[j]), 0, 1))
    return np.where(r <= 2, 1.0, (1 - w) * curves[j] + w * curves[j + 1])


def kappa(rx):
    """Peak factor from R / X at the fault (eq. 55)."""
    return 1.02 + 0.98 * np.exp(-3 * np.asarray(rx, float))


def _col(df, name, default):
    """A numeric column with blanks and missing cells as default."""
    if name not in df:
        return np.full(len(df), float(default))
    v = pd.to_numeric(df[name], errors="coerce").to_numpy(float)
    return np.where(np.isfinite(v), v, default)


def _vector(lines):
    """Per branch (from earthed star, to earthed star, from delta, to delta)."""
    raw = lines["Vector"] if "Vector" in lines else [None] * len(lines)
    out = []
    for v in raw:
        m = _VECTOR.fullmatch(str(v).strip()) if isinstance(v, str) and v.strip() else None
        hv, lv = (m.group(1), m.group(2)) if m else ("YN", "yn")
        out.append((hv == "YN", lv == "yn", hv == "D", lv == "d"))
    return np.array(out, bool).reshape(len(lines), 4)


def check(bus, lines):
    """Problems in the short-circuit data, in plain words."""
    probs = []

    def rows(df, name, bad, what, kind):
        if name not in df:
            return
        v = pd.to_numeric(df[name], errors="coerce")
        hit = [i + 1 for i, (x, raw) in enumerate(zip(v, df[name]))
               if (pd.isna(x) and not (raw is None or (isinstance(raw, float) and np.isnan(raw))
                                       or str(raw).strip() == "")) or (pd.notna(x) and bad(x))]
        if hit:
            probs.append(f"Short circuit: {name} must be {what} ({kind} row(s) "
                         + ", ".join(map(str, hit)) + ").")
    rows(bus, "Sk", lambda x: x < 0, "0 or more MVA", "bus")
    rows(bus, "Sr", lambda x: x < 0, "0 or more MVA", "bus")
    rows(bus, "Xd", lambda x: x <= 0, "greater than 0", "bus")
    rows(bus, "K0", lambda x: x < 0, "0 or more", "bus")
    rows(lines, "K0", lambda x: x <= 0, "greater than 0", "branch")
    if "Vector" in lines:
        hit = [i + 1 for i, v in enumerate(lines["Vector"])
               if isinstance(v, str) and v.strip() and not _VECTOR.fullmatch(v.strip())]
        if hit:
            probs.append("Short circuit: Vector must be a group such as YNyn, YNd, Dyn or Yy "
                         "(branch row(s) " + ", ".join(map(str, hit)) + ").")
    return probs


class Net:
    """The short-circuit network of a case: branch and source impedances with
    the IEC corrections, and the factorised sequence matrices."""

    def __init__(self, bus, lines, base, kv):
        n = self.n = len(bus)
        self.base = float(base)
        self.kv = np.broadcast_to(np.asarray(kv, float), (n,)).copy()
        self.ib = self.base / (np.sqrt(3) * self.kv)            # kA per pu
        cmax = c_factor(self.kv, "max")
        self.notes = []
        # ---- branches
        k = self.k = np.flatnonzero(_on(lines))
        self.f = lines["From"].to_numpy(float)[k].astype(int) - 1
        self.t = lines["To"].to_numpy(float)[k].astype(int) - 1
        z = lines["R"].to_numpy(float)[k] + 1j * lines["X"].to_numpy(float)[k]
        tap, shift = _col(lines, "Tap", 1.0)[k], _col(lines, "Shift", 0.0)[k]
        kind = lines["Kind"].astype(str).to_numpy()[k] if "Kind" in lines else np.full(len(k), "")
        self.trafo = (kind == "trafo") | ((tap > 0) & (np.abs(tap - 1) > 1e-9)) | (shift != 0)
        rate = _col(lines, "Rate", 0.0)[k]
        sr = np.where(rate > 0, rate, self.base)
        # KT (eq. 12a) with the transformer's reactance on its own rating
        kt = 0.95 * cmax[self.f] / (1 + 0.6 * np.abs(z.imag) * sr / self.base)
        self.z1 = np.where(self.trafo, kt * z, z)
        if (self.trafo & (rate <= 0)).any():
            self.notes.append(f"{int((self.trafo & (rate <= 0)).sum())} transformer(s) have no Rate: "
                              "the correction KT takes the base MVA as their rating.")
        self.z0 = self.z1 * _col(lines, "K0", np.nan)[k]
        self.z0 = np.where(np.isfinite(self.z0), self.z0, self.z1 * np.where(self.trafo, 1.0, 3.0))
        vec = _vector(lines)[k]
        line = ~self.trafo
        self.through = line | (vec[:, 0] & vec[:, 1])            # zero sequence passes
        self.earth_f = self.trafo & vec[:, 0] & vec[:, 3]        # YNd: a path to earth at From
        self.earth_t = self.trafo & vec[:, 2] & vec[:, 1]        # Dyn: a path to earth at To
        # ---- sources: a grid connection where Sk > 0, else a machine on Slack / PV buses
        sk, srg, xd = _col(bus, "Sk", 0.0), _col(bus, "Sr", 0.0), _col(bus, "Xd", XD)
        gen = (bus["Type"].astype(str).to_numpy() != "PQ") & (sk <= 0)
        self.sb = np.flatnonzero((sk > 0) | gen)
        self.mach = gen[self.sb]
        if (gen & (srg <= 0)).any():
            self.notes.append(f"{int((gen & (srg <= 0)).sum())} generator(s) have no rating (Sr): "
                              "the base MVA is used.")
        self.sr = np.where(srg > 0, srg, self.base)[self.sb]
        hv = self.kv[self.sb] > 1.0
        x = xd[self.sb] * self.base / self.sr                    # x''d on the case base
        rg = np.where(hv, np.where(self.sr >= 100, 0.05, 0.07), 0.15) * x
        kg = cmax[self.sb] / (1 + xd[self.sb] * np.sqrt(1 - PF ** 2))        # eq. 18, UrG = Un
        zq = cmax[self.sb] * self.base / np.where(sk[self.sb] > 0, sk[self.sb], 1.0)
        xq = 0.995 * zq
        self.zs = np.where(self.mach, kg * (rg + 1j * x), FEEDER_RX * xq + 1j * xq)
        self.k0 = _col(bus, "K0", 1.0)[self.sb]
        # ---- matrices
        self.live = self._tied(np.ones(len(k), bool), self.sb)
        earth = np.concatenate([self.sb[self.k0 > 0], self.f[self.earth_f], self.t[self.earth_t]])
        self.earthed = self._tied(self.through, earth) & self.live
        ys = 1 / self.zs
        self.lu1 = _lu(self._ybus(1 / self.z1, np.ones(len(k), bool), self.sb, ys, self.live))
        zc = self.z1.real + 1j * FC * self.z1.imag                # the network at 20 Hz
        zsc = self.zs.real + 1j * FC * self.zs.imag
        self.luc = _lu(self._ybus(1 / zc, np.ones(len(k), bool), self.sb, 1 / zsc, self.live))
        e = self.k0 > 0
        at = np.concatenate([self.sb[e], self.f[self.earth_f], self.t[self.earth_t]])
        y0 = np.concatenate([ys[e] / self.k0[e], 1 / self.z0[self.earth_f], 1 / self.z0[self.earth_t]])
        self.lu0 = _lu(self._ybus(1 / self.z0, self.through, at, y0, self.earthed))

    def _tied(self, use, roots):
        """Buses joined to one of roots through the branches in use."""
        A = sp.coo_array((np.ones(int(use.sum())), (self.f[use], self.t[use])),
                         shape=(self.n, self.n))
        _, label = sp.csgraph.connected_components(A, directed=False)
        return np.isin(label, label[np.asarray(roots, int)])

    def _ybus(self, y, use, at, shunt, tied):
        """Sparse nodal matrix: series y on the branches in use, shunt at the
        buses at; buses that are not tied get a tiny path so it stays regular."""
        f, t, y = self.f[use], self.t[use], y[use]
        i = np.arange(self.n)
        rows = np.concatenate([f, t, f, t, at, i])
        cols = np.concatenate([f, t, t, f, at, i])
        vals = np.concatenate([y, y, -y, -y, shunt, np.where(tied, 0, 1 / OPEN)])
        return sp.coo_array((vals, (rows, cols)), shape=(self.n, self.n)).tocsc()

    def columns(self, lu, cols):
        """Columns cols of the inverse (the bus impedance matrix), n x len(cols)."""
        rhs = np.zeros((self.n, len(cols)), complex)
        rhs[np.asarray(cols, int), np.arange(len(cols))] = 1
        return lu.solve(rhs)

    def diagonal(self, lu, chunk=256):
        """Zkk of every bus, a block of columns at a time."""
        d = np.empty(self.n, complex)
        for a in range(0, self.n, chunk):
            cols = np.arange(a, min(a + chunk, self.n))
            d[cols] = self.columns(lu, cols)[cols, np.arange(len(cols))]
        return d


def _breaking(net, z_src, i1, c, tmin):
    """Ib (pu) for three-phase faults: Ik'' less each machine's decayed share
    (eq. 75). z_src: rows of Z1 at the source buses, one column per fault."""
    m = net.mach
    ig = z_src[m] * i1[None, :] / net.zs[m, None]                # each machine's current
    r = np.abs(ig) * net.base / net.sr[m, None]
    drop = 1j * net.zs[m, None].imag * ig / c[None, :]            # its internal voltage drop
    return np.abs(i1 - (drop * (1 - mu(r, tmin)) * ig).sum(axis=0))


def table(bus, lines, base, kv, case="max", tmin=0.1):
    """Short-circuit currents at every bus: (DataFrame with COLUMNS, notes).
    A bus with no source behind it has 0 everywhere; without an earthed
    neutral in reach the earth-fault currents are 0."""
    net = Net(bus, lines, base, kv)
    c = c_factor(net.kv, case)
    z1, zc, z0 = (net.diagonal(lu) for lu in (net.lu1, net.luc, net.lu0))
    i3 = np.where(net.live, c / z1, 0)
    rx = np.where(zc.imag != 0, zc.real / np.where(zc.imag != 0, zc.imag, 1) * FC, np.inf)
    kap = kappa(rx)
    z_src = net.columns(net.lu1, net.sb).T                       # Z is symmetric
    ib = _breaking(net, z_src, i3, c, tmin) if net.mach.any() else np.abs(i3)
    i1 = np.where(net.earthed, 3 * c / np.abs(2 * z1 + z0), 0)
    ie = np.where(net.earthed, 3 * c / np.abs(z1 + 2 * z0), 0)
    out = pd.DataFrame({
        "Bus": np.arange(1, net.n + 1), "Un (kV)": net.kv, "c": c,
        "Ik3 (kA)": np.abs(i3) * net.ib, "ip (kA)": kap * np.sqrt(2) * np.abs(i3) * net.ib,
        "Ib (kA)": np.where(net.live, ib, 0) * net.ib, "Sk (MVA)": np.abs(i3) * net.base,
        "R/X": rx, "kappa": kap, "Ik1 (kA)": i1 * net.ib,
        "Ik2 (kA)": np.sqrt(3) / 2 * np.abs(i3) * net.ib, "IkE2E (kA)": ie * net.ib,
        "Ik3 (pu)": np.abs(i3)})
    dark = int((~net.live).sum())
    notes = list(net.notes)
    if dark:
        notes.append(f"{dark} bus(es) have no generator or grid connection behind them: "
                     "no fault current there.")
    return out[COLUMNS], notes


def fault(bus, lines, base, kv, at, kind="3-phase", case="max", tmin=0.1):
    """One fault of type kind (topics.TYPES) at bus at (1-based): what flows
    where. Returns a dict: the currents at the fault (kA), the voltage every
    bus keeps (share of the voltage before the fault, per phase), the largest
    phase current at each end of every branch (kA) with its direction, and
    what each source feeds in."""
    if kind not in TYPES:
        raise ValueError(f"Short circuit: the fault type must be one of {TYPES}.")
    net = Net(bus, lines, base, kv)
    if not 1 <= at <= net.n:
        raise ValueError(f"Short circuit: there is no bus {at}.")
    i = at - 1
    c = float(c_factor(net.kv, case)[i])
    z1, zc, z0 = (net.columns(lu, [i])[:, 0] for lu in (net.lu1, net.luc, net.lu0))
    live = bool(net.live[i]) and (kind in ("3-phase", "LL") or bool(net.earthed[i]))
    I0, I1, I2 = fault_currents(kind, z0[i], z1[i], z1[i], c, 0j) if live else (0j, 0j, 0j)
    if kind == "DLG" and not net.earthed[i] and net.live[i]:       # no earth path: a line-to-line fault
        I0, I1, I2 = fault_currents("LL", z0[i], z1[i], z1[i], c, 0j)
    rx = zc[i].real / zc[i].imag * FC if zc[i].imag else np.inf
    kap = float(kappa(rx))
    Iabc = A_SEQ @ np.array([I0, I1, I2])
    ik = float(np.abs(Iabc).max())
    # voltages: the equivalent source alone, plus c everywhere (the state before the fault)
    V = np.vstack([-z0 * I0, c - z1 * I1, -z1 * I2])              # 3 x n, sequence
    Vabc = np.abs(A_SEQ @ V) / c * net.live
    # branch currents at each end, From -> To
    d1, d2 = (V[1][net.f] - V[1][net.t]) / net.z1, (V[2][net.f] - V[2][net.t]) / net.z1
    d0 = np.where(net.through, (V[0][net.f] - V[0][net.t]) / net.z0, 0)
    f0 = d0 + np.where(net.earth_f, V[0][net.f] / net.z0, 0)
    t0 = d0 - np.where(net.earth_t, V[0][net.t] / net.z0, 0)
    i_f = np.abs(A_SEQ @ np.vstack([f0, d1, d2])).max(axis=0)
    i_t = np.abs(A_SEQ @ np.vstack([t0, d1, d2])).max(axis=0)
    toward = np.where(np.abs(V[1][net.f]) >= np.abs(V[1][net.t]), 1, -1)
    branches = pd.DataFrame({"From": 0, "To": 0, "I from (kA)": 0.0, "I to (kA)": 0.0, "Dir": 0},
                            index=range(len(lines)))
    branches["From"] = lines["From"].to_numpy(float).astype(int)
    branches["To"] = lines["To"].to_numpy(float).astype(int)
    branches.loc[net.k, "I from (kA)"] = i_f * net.ib[net.f]
    branches.loc[net.k, "I to (kA)"] = i_t * net.ib[net.t]
    branches.loc[net.k, "Dir"] = np.where(np.maximum(i_f, i_t) > 1e-9, toward, 0)
    # what each source feeds in
    s = net.sb
    g0 = np.where(net.k0 > 0, -V[0][s] / (net.zs * np.where(net.k0 > 0, net.k0, 1)), 0)
    g = np.abs(A_SEQ @ np.vstack([g0, (c - V[1][s]) / net.zs, -V[2][s] / net.zs])).max(axis=0)
    sources = pd.DataFrame({"Bus": s + 1, "Kind": np.where(net.mach, "generator", "grid"),
                            "I (kA)": g * net.ib[s]})
    three = kind == "3-phase"
    ib = float(_breaking(net, z1[net.sb][:, None], np.array([I1]), np.array([c]), tmin)[0]) \
        if three and net.mach.any() else abs(I1)
    return {"bus": at, "kind": kind, "case": case, "c": c, "kv": float(net.kv[i]),
            "ik_ka": ik * net.ib[i], "ip_ka": kap * np.sqrt(2) * ik * net.ib[i],
            "ib_ka": ib * net.ib[i] if three else None,
            "sk_mva": ik * net.base if three else None,
            "ie_ka": float(abs(3 * I0)) * net.ib[i], "rx": rx, "kappa": kap,
            "phases_ka": (np.abs(Iabc) * net.ib[i]).tolist(),
            "voltages": pd.DataFrame({"Bus": np.arange(1, net.n + 1), "Va": Vabc[0], "Vb": Vabc[1],
                                      "Vc": Vabc[2]}),
            "branches": branches, "sources": sources, "notes": list(net.notes)}
