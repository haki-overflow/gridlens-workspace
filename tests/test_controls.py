"""Tap changers and switched banks (controls.py): the outer loop must bring
each controlled voltage inside its band when the control can reach it, stop
at the end of a tap's range, step banks one at a time, and change nothing
in a case without controls."""
import numpy as np
import pandas as pd
import pytest

import controls
import gridcore
from controls import BAND, BANK_HIGH, BANK_LOW, BANK_STEPS, TAP_MAX, TAP_MIN, TAP_STEP

CFG = dict(taps=True, shunts=True, qlim=False, base=100.0, units="pu")


def feeder(ctrl=0, vref=1.0, load=0.8, flip=False, bank=0.0, v1=1.0):
    """Slack 1 - transformer - bus 2 - line - bus 3 (load). flip: the
    transformer is entered from bus 2 to bus 1 (its tap on the bus 2 side)."""
    bus = pd.DataFrame({"Type": ["Slack", "PQ", "PQ"], "V": [v1, 1.0, 1.0], "Pg": 0.0,
                        "Qg": 0.0, "Pd": [0.0, 0.0, load], "Qd": [0.0, 0.0, load / 2],
                        "Bs": 0.0, "Bank": [0.0, 0.0, bank]})
    lines = pd.DataFrame({"From": [2 if flip else 1, 2], "To": [1 if flip else 2, 3],
                          "R": [0.0, 0.02], "X": [0.08, 0.1], "B": 0.0, "Tap": 1.0,
                          "Ctrl": [ctrl, 0], "Vref": [vref, 1.0], "Kind": ["trafo", "line"]})
    b, l, probs, notes = gridcore.prep_case(bus, lines, CFG)
    assert not probs, probs
    return b, l


def solve(b, l):
    out = gridcore.loadflow(b, l, "Newton-Raphson", 1e-8)
    return (out[0]["V (pu)"].to_numpy(float) if out[2] else None), out


def test_no_controls_is_the_plain_load_flow():
    b, l = feeder()
    assert not controls.present(b, l)
    b2, l2, out, st = controls.settle(b, l, solve)
    plain = solve(b, l)[1]
    assert np.array_equal(out[0]["V (pu)"], plain[0]["V (pu)"])
    assert st["settled"] and not st["log"] and np.isnan(st["taps"]).all()


@pytest.mark.parametrize("flip", [False, True])
def test_tap_brings_its_bus_into_the_band(flip):
    b, l = feeder(ctrl=2, vref=1.0, flip=flip)
    v0 = solve(b, l)[0]
    assert v0[1] < 1 - BAND          # sags without the tap changer
    b2, l2, out, st = controls.settle(b, l, solve)
    v = out[0]["V (pu)"].to_numpy(float)
    assert st["settled"] and abs(v[1] - 1.0) <= BAND
    a = l2["Tap"].iloc[0]
    assert a == st["taps"][0] and abs((a - 1) / TAP_STEP - round((a - 1) / TAP_STEP)) < 1e-9
    assert (a < 1) != flip           # the tap side decides the direction
    assert np.isnan(st["taps"][1])


def test_tap_stops_at_the_end_of_its_range():
    b, l = feeder(ctrl=2, vref=1.15, load=1.5)
    _, l2, out, st = controls.settle(b, l, solve)
    assert l2["Tap"].iloc[0] == pytest.approx(TAP_MIN)
    assert [e["Action"] for e in st["log"]][-1] == "limit"
    _, l2, out, st = controls.settle(*feeder(ctrl=2, vref=0.85, load=0.0), solve)
    assert l2["Tap"].iloc[0] == pytest.approx(TAP_MAX)


def test_bank_steps_in_until_the_bus_is_inside_its_band():
    b, l = feeder(bank=0.8)
    assert solve(b, l)[0][2] < BANK_LOW
    b2, _, out, st = controls.settle(b, l, solve)
    v = out[0]["V (pu)"].to_numpy(float)
    n = st["steps"][2]
    assert st["settled"] and 0 < n <= BANK_STEPS and v[2] >= BANK_LOW
    assert b2["Bs"].iloc[2] == pytest.approx(0.8 * n / BANK_STEPS)
    assert [e["Action"] for e in st["log"]] == ["in"] * n          # one step a round
    assert list(st["steps"]) == [-1, -1, n]


