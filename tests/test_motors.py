"""Induction motor starting (motors.py): the voltage dip. Checked against a
two-bus network worked by hand (the motor at standstill is a fixed
admittance, so the dip has a closed form), the starters' shares, the
controls held while the motor starts, and the API's answers and problems."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import controls
import formats
import gridcore
import motors
from api.schema import to_json
from api.server import app

DATA = Path(__file__).parent / "data"
CFG = dict(taps=True, shunts=True, qlim=False, base=100.0, units="pu")
client = TestClient(app)


def two_bus(motor=0.05, starter=None, x=0.1, load=0.0):
    """Slack (1.0 pu) - line jX - bus 2 with a motor (and a load)."""
    bus = pd.DataFrame({"Type": ["Slack", "PQ"], "V": 1.0, "Pg": 0.0, "Qg": 0.0,
                        "Pd": [0.0, load], "Qd": [0.0, load / 2], "Bs": 0.0,
                        "Motor": [0.0, motor], "kV": [11.0, 11.0]})
    if starter is not None:
        bus["Starter"] = ["", starter]
    lines = pd.DataFrame({"From": [1], "To": [2], "R": 0.0, "X": x, "B": 0.0, "Tap": 1.0})
    b, l, probs, _ = gridcore.prep_case(bus, lines, CFG)
    assert not probs, probs
    return b, l


def solve(b, l):
    out = gridcore.loadflow(b, l, "Newton-Raphson", 1e-10)
    return motors.voltages(out), out


def by_hand(p, share=1.0, x=0.1):
    """|V2| with the motor at standstill: (V2 - 1) / jX + y V2 = 0."""
    s = share * motors.ILR * p / (motors.EFF * motors.PF)
    y = s * motors.PF_START - 1j * s * np.sqrt(1 - motors.PF_START ** 2)
    return abs(1 / (1 + 1j * x * y)), abs(y)


# ------------------------------------------------------------------ engine
def test_starting_dip_matches_the_closed_form():
    b, l = two_bus()
    stages, states = motors.start(b, l, 1, solve)
    assert states is None
    v = [s[0] for s in stages]
    want, y = by_hand(0.05)
    assert v[0][1] == pytest.approx(1.0, abs=1e-10)            # nothing flows before
    assert v[1][1] == pytest.approx(want, abs=1e-9)
    out = motors.summary(b, 1, v, np.array([11.0, 11.0]), 100.0)
    assert out["dip"][1] == pytest.approx(100 * (1 - want), abs=1e-7)
    assert out["dip"][0] == pytest.approx(0, abs=1e-9)            # the Slack holds its voltage
    assert out["start_ka"] == pytest.approx(y * want * 100 / (np.sqrt(3) * 11), rel=1e-9)
    assert out["start_mva"] == pytest.approx(y * want ** 2 * 100, rel=1e-9)
    assert out["torque"] == pytest.approx(100 * want ** 2 * motors.TLR, rel=1e-9)
    assert out["rated_ka"] == pytest.approx(5 / (motors.EFF * motors.PF) / (np.sqrt(3) * 11))
    assert out["verdict"] == "ok" and out["worst"] == 1


def test_running_adds_the_rated_load():
    b, _ = two_bus(load=0.1)
    r = motors.running(b, 1)
    assert r["Pd"].iloc[1] == pytest.approx(0.1 + 0.05 / motors.EFF)
    assert r["Qd"].iloc[1] == pytest.approx(0.05 + 0.05 / motors.EFF * np.tan(np.arccos(motors.PF)))
    assert b["Pd"].iloc[1] == 0.1                                # the case itself is untouched


@pytest.mark.parametrize("starter", ["Star-delta", "Autotransformer"])
def test_a_starter_cuts_the_current_and_torque_by_its_share(starter):
    share = motors.STARTERS[starter]
    b, l = two_bus(starter=starter)
    dol, _ = two_bus()
    assert motors.locked(b, 1) == pytest.approx(share * motors.locked(dol, 1))
    v = [s[0] for s in motors.start(b, l, 1, solve)[0]]
    want, _ = by_hand(0.05, share)
    assert v[1][1] == pytest.approx(want, abs=1e-9)
    out = motors.summary(b, 1, v, np.array([11.0, 11.0]), 100.0)
    assert out["starter"] == starter and out["torque"] == pytest.approx(100 * share * want ** 2 * motors.TLR)


def test_a_deep_dip_and_a_collapse():
    b, l = two_bus(motor=0.4)                                    # 0.4 pu behind 0.1 pu: deep
    v = [s[0] for s in motors.start(b, l, 1, solve)[0]]
    out = motors.summary(b, 1, v, np.array([11.0, 11.0]), 100.0)
    assert v[1][1] < motors.V_MOTOR and out["verdict"] == "deep"
    assert "bus 2 keeps only" in out["words"]
    # a motor alone is a fixed impedance, which always has a solution (a very low one);
    # constant-power loads beside it are what can leave no solution at all
    b, l = two_bus(motor=3.0, x=0.5)
    v = [s[0] for s in motors.start(b, l, 1, solve)[0]]
    assert 0 < v[1][1] < 0.1 and motors.summary(b, 1, v, np.full(2, 11.0), 100.0)["verdict"] == "deep"
    b, l = two_bus(motor=1.0, x=0.5, load=0.4)
    v = [s[0] for s in motors.start(b, l, 1, solve)[0]]
    out = motors.summary(b, 1, v, np.array([11.0, 11.0]), 100.0)
    assert v[0] is not None and v[1] is None and v[2] is None
    assert out["verdict"] == "fails" and out["torque"] is None and out["dip"] == [None, None]


def test_other_buses_that_dip_too_far_are_named():
    bus = pd.DataFrame({"Type": ["Slack", "PQ", "PQ"], "V": 1.0, "Pg": 0.0, "Qg": 0.0, "Pd": 0.0,
                        "Qd": 0.0, "Bs": 0.0, "Motor": [0.0, 0.0, 0.15]})
    lines = pd.DataFrame({"From": [1, 2], "To": [2, 3], "R": 0.0, "X": [0.12, 0.01], "B": 0.0,
                          "Tap": 1.0})
    b, l, _, _ = gridcore.prep_case(bus, lines, CFG)
    v = [s[0] for s in motors.start(b, l, 2, solve)[0]]
    out = motors.summary(b, 2, v, np.full(3, 11.0), 100.0)
    assert v[1][2] > motors.V_MOTOR and out["dip"][1] > motors.DIP_MAX
    assert out["verdict"] == "deep" and "bus 2 dip more than 10 %" in out["words"]


def test_controls_are_held_while_the_motor_starts():
    bus = pd.DataFrame({"Type": ["Slack", "PQ", "PQ"], "V": 1.0, "Pg": 0.0, "Qg": 0.0,
                        "Pd": [0.0, 0.0, 0.8], "Qd": [0.0, 0.0, 0.4], "Bs": 0.0,
                        "Motor": [0.0, 0.0, 0.1]})
    lines = pd.DataFrame({"From": [1, 2], "To": [2, 3], "R": [0.0, 0.02], "X": [0.08, 0.1],
                          "B": 0.0, "Tap": 1.0, "Ctrl": [2, 0], "Vref": 1.0,
                          "Kind": ["trafo", "line"]})
    b, l, probs, _ = gridcore.prep_case(bus, lines, CFG)
    assert not probs
    stages, states = motors.start(b, l, 2, solve, controls.settle)
    before, during, after = states
    assert before["taps"][0] != 1.0                              # the tap moved before the start
    assert during is before                                      # and stays there while it starts
    assert after["settled"]
    # starting = the starting admittance on the case with the tap where before left it
    held = l.assign(Tap=before["taps"][0]).astype({"Tap": float})
    held.loc[1, "Tap"] = 1.0
    v = solve(motors.starting(b, 2), held)[0]
    assert stages[1][0] == pytest.approx(v, abs=1e-12)


def test_motor_data_problems():
    bus = pd.DataFrame({"Motor": [0.1, -1, "x", None], "Starter": ["Soft", "", "", "DOL"],
                        "Type": "PQ"})
    probs = motors.check(bus)
    assert any("0 or more (bus rows 2, 3)" in p for p in probs)
    assert any("starter must be DOL, Star-delta, Autotransformer (bus rows 1)" in p for p in probs)
    assert motors.check(bus.iloc[3:]) == []
    assert motors.starter(bus, 1) == "DOL"


# --------------------------------------------------------------------- API
def case30(**cols):
    c = formats.read_matpower((DATA / "case30.m").read_text())
    bus = c["bus"].copy()
    for k, v in cols.items():
        bus[k] = v
    return {"bus": to_json(bus), "lines": to_json(c["lines"]),
            "settings": dict(CFG, base=c["base"])}


def test_api_motorstart_on_case30():
    motor = [0.0] * 30
    motor[7] = 0.05
    case = case30(Motor=motor)
    r = client.post("/api/motorstart", json={"case": case, "bus": 8})
    assert r.status_code == 200
    j = r.json()
    assert [s["ok"] for s in j["stages"]] == [True, True, True]
    assert j["verdict"] == "ok" and j["bus"] == 8 and j["starter"] == "DOL"
    assert j["v_starting"] < j["v_running"] < j["v_before"]
    # before = the live load flow of the case as entered (the motor column is ignored)
    live = client.post("/api/loadflow", json=case).json()
    plain = client.post("/api/loadflow", json=case30()).json()
    assert live["res"] == plain["res"] == j["stages"][0]["res"]
    assert len(j["dip"]) == 30 and j["dip"][7] == pytest.approx(
        100 * (1 - j["v_starting"] / j["v_before"]))
    assert len(j["stages"][1]["loading"]) == len(case["lines"])


def test_api_motorstart_problems():
    case = case30()
    r = client.post("/api/motorstart", json={"case": case, "bus": 8})
    assert r.status_code == 422 and "has no motor" in r.json()["problems"][0]
    r = client.post("/api/motorstart?soft=true", json={"case": case, "bus": 99})
    assert r.status_code == 200 and "there is no bus 99" in r.json()["problems"][0]
    r = client.post("/api/motorstart", json={"case": case30(Motor=0.05, Starter="Soft"), "bus": 8})
    assert r.status_code == 422 and "starter must be" in r.json()["problems"][0]


def test_api_motor_in_actual_units_is_megawatts():
    b, l = two_bus()
    pu = {"bus": b.to_dict("records"), "lines": l.to_dict("records"), "settings": CFG}
    actual = {"bus": b.assign(Motor=[0.0, 5.0]).to_dict("records"),
              "lines": l.assign(X=0.1 * 11 ** 2 / 100).to_dict("records"),
              "settings": dict(CFG, units="actual")}
    a = client.post("/api/motorstart", json={"case": pu, "bus": 2}).json()
    m = client.post("/api/motorstart", json={"case": actual, "bus": 2}).json()
    assert m["motor_mw"] == pytest.approx(5.0) and a["motor_mw"] == pytest.approx(5.0)
    assert m["v_starting"] == pytest.approx(a["v_starting"], abs=1e-9)
