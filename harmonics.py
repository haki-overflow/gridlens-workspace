"""Harmonics from converter loads (v3.6, roadmap item 6): voltage distortion.

A converter (rectifier, drive, magnet power supply) draws a current that is
not a sine wave. Besides the 50 / 60 Hz part it holds harmonics: currents at
5, 7, 11, 13 ... times that frequency. They flow into the network, and the
voltage at every bus gets a share of each of them: it is distorted. A
capacitor bank and the supply's reactance can resonate near one of those
orders and make it far worse.

The method (say it as it is): harmonic penetration, one frequency at a time.
  1. the load flow gives every bus's voltage and each converter's 50 / 60 Hz
     current
  2. the converter feeds in a known current I1 / h at each of its orders h
     (the ideal converter: 6-pulse h = 5, 7, 11, 13 ..., 12-pulse h = 11, 13,
     23, 25 ..., up to H_MAX), its angle h times that of its 50 / 60 Hz
     current, so several converters add as phasors
  3. the network at h times the frequency: lines and transformers R + jhX
     with charging hB, capacitors hB and reactors B / h, the rest of every
     load as a resistance beside a reactance (P and Q / h at the voltage it
     has), each generator behind its x''d and each grid connection behind
     its fault level (the Sk, Sr, Xd columns of the short circuit)
  4. Y(h) V(h) = I(h), one sparse LU per order
It is not a time simulation and not an iteration: the converter's current
does not react to the distortion. Not in: skin effect and long-line
corrections (R stays the same at every order), the commutation overlap that
makes real converters a little better than 1 / h, triplen and even orders,
interharmonics, unbalance, filters.

Data (optional bus columns; the load flow ignores them):
  Conv   how much of the bus's load (Pd) is drawn through a converter (per
         unit like Pd; MW in actual units). It is part of Pd, not extra.
  Pulse  6 (default) or 12
What is checked: IEEE 519 voltage limits by nominal voltage, for each
single order and for the total harmonic distortion (THD)."""
import numpy as np
import pandas as pd
import scipy.sparse as sp

from iec60909 import FEEDER_RX, XD, _col
from solver import _lu, _on

H_MAX = 49                      # the highest order looked at
PULSES = (6, 12)
SOURCE_RX = 0.1                 # R / X of a generator at 50 / 60 Hz (grid: FEEDER_RX)
# IEEE 519 voltage distortion limits: (up to kV, one order %, THD %)
LIMITS = ((1.0, 5.0, 8.0), (69.0, 3.0, 5.0), (161.0, 1.5, 2.5), (np.inf, 1.0, 1.5))
SCAN_TOP, SCAN_STEP = 50.0, 0.1


def size(bus):
    """Per bus: the converter load (pu), 0 where none."""
    if "Conv" not in bus:
        return np.zeros(len(bus))
    return pd.to_numeric(bus["Conv"], errors="coerce").fillna(0).to_numpy(float)


def pulse(bus):
    """Per bus: the converter's pulse number; 6 when not given."""
    p = _col(bus, "Pulse", 6)
    return np.where(p > 0, p, 6).astype(int)


def orders(p):
    """The orders an ideal p-pulse converter feeds in: p k -+ 1 up to H_MAX."""
    return [h for k in range(1, H_MAX) for h in (p * k - 1, p * k + 1) if h <= H_MAX]


def limits(kv):
    """IEEE 519 voltage limits per bus: (one order %, THD %)."""
    kv = np.asarray(kv, float)
    j = np.searchsorted([row[0] for row in LIMITS], kv)
    return (np.array([LIMITS[i][1] for i in j]), np.array([LIMITS[i][2] for i in j]))


