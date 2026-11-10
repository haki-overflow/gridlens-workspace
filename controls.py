"""Tap changers (ULTC) and switched capacitor banks (v3.3): the controls outer loop.

A tap changer on load (ULTC) moves a transformer's tap in small steps to
hold the voltage of one of its two buses near a target; a switched bank
puts capacitor (or reactor) steps in and out to keep a bus voltage inside
a band. Both act between load flows, as the real controllers do between
their time delays: solve, look at the voltages, move each control at most
one notch (a tap may jump several steps towards its target), solve again,
until nothing moves. Each case starts from what was entered: the tap as
given and every bank step out.

Data (optional columns; nothing changes without them):
  branch  Ctrl  the bus number (row, 1-based) whose voltage the tap holds:
                the From or the To bus of that branch, 0 = fixed tap
          Vref  the target voltage (pu), 1.0 when missing
  bus     Bank  the size of the switched bank (pu susceptance at 1 pu
                voltage, like Bs; > 0 capacitor, < 0 reactor), switched in
                BANK_STEPS equal steps, only on PQ buses (a generator
                holds the others)
Range and step of every tap: TAP_MIN to TAP_MAX in steps of TAP_STEP (plus
or minus 10 % in 32 steps). A tap acts when its bus is more than BAND from
Vref; a bank adds a step below BANK_LOW and takes one out above BANK_HIGH.
A control that keeps going back and forth is held where it is."""
import numpy as np
import pandas as pd

TAP_MIN, TAP_MAX, TAP_STEP = 0.9, 1.1, 0.00625
BAND = 0.01                     # pu either side of Vref
BANK_STEPS = 4
BANK_LOW, BANK_HIGH = 0.98, 1.02
ROUNDS = 30                     # load flows at most before giving up
SWINGS = 3                      # direction changes before a control is held


def _col(df, c, fill):
    if c not in df:
        return np.full(len(df), float(fill))
    return pd.to_numeric(df[c], errors="coerce").fillna(fill).to_numpy(float)


def regulated(lines):
    """Per branch: the bus row (0-based) its tap holds, -1 for a fixed tap
    or a branch out of service."""
    c = _col(lines, "Ctrl", 0).round().astype(int) - 1
    on = _col(lines, "InService", 1) != 0
    return np.where(on & (c >= 0), c, -1)


def vref(lines):
    return _col(lines, "Vref", 1.0)


def bank(bus):
    """Per bus: the switched bank (pu), 0 where none or not a PQ bus."""
    b = _col(bus, "Bank", 0.0)
    return np.where(bus["Type"].to_numpy() == "PQ", b, 0.0)


def check(bus, lines):
    """Plain-language problems with the control data (empty when fine)."""
    probs = []
    if "Ctrl" in lines:
        raw = pd.to_numeric(lines["Ctrl"], errors="coerce").fillna(0).to_numpy(float)
        f, t = lines["From"].to_numpy(int), lines["To"].to_numpy(int)
        typ = bus["Type"].to_numpy()
        for k in np.flatnonzero(raw != 0):
            c, name = raw[k], f"{f[k]}-{t[k]}"
            if c != round(c) or int(c) not in (f[k], t[k]):
                probs.append(f"Tap control: branch {name} can only hold the voltage of its own "
                             f"buses ({f[k]} or {t[k]}), not {c:g}.")
            elif typ[int(c) - 1] != "PQ":
                probs.append(f"Tap control: bus {int(c)} on branch {name} is a {typ[int(c) - 1]} "
                             "bus, whose generator already holds its voltage. Let the tap hold "
                             "the other end, or set Ctrl to 0.")
    if "Vref" in lines:
        v = vref(lines)
        bad = [f"{int(lines['From'].iloc[k])}-{int(lines['To'].iloc[k])}" for k in
               np.flatnonzero((regulated(lines) >= 0) & ((v < 0.8) | (v > 1.2)))]
        if bad:
            probs.append("Tap control: the target voltage Vref must be from 0.8 to 1.2 pu "
                         "(branches " + ", ".join(bad) + ").")
    return probs


def present(bus, lines):
    """True when the case has a tap changer or a bank that can act."""
    return bool((regulated(lines) >= 0).any() or (bank(bus) != 0).any())


def _snap(a):
    """The nearest tap position inside the range."""
    return float(np.clip(1 + np.round((a - 1) / TAP_STEP) * TAP_STEP, TAP_MIN, TAP_MAX))


