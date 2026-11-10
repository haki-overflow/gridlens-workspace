"""Cables (v3.6): a small library of typical XLPE power cables and what a
length of one is on the case's per-unit base.

A cable is a branch like a line (Kind = "cable"): the load flow, the short
circuit and the harmonics treat it as a pi section with R, X and B. What
makes it a cable is its data: much more charging than an overhead line of
the same length (the conductors sit a few mm apart in the insulation), a
lower X, and a long repair time (reliability.py). The figures below are
typical catalogue values for three-phase circuits of copper XLPE cables,
laid direct in the ground, at 90 degC: r = AC resistance, x = reactance at
50 Hz, c = capacitance per phase, amps = continuous rating. They are
round numbers from memory of makers' data sheets, NOT one maker's table:
check the data sheet of the cable actually used."""
import math

# name: (rated kV, r ohm/km, x ohm/km at 50 Hz, c uF/km, amps)
TYPES = {
    "0.4 kV 4-core 95 mm2": (0.4, 0.247, 0.075, 0.0, 230.0),
    "0.4 kV 4-core 240 mm2": (0.4, 0.099, 0.072, 0.0, 380.0),
    "11 kV 3-core 185 mm2": (11.0, 0.128, 0.100, 0.37, 340.0),
    "11 kV 3-core 300 mm2": (11.0, 0.080, 0.095, 0.45, 435.0),
    "33 kV 3-core 240 mm2": (33.0, 0.098, 0.110, 0.26, 400.0),
    "33 kV 1-core 630 mm2": (33.0, 0.039, 0.110, 0.37, 800.0),
    "132 kV 1-core 1000 mm2": (132.0, 0.025, 0.130, 0.20, 1000.0),
    "132 kV 1-core 2000 mm2": (132.0, 0.013, 0.120, 0.27, 1400.0),
}


def params(name, km, kv, base=100.0, freq=50.0, units="pu"):
    """R, X, B and Rate of km of cable `name` between buses of base kv:
    per unit on base MVA (units "pu") or ohm and uS (units "actual", as the
    case tables take them); Rate in MVA at kv. Raises ValueError in plain
    words for an unknown type, a length or kV that is not above 0."""
    if name not in TYPES:
        raise ValueError(f"Cable: no type '{name}' (the types are {', '.join(TYPES)}).")
    if not km > 0:
        raise ValueError("Cable: the length must be more than 0 km.")
    if not kv > 0:
        raise ValueError("Cable: the bus kV must be more than 0.")
    _, r, x, c, amps = TYPES[name]
    ohm_r, ohm_x = r * km, x * freq / 50.0 * km
    siemens = 2 * math.pi * freq * c * 1e-6 * km
    rate = math.sqrt(3) * kv * amps / 1000.0
    if units == "actual":
        return {"R": ohm_r, "X": ohm_x, "B": siemens * 1e6, "Rate": rate}
    z = kv ** 2 / base
    return {"R": ohm_r / z, "X": ohm_x / z, "B": siemens * z, "Rate": rate}


def notes(name, kv):
    """Words for a cable used on buses of another voltage than its rating."""
    rated = TYPES[name][0]
    if abs(rated - kv) > 0.1 * rated:
        return [f"Cable: '{name}' is rated {rated:g} kV, but its buses are {kv:g} kV."]
    return []