def check(bus):
    """Plain-language problems with the converter data (empty when fine)."""
    probs = []
    if "Conv" not in bus:
        return probs
    raw = pd.to_numeric(bus["Conv"], errors="coerce")
    given = bus["Conv"].notna() & (bus["Conv"].astype(str).str.strip() != "")
    bad = [i + 1 for i in np.flatnonzero((given & raw.isna()) | (raw < 0))]
    if bad:
        probs.append("Harmonics: the converter load must be a number of 0 or more "
                     "(bus rows " + ", ".join(map(str, bad)) + ").")
    c = size(bus)
    pd_ = pd.to_numeric(bus["Pd"], errors="coerce").fillna(0).to_numpy(float)
    bad = [i + 1 for i in np.flatnonzero((c > 0) & (c > pd_ + 1e-9))]
    if bad:
        probs.append("Harmonics: the converter load is part of the bus's load, so it cannot "
                     "be more than Pd (bus rows " + ", ".join(map(str, bad)) + ").")
    bad = [i + 1 for i in np.flatnonzero((c > 0) & ~np.isin(pulse(bus), PULSES))]
    if bad:
        probs.append("Harmonics: Pulse must be 6 or 12 (bus rows "
                     + ", ".join(map(str, bad)) + ").")
    return probs


class Net:
    """The network of a solved case at any multiple of the frequency."""

    def __init__(self, bus, lines, res, base):
        n = self.n = len(bus)
        self.v = res["V (pu)"].to_numpy(float) * np.exp(
            1j * np.radians(res["Angle (deg)"].to_numpy(float)))
        vm2 = np.abs(self.v) ** 2
        # ---- branches in service
        k = self.k = np.flatnonzero(_on(lines))
        self.m = len(lines)
        self.f = lines["From"].to_numpy(float)[k].astype(int) - 1
        self.t = lines["To"].to_numpy(float)[k].astype(int) - 1
        self.r, self.x = lines["R"].to_numpy(float)[k], lines["X"].to_numpy(float)[k]
        self.b = _col(lines, "B", 0.0)[k]
        a = _col(lines, "Tap", 1.0)[k]
        self.a = np.where(a > 0, a, 1.0)
        self.shift = np.radians(_col(lines, "Shift", 0.0)[k])
        # ---- what hangs on each bus
        self.gs, self.bs = _col(bus, "Gs", 0.0), _col(bus, "Bs", 0.0)
        pd_, qd = _col(bus, "Pd", 0.0), _col(bus, "Qd", 0.0)
        self.conv = size(bus)
        self.pulse = pulse(bus)
        part = np.where(pd_ > 0, np.clip(self.conv / np.where(pd_ > 0, pd_, 1), 0, 1), 0.0)
        ok = vm2 > 0
        self.p = np.where(ok, np.maximum(pd_, 0) * (1 - part) / np.where(ok, vm2, 1), 0.0)
        self.q = np.where(ok, qd * (1 - part) / np.where(ok, vm2, 1), 0.0)
        # each converter's 50 / 60 Hz current: its share of the bus's load current
        self.i1 = np.where(ok, part * np.conj((pd_ + 1j * qd) / np.where(ok, self.v, 1)), 0)
        # ---- sources: a grid connection where Sk > 0, else a machine on Slack / PV buses
        sk, sr, xd = _col(bus, "Sk", 0.0), _col(bus, "Sr", 0.0), _col(bus, "Xd", XD)
        gen = (bus["Type"].astype(str).to_numpy() != "PQ") & (sk <= 0)
        self.sb = np.flatnonzero((sk > 0) | gen)
        xg = (xd * base / np.where(sr > 0, sr, base))[self.sb]
        xq = 0.995 * base / np.where(sk > 0, sk, 1.0)[self.sb]
        self.xs = np.where(gen[self.sb], xg, xq)
        self.rs = np.where(gen[self.sb], SOURCE_RX, FEEDER_RX) * self.xs

    def branches(self, h, seq=1):
        """(yff, ytt, yft, ytf) of the branches in service at order h. seq -1:
        a negative-sequence order, where a phase shifter turns the other way."""
        y = 1 / (self.r + 1j * np.where(self.x >= 0, h * self.x, self.x / h))
        c = 0.5j * h * self.b
        t = self.a * np.exp(1j * seq * self.shift)
        return (y + c) / self.a ** 2, y + c, -y / np.conj(t), -y / t

    def ybus(self, h, seq=1):
        """The sparse nodal matrix at order h."""
        yff, ytt, yft, ytf = self.branches(h, seq)
        f, t, i = self.f, self.t, np.arange(self.n)
        shunt = self.gs + 1j * np.where(self.bs > 0, h * self.bs, self.bs / h) \
            + self.p - 1j * np.where(self.q >= 0, self.q / h, self.q * h)
        rows = np.concatenate([f, t, f, t, i, self.sb])
        cols = np.concatenate([f, t, t, f, i, self.sb])
        vals = np.concatenate([yff, ytt, yft, ytf, shunt, 1 / (self.rs + 1j * h * self.xs)])
        return sp.coo_array((vals, (rows, cols)), shape=(self.n, self.n)).tocsc()

    def injected(self, h):
        """The current the converters feed into each bus at order h (pu)."""
        k = int(round(h / 6))
        has = (self.conv > 0) & np.array([h in orders(p) if p in PULSES else False
                                          for p in self.pulse])
        mag, ang = np.abs(self.i1), np.angle(self.i1)
        return np.where(has, -(-1) ** k * mag / h * np.exp(1j * h * ang), 0)

    def solve(self, h):
        """Bus voltages at order h (pu, complex) and the current into each
        branch in service at its From end."""
        seq = 1 if h % 6 == 1 else -1
        vh = _lu(self.ybus(h, seq)).solve(self.injected(h))
        yff, _, yft, _ = self.branches(h, seq)
        return vh, yff * vh[self.f] + yft * vh[self.t]


