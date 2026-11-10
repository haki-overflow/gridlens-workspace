"""Validation report: GridLens against MATPOWER on every reference case.

For each MATPOWER case in tests/data/reference_pf.json (MATPOWER's answers,
made with PYPOWER by tools/reference_pf.py) it solves the case the way the
app does and measures the largest difference: bus |V| and angle (AC load
flow), angle (DC load flow), and P and Q of every generator in service.
    python tools/validation_report.py            print the table
    python tools/validation_report.py --write    also write docs/VALIDATION.md
"""
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import formats  # noqa: E402
import gridcore  # noqa: E402
from solver import dc_loadflow, solve_loadflow  # noqa: E402

DATA = ROOT / "tests" / "data"
REF = json.loads((DATA / "reference_pf.json").read_text())
CFG = dict(method="Newton-Raphson", base=100.0, vmin=0.95, vmax=1.10, tol=1e-10,
           taps=True, shunts=True, qlim=False)


def _at(ref, key, nums):
    """Reference values in GridLens's bus order (matched by bus number)."""
    at = dict(zip(ref["bus"], ref[key]))
    return np.array([at[n] for n in nums], float)


def measure(name):
    """One row of the report: the case's size, Newton-Raphson iterations and
    time, and the largest difference from MATPOWER in each quantity."""
    ref = REF[name]
    text = (DATA / f"{name}.m").read_text()
    c = formats.read_case(f"{name}.m", text)
    b, l, probs, _ = gridcore.prep_case(c["bus"], c["lines"], dict(CFG, base=c["base"]))
    assert not probs, probs
    best = np.inf
    for _ in range(5):          # the fastest of five, as a timing
        t = time.perf_counter()
        res, flows, ok, hist = solve_loadflow(b, l, "Newton-Raphson", 1e-10)
        best = min(best, time.perf_counter() - t)
    dc = dc_loadflow(b, l)[0]
    case, _ = formats.read_matpower_model(text, name)
    g = gridcore.solve_case(case, tol=1e-10)["gen"]
    known = np.array([q is not None for q in ref["qg"]])
    gens = np.array(ref["gen"])
    return dict(
        case=name, buses=len(b), branches=len(l), gens=int(case.gen["in_service"].sum()),
        ok=bool(ok), iterations=len(hist) - 1, ms=best * 1000,
        v=np.abs(res["V (pu)"].to_numpy() - _at(ref, "vm", b["Num"])).max(),
        angle=np.abs(res["Angle (deg)"].to_numpy() - _at(ref, "va", b["Num"])).max(),
        dc=np.abs(dc["Angle (deg)"].to_numpy() - _at(ref, "va_dc", b["Num"])).max(),
        p=np.abs(g.loc[gens, "p"].to_numpy() - ref["pg"]).max(),
        q=np.abs(g.loc[gens[known], "q"].to_numpy()
                 - np.array(ref["qg"], dtype=object)[known].astype(float)).max())


if __name__ == "__main__":
    for name in (k for k in REF if k != "source"):
        r = measure(name)
        print(f"{r['case']:16} {r['buses']:4} buses  NR {r['iterations']} its {r['ms']:6.1f} ms  "
              f"|V| {r['v']:.1e}  angle {r['angle']:.1e}  DC {r['dc']:.1e}  "
              f"P {r['p']:.1e}  Q {r['q']:.1e}")