def test_reactor_steps_in_when_the_voltage_is_high():
    b, l = feeder(bank=-0.4, load=0.0, v1=1.06)
    assert solve(b, l)[0][2] > BANK_HIGH
    b2, _, out, st = controls.settle(b, l, solve)
    assert st["steps"][2] > 0 and out[0]["V (pu)"].iloc[2] <= BANK_HIGH
    assert b2["Bs"].iloc[2] < 0


def test_start_carries_a_state_on():
    b, l = feeder(ctrl=2, bank=0.8)
    _, _, _, st = controls.settle(b, l, solve)
    _, _, _, again = controls.settle(b, l, solve, start=(st["taps"], st["steps"]))
    assert again["settled"] and not again["log"]


def test_bad_control_data_is_a_problem():
    bus = pd.DataFrame({"Type": ["Slack", "PV", "PQ"], "V": 1.0, "Pg": [0, 0.2, 0], "Qg": 0.0,
                        "Pd": [0, 0, 0.5], "Qd": 0.0})
    lines = pd.DataFrame({"From": [1, 2], "To": [2, 3], "R": 0.01, "X": 0.1, "Ctrl": [3, 2],
                          "Vref": [1.0, 1.5]})
    probs = gridcore.prep_case(bus, lines, CFG)[2]
    assert any("not 3" in p for p in probs)
    assert any("bus 2 on branch 2-3 is a PV bus" in p for p in probs)
    assert any("Vref must be from 0.8 to 1.2" in p and "2-3" in p for p in probs)


def test_controls_off_with_taps_or_shunts_off():
    bus = pd.DataFrame({"Type": ["Slack", "PQ"], "V": 1.0, "Pd": [0, 0.5], "Bank": [0, 0.2]})
    lines = pd.DataFrame({"From": [1], "To": [2], "R": 0.01, "X": 0.1, "Ctrl": [2]})
    b, l, probs, notes = gridcore.prep_case(bus, lines, dict(CFG, taps=False, shunts=False))
    assert not probs and not controls.present(b, l)
    assert any("Tap changers" in n for n in notes) and any("Switched banks" in n for n in notes)


# ------------------------------------------------------------------- API
from fastapi.testclient import TestClient  # noqa: E402

from api.server import app  # noqa: E402

client = TestClient(app)


def body(**kw):
    b, l = feeder(**kw)
    return {"bus": b.to_dict("records"), "lines": l.assign(Rate=[0.0, 0.0]).to_dict("records"),
            "settings": dict(CFG)}


def test_api_loadflow_runs_the_controls_and_the_study_holds_them():
    case = body(ctrl=2, bank=0.8)
    live = client.post("/api/loadflow", json=case).json()
    ctl = live["controls"]
    assert ctl["settled"] and ctl["taps"][1] is None and ctl["steps"][:2] == [None, None]
    assert ctl["of"] == controls.BANK_STEPS and ctl["log"]
    assert abs(live["res"][1]["V (pu)"] - 1.0) <= BAND
    study = client.post("/api/study", json=case).json()
    assert [r["V (pu)"] for r in study["res"]] == pytest.approx(
        [r["V (pu)"] for r in live["res"]], abs=1e-9)
    plain = client.post("/api/loadflow", json=body()).json()
    assert "controls" not in plain


def test_api_cascade_and_day_follow_the_controls():
    case = body(ctrl=2)
    cas = client.post("/api/cascade", json=case).json()
    assert cas["steps"][0]["controls"]["taps"] == client.post(
        "/api/loadflow", json=case).json()["controls"]["taps"]
    day = client.post("/api/timeline", json=case).json()["rows"]
    assert all(r["ok"] for r in day)
    noon = client.post("/api/loadflow?hour=12", json=case).json()
    assert noon["controls"]["settled"]