def settle(bus, lines, solve, start=None):
    """Run the controls. solve(bus, lines) -> (v, out): v the bus voltages
    (pu; 0 for a bus without supply) or None when it did not converge, out
    whatever the caller wants back from the last load flow. start: (taps,
    steps) to begin from instead of the entered case (a cascade carries the
    last state on). Returns (bus, lines, out, state): the tables with the
    controls where they ended (Tap moved, Bs plus the banks in), the last
    out and state = dict(taps: per branch the tap or nan where fixed, steps:
    per bus the bank steps in or -1 where none, log: what moved, settled:
    False when the load flow failed or the controls never came to rest)."""
    ctrl, target, size = regulated(lines), vref(lines), bank(bus)
    taps = _col(lines, "Tap", 1.0).copy()
    steps = np.zeros(len(bus), int)
    if start is not None:
        taps = np.where(ctrl >= 0, start[0], taps)
        steps = np.where(size != 0, start[1], 0).astype(int)
    f = lines["From"].to_numpy(int) - 1
    bs0 = _col(bus, "Bs", 0.0)
    moves, swings, log, limit = {}, {}, [], set()

    def tables():
        b, l = bus.copy(), lines.copy()
        if size.any():
            b["Bs"] = bs0 + size * steps / BANK_STEPS
        if (ctrl >= 0).any():
            l["Tap"] = taps
        return b, l

    def turn(key, sign):
        """Count direction changes; True when the control may still move."""
        if swings.get(key, 0) >= SWINGS:
            return False
        if moves.get(key, sign) != sign:
            swings[key] = swings.get(key, 0) + 1
        moves[key] = sign
        return swings.get(key, 0) < SWINGS

    for rnd in range(1, ROUNDS + 1):
        b, l = tables()
        v, out = solve(b, l)
        if v is None:
            return b, l, out, _state(taps, ctrl, steps, size, log, False)
        changed = False
        for k in np.flatnonzero(ctrl >= 0):
            c = ctrl[k]
            if v[c] <= 0 or abs(v[c] - target[k]) <= BAND:
                continue
            # the tap sits at the From side: V_to ~ V_from / a
            ratio = v[c] / target[k] if c != f[k] else target[k] / v[c]
            new = _snap(taps[k] * ratio)
            if new == taps[k] and k not in limit:
                limit.add(k)
                log.append(dict(Round=rnd, Element=_name(l, k), Action="limit",
                                Detail=f"bus {c + 1} at {v[c]:.4f} pu, target {target[k]:.3f}: "
                                f"tap at the end of its range ({taps[k]:.4f})"))
            if new == taps[k] or not turn(("tap", k), np.sign(new - taps[k])):
                continue
            log.append(dict(Round=rnd, Element=_name(l, k),
                            Action="tap", Detail=f"bus {c + 1} at {v[c]:.4f} pu, target "
                            f"{target[k]:.3f}: tap {taps[k]:.4f} -> {new:.4f}"))
            taps[k], changed = new, True
        for i in np.flatnonzero(size != 0):
            if v[i] <= 0:
                continue
            raise_v = 1 if v[i] < BANK_LOW else -1 if v[i] > BANK_HIGH else 0
            step = raise_v * int(np.sign(size[i]))      # a reactor works the other way
            if not raise_v or not 0 <= steps[i] + step <= BANK_STEPS \
                    or not turn(("bank", i), step):
                continue
            log.append(dict(Round=rnd, Element=f"bank at bus {i + 1}",
                            Action="in" if step > 0 else "out",
                            Detail=f"bus at {v[i]:.4f} pu: {steps[i] + step} of {BANK_STEPS} "
                            "steps in"))
            steps[i] += step
            changed = True
        if not changed:
            return b, l, out, _state(taps, ctrl, steps, size, log, True)
    b, l = tables()
    v, out = solve(b, l)
    return b, l, out, _state(taps, ctrl, steps, size, log, False)


def _name(l, k):
    return f"branch {int(l['From'].iloc[k])}-{int(l['To'].iloc[k])}"


def _state(taps, ctrl, steps, size, log, settled):
    return dict(taps=np.where(ctrl >= 0, taps, np.nan), steps=np.where(size != 0, steps, -1),
                log=log, settled=settled)