def _amps(net, base, kv):
    """A per pu of branch current, at each in-service branch's From bus."""
    return 1000 * base / (np.sqrt(3) * np.asarray(kv, float)[net.f])


def study(bus, lines, res, base, kv):
    """The harmonic voltages and currents of a solved case. res: the load
    flow's bus table; kv: nominal kV per bus. Returns a dict: orders, vh (bus
    x order, % of the bus's own 50 / 60 Hz voltage), thd (% per bus), the
    IEEE 519 limits per bus (limit_one, limit_thd) and ok, per branch (every
    row of lines, 0 when out of service) ih (A at the From end, branch x
    order), i_rms (A, all orders), i1 (A at 50 / 60 Hz), dir_h and dir (1 =
    the harmonic power flows From to To, -1 the other way, 0 none),
    converters and summary (verdict "none" / "ok" / "over", words)."""
    net = Net(bus, lines, res, base)
    n, m = net.n, net.m
    hs = sorted({h for i in np.flatnonzero(net.conv > 0) if net.pulse[i] in PULSES
                 for h in orders(net.pulse[i])})
    v1 = np.abs(net.v)
    vh = np.zeros((n, len(hs)))
    ih, ph = np.zeros((m, len(hs))), np.zeros((m, len(hs)))
    amp = _amps(net, base, kv)
    for j, h in enumerate(hs):
        v, i = net.solve(h)
        vh[:, j] = 100 * np.abs(v) / np.where(v1 > 0, v1, 1)
        ih[net.k, j] = np.abs(i) * amp
        ph[net.k, j] = (v[net.f] * np.conj(i)).real
    thd = np.sqrt((vh ** 2).sum(axis=1))
    one, tot = limits(kv)
    top = vh.argmax(axis=1) if hs else np.zeros(n, int)
    worst_vh = vh[np.arange(n), top] if hs else np.zeros(n)
    ok = (thd <= tot) & (worst_vh <= one)
    i1 = np.zeros(m)
    yff, _, yft, _ = net.branches(1)
    i1[net.k] = np.abs(yff * net.v[net.f] + yft * net.v[net.t]) * amp
    i_rms = np.sqrt((ih ** 2).sum(axis=1))
    quiet = i_rms < 1e-6 * max(i_rms.max(initial=0), 1e-12)

    def way(p, i, off):
        return np.where(off | (i <= 0), 0, np.where(p >= 0, 1, -1)).astype(int)
    conv = [dict(bus=int(i) + 1, mw=float(net.conv[i] * base), pulse=int(net.pulse[i]),
                 i1_a=float(abs(net.i1[i]) * 1000 * base / (np.sqrt(3) * kv[i])),
                 thd_i=float(100 * np.sqrt(sum(1 / h ** 2 for h in orders(net.pulse[i])))))
            for i in np.flatnonzero(net.conv > 0)]
    return dict(orders=hs, vh=vh, thd=thd, limit_one=one, limit_thd=tot, ok=ok,
                worst_h=[int(hs[j]) if hs else None for j in top], worst_vh=worst_vh,
                ih=ih, i_rms=i_rms, i1=i1, dir_h=way(ph, ih, quiet[:, None]),
                dir=way(ph.sum(axis=1), i_rms, quiet), converters=conv,
                summary=_summary(hs, thd, tot, one, worst_vh, top, ok))


