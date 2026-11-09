"""Trip + cascade (cascade.py, /api/cascade): after a breaker opens, the
branch furthest above its rating trips, the rest is solved again, and so on.
The first state must be the plain load flow, every trip must be the worst
overload of the state before it, and the last state must have none left."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import cascade
import formats
import gridcore
from api.server import app
from solver import solve_loadflow

DATA = Path(__file__).parent / "data"
client = TestClient(app)
CFG = dict(taps=True, shunts=True, qlim=False, base=100.0, units="pu")


def ladder(rate12=0.0, rate13=0.0, rate23=0.0, load=0.9):
    """Slack 1 feeds the load at bus 3 over 1-3 and over 1-2-3; bus 4 hangs
    on bus 3 with a small load of its own."""
    bus = pd.DataFrame({"Type": ["Slack", "PQ", "PQ", "PQ"], "V": 1.0, "Pg": 0.0, "Qg": 0.0,
                        "Pd": [0.0, 0.0, load, 0.1], "Qd": [0.0, 0.0, 0.2, 0.02], "Bs": 0.0})
    lines = pd.DataFrame({"From": [1, 1, 2, 3], "To": [3, 2, 3, 4], "R": 0.01, "X": 0.1, "B": 0.0,
                          "Tap": 1.0, "Rate": [rate13, rate12, rate23, 0.0]})
    b, l, probs, _ = gridcore.prep_case(bus, lines, CFG, open_ok=True)
    assert not probs, probs
    return b, l


def matpower(name):
    c = formats.read_matpower((DATA / f"{name}.m").read_text())
    b, l, probs, _ = gridcore.prep_case(c["bus"], c["lines"], dict(CFG, base=c["base"]))
    assert not probs, probs
    return b, l, c["base"]


def opened(l, *rows):
    l = l.copy()
    l.loc[list(rows), "InService"] = 0.0
    return l


def check_sequence(steps, l):
    """Each trip is the worst overload of the state before; none is left at the end."""
    out = l["InService"].to_numpy(float) == 0
    for before, after in zip(steps, steps[1:]):
        pct = np.nan_to_num(before["loading"])
        assert after["trip"] == int(np.argmax(pct)) and pct.max() > 100
        assert after["trip_pct"] == pytest.approx(pct.max())
        out[after["trip"]] = True
        assert np.isnan(after["loading"][out]).all()
        assert (after["flows"].iloc[np.flatnonzero(out), 2:] == 0).all().all()
    assert steps[0]["trip"] is None
    assert not (np.nan_to_num(steps[-1]["loading"]) > 100).any()


def test_nothing_open_and_nothing_overloaded_is_the_load_flow():
    b, l = ladder()
    steps = cascade.cascade(b, l)
    res, flows, ok, _ = solve_loadflow(b, l)
    assert ok and len(steps) == 1 and steps[0]["trip"] is None
    pd.testing.assert_frame_equal(steps[0]["res"], res)
    pd.testing.assert_frame_equal(steps[0]["flows"], flows)
    assert not len(steps[0]["dead"]) and steps[0]["lost_mw"] == 0
    assert steps[0]["loss_mw"] == pytest.approx(flows["Loss_P"].sum() * 100)


def test_one_trip_overloads_the_other_path_and_the_load_goes_dark():
    # both paths carry about half of 100 MW; with 1-3 open, 1-2 (rated 70) trips
    b, l = ladder(rate12=70.0)
    assert len(cascade.cascade(b, l)) == 1                 # healthy with all breakers closed
    steps = cascade.cascade(b, opened(l, 0))
    check_sequence(steps, opened(l, 0))
    assert [s["trip"] for s in steps] == [None, 1]
    assert steps[1]["trip_pct"] > 100
    assert list(steps[0]["dead"]) == [] and list(steps[1]["dead"]) == [1, 2, 3]
    assert steps[1]["lost_mw"] == pytest.approx(100.0) and steps[1]["loss_mw"] == 0
    assert steps[1]["res"]["V (pu)"].tolist() == [1.0, 0.0, 0.0, 0.0]


def test_the_worst_overload_trips_first():
    b, l = ladder(rate12=60.0, rate23=30.0)                # 2-3 is further above its rating
    steps = cascade.cascade(b, opened(l, 0))
    check_sequence(steps, opened(l, 0))
    assert steps[1]["trip"] == 2 and len(steps) == 2       # 1-2 then carries nothing
    assert list(steps[1]["dead"]) == [2, 3]                # bus 2 stays on the Slack


def test_a_bus_behind_an_open_breaker_is_dark_not_an_error():
    b, l = ladder()
    steps = cascade.cascade(b, opened(l, 3))
    assert len(steps) == 1 and list(steps[0]["dead"]) == [3]
    assert steps[0]["lost_mw"] == pytest.approx(10.0)
    res, flows, ok, _ = solve_loadflow(b.iloc[:3], l.iloc[:3])
    assert ok
    np.testing.assert_allclose(steps[0]["res"]["V (pu)"][:3], res["V (pu)"], atol=1e-12)
    np.testing.assert_allclose(steps[0]["flows"]["P_ij"][:3], flows["P_ij"], atol=1e-12)


def test_a_part_with_no_solution_collapses_and_goes_dark():
    b, l = ladder(load=6.0)                                # far beyond what two lines can carry
    steps = cascade.cascade(b, opened(l, 0))
    assert len(steps) == 1 and steps[0]["collapsed"] == [[0, 1, 2, 3]]
    assert list(steps[0]["dead"]) == [0, 1, 2, 3]
    assert steps[0]["lost_mw"] == pytest.approx(610.0)
    assert (steps[0]["res"]["V (pu)"] == 0).all() and (steps[0]["flows"].iloc[:, 2:] == 0).all().all()


def test_only_the_part_that_fails_collapses():
    # two islands, each with its own Slack: the overloaded one is lost alone
    bus = pd.DataFrame({"Type": ["Slack", "PQ", "Slack", "PQ"], "V": 1.0, "Pg": 0.0, "Qg": 0.0,
                        "Pd": [0.0, 0.5, 0.0, 9.0], "Qd": 0.0, "Bs": 0.0})
    lines = pd.DataFrame({"From": [1, 3], "To": [2, 4], "R": 0.01, "X": 0.1, "B": 0.0, "Tap": 1.0})
    b, l, probs, _ = gridcore.prep_case(bus, lines, CFG)
    assert not probs
    res, _, dead, collapsed = cascade.steady(b, l)
    assert collapsed == [[2, 3]] and dead.tolist() == [False, False, True, True]
    assert res["V (pu)"][1] > 0.9 and res["V (pu)"][3] == 0


@pytest.mark.parametrize("name", ["case30", "case39"])
def test_every_single_trip_on_a_rated_case_ends_and_keeps_the_rules(name):
    b, l, base = matpower(name)
    longest = 0
    for k in range(len(l)):
        steps = cascade.cascade(b, opened(l, k), base)
        check_sequence(steps, opened(l, k))
        dead = np.zeros(len(b), bool)
        for s in steps:                                    # a dark bus stays dark
            now = np.zeros(len(b), bool)
            now[s["dead"]] = True
            assert (now | ~dead).all()
            dead = now
            assert s["lost_mw"] == pytest.approx(b["Pd"].to_numpy()[now].sum() * base)
            live = ~now
            assert (s["res"]["V (pu)"].to_numpy()[live] > 0).all()
            # power balance of what is still supplied
            assert s["res"]["P_inj"].sum() * base == pytest.approx(s["loss_mw"], abs=1e-6)
        longest = max(longest, len(steps))
    assert longest > 2                                     # there is a real cascade to look at


# ---------------------------------------------------------------- the API
def imported(name):
    r = client.post("/api/import", json={"filename": f"{name}.m",
                                         "text": (DATA / f"{name}.m").read_text()})
    assert r.status_code == 200, r.text
    return {k: r.json()[k] for k in ("bus", "lines", "settings")}


def trip(case, *rows):
    case = dict(case, lines=[dict(l, InService=0 if k in rows else l.get("InService", 1))
                             for k, l in enumerate(case["lines"])])
    r = client.post("/api/cascade", json=case)
    assert r.status_code == 200, r.text
    return case, r.json()


def test_api_first_step_is_the_live_load_flow():
    case, out = trip(imported("case39"))
    live = client.post("/api/loadflow", json=case).json()
    assert out["open"] == [] and len(out["steps"]) == 1
    first = out["steps"][0]
    for key in ("res", "flows", "loading", "loss_mw"):
        assert first[key] == live[key]
    assert first["trip"] is None and first["dead"] == [] and out["base"] == live["base"]


def test_api_cascade_on_case30():
    case, out = trip(imported("case30"), 27)
    steps = out["steps"]
    assert out["open"] == [27] and len(steps) > 2
    assert [s["trip"] for s in steps][0] is None and all(s["trip"] is not None for s in steps[1:])
    assert all(len(s["res"]) == 30 and len(s["flows"]) == 41 and len(s["loading"]) == 41 for s in steps)
    assert steps[0]["loading"][27] is None                 # an open branch has no loading
    assert steps[-1]["lost_mw"] > 0 and steps[-1]["dead"]
    assert all(v is None or v <= 100 for v in steps[-1]["loading"])


def test_api_buses_cut_off_by_a_breaker_are_fine_but_an_unwired_bus_is_not():
    case = client.get("/api/case/5-bus (demo)").json()
    lines = case["lines"]
    ends = [n for l in lines for n in (l["From"], l["To"])]
    cut = [k for k, l in enumerate(lines) if ends.count(l["From"]) == 1 or ends.count(l["To"]) == 1]
    if cut:                                                # a radial branch: its far bus goes dark
        _, out = trip(case, cut[0])
        assert out["steps"][0]["dead"]
    loose = dict(case, bus=case["bus"] + [dict(case["bus"][-1], Type="PQ")])
    r = client.post("/api/cascade", json=loose)
    assert r.status_code == 422 and "disconnected" in r.json()["problems"][0]
    soft = client.post("/api/cascade?soft=true", json=loose)
    assert soft.status_code == 200 and soft.json()["problems"] == r.json()["problems"]


def test_validate_and_layout_accept_buses_behind_open_breakers():
    b, l = ladder()
    case = {"bus": b.to_dict("records"), "lines": opened(l, 3).to_dict("records"),
            "settings": dict(taps=True, shunts=True)}
    strict = client.post("/api/validate", json=case).json()
    assert any("disconnected" in p for p in strict["problems"])
    relaxed = client.post("/api/validate?open_ok=true", json=case).json()
    assert relaxed["problems"] == [] and any("Open breakers cut off buses 4" in n for n in relaxed["notes"])
    assert client.post("/api/layout", json=case).status_code == 200
    assert client.post("/api/loadflow", json=case).status_code == 422   # the plain load flow still refuses