def _summary(hs, thd, tot, one, worst_vh, top, ok):
    """The verdict of a study in plain words."""
    if not hs:
        return dict(verdict="none", worst_bus=None, worst_thd=None, limit=None, over=[],
                    words="No converter loads, so no harmonics. Put one on a bus with a load: "
                          "the Converter tool (H) or the Conv column.")
    w = int(np.argmax(thd / tot))
    over = [int(i) + 1 for i in np.flatnonzero(~ok)]
    main = f"mostly the {_nth(hs[top[w]])} ({worst_vh[w]:.1f} %)"
    if over:
        words = (f"Over the limit at {len(over)} bus{'es' if len(over) > 1 else ''}: worst is "
                 f"bus {w + 1} with THD {thd[w]:.1f} % (limit {tot[w]:g} %), {main}.")
    else:
        words = (f"Within IEEE 519: the most distorted is bus {w + 1} with THD {thd[w]:.1f} % "
                 f"(limit {tot[w]:g} %), {main}; no single order above its limit.")
    return dict(verdict="over" if over else "ok", worst_bus=w + 1, worst_thd=float(thd[w]),
                limit=float(tot[w]), over=over, words=words)


def _nth(h):
    """5 -> "5th", 11 -> "11th", 23 -> "23rd"."""
    h = int(h)
    end = "th" if 10 <= h % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(h % 10, "th")
    return f"{h}{end}"


def scan(bus, lines, res, base, kv, at, top=SCAN_TOP, step=SCAN_STEP):
    """Frequency scan at bus row at (0-based): the impedance the network
    shows to a current fed in there, order 1 to top. A peak is a parallel
    resonance: a harmonic current near that order makes a large voltage.
    Returns dict(h, z_ohm, z_pu, peaks [{h, z_ohm}], words)."""
    net = Net(bus, lines, res, base)
    hs = np.round(np.arange(1.0, top + step / 2, step), 6)
    rhs = np.zeros(net.n, complex)
    rhs[at] = 1
    z = np.array([abs(_lu(net.ybus(h)).solve(rhs)[at]) for h in hs])
    ohm = z * float(np.asarray(kv, float)[at]) ** 2 / base
    j = np.flatnonzero((z[1:-1] > z[:-2]) & (z[1:-1] >= z[2:])) + 1
    j = sorted(j[np.argsort(-z[j])][:5])
    peaks = [dict(h=float(hs[i]), z_ohm=float(ohm[i])) for i in j]
    if peaks:
        p = max(peaks, key=lambda d: d["z_ohm"])
        words = (f"Bus {at + 1} resonates near order {p['h']:g} ({p['z_ohm']:.3g} ohm): a "
                 "harmonic current close to that order is amplified.")
    else:
        words = (f"No resonance at bus {at + 1} up to order {top:g}: the impedance only rises "
                 "with frequency.")
    return dict(h=hs, z_ohm=ohm, z_pu=z, peaks=peaks, words=words)
