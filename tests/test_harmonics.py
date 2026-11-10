"""Harmonics from converter loads (harmonics.py). Checked against a two-bus
network worked by hand (V_h = I_h Z_h), the resonance of a capacitor with the
supply's reactance (h = sqrt(Sk / Qc)), a dense matrix built another way on
case30, superposition, the IEEE 519 limits and the data problems."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import formats
import gridcore
import harmonics
import solver
from api.schema import to_json
from api.server import app

DATA = Path(__file__).parent / "data"
CFG = dict(taps=True, shunts=True, qlim=False, base=100.0, units="pu")
client = TestClient(app)
SIX = [5, 7, 11, 13, 17, 19, 23, 25, 29, 31, 35, 37, 41, 43, 47, 49]


def solved(bus, lines):
    b, l, probs, _ = gridcore.prep_case(bus, lines, CFG)
    assert not probs, probs
    res, _, ok = gridcore.loadflow(b, l, "Newton-Raphson", 1e-10)[:3]
    assert ok
    return b, l, res


def two_bus(conv=0.2, load=0.2, q=0.0, sk=1000.0, x=0.1, cap=0.0, pulse=None):
    """Grid connection (Sk) - line jX - bus 2 with a load, part of it a converter."""
    bus = pd.DataFrame({"Type": ["Slack", "PQ"], "V": 1.0, "Pg": 0.0, "Qg": 0.0,
                        "Pd": [0.0, load], "Qd": [0.0, q], "Bs": [0.0, cap],
                        "Conv": [0.0, conv], "Sk": [sk, 0.0], "kV": [11.0, 11.0]})
    if pulse:
        bus["Pulse"] = [0, pulse]
    lines = pd.DataFrame({"From": [1], "To": [2], "R": 0.0, "X": x, "B": 0.0, "Tap": 1.0})
    return solved(bus, lines)


def case30(conv=None):
    c = formats.read_matpower((DATA / "case30.m").read_text())
    bus = c["bus"].copy()
    bus["Conv"] = 0.0
    for i, share in (conv or {}).items():
        bus.loc[bus.index[i], "Conv"] = share * bus["Pd"].iloc[i]
    return solved(bus, c["lines"])


KV = np.array([11.0, 11.0])


# ------------------------------------------------------------------ orders
def test_orders_of_ideal_converters():
    assert harmonics.orders(6) == SIX
    assert harmonics.orders(12) == [11, 13, 23, 25, 35, 37, 47, 49]


def test_ieee_519_limits_follow_the_nominal_voltage():
    one, thd = harmonics.limits([0.4, 1.0, 11, 69, 132, 161, 400])
    assert list(one) == [5, 5, 3, 3, 1.5, 1.5, 1]
    assert list(thd) == [8, 8, 5, 5, 2.5, 2.5, 1.5]


# ------------------------------------------------------- two buses by hand
def test_voltage_of_each_order_is_current_times_impedance():
    b, l, res = two_bus()
    out = harmonics.study(b, l, res, 100.0, KV)
    assert out["orders"] == SIX
    v2 = res["V (pu)"].iloc[1]
    i1 = 0.2 / v2                                   # the whole load is the converter
    xs = 0.995 * 100 / 1000
    for j, h in enumerate(SIX):
        z = abs(0.1 * xs + 1j * h * (xs + 0.1))     # the grid's R + jhX and the line
        assert out["vh"][1, j] == pytest.approx(100 * i1 / h * z / v2, rel=1e-9)
        zs = abs(0.1 * xs + 1j * h * xs)
        assert out["vh"][0, j] == pytest.approx(100 * i1 / h * zs, rel=1e-9)
    assert out["thd"][1] == pytest.approx(np.sqrt((out["vh"][1] ** 2).sum()))
    # the same current in the line at every order: I1 / h
    amp = 1000 * 100 / (np.sqrt(3) * 11)
    assert out["ih"][0] == pytest.approx([i1 / h * amp for h in SIX], rel=1e-9)
    assert out["i1"][0] == pytest.approx(i1 * amp, rel=1e-9)
    assert out["i_rms"][0] == pytest.approx(np.sqrt((out["ih"][0] ** 2).sum()))


def test_harmonic_power_flows_from_the_converter_to_the_grid():
    b, l, res = two_bus()
    out = harmonics.study(b, l, res, 100.0, KV)
    assert out["dir"][0] == -1                      # line 1-2: from bus 2 back to bus 1
    assert set(out["dir_h"][0]) == {-1}


def test_converter_current_distortion_is_the_1_over_h_sum():
    b, l, res = two_bus()
    c = harmonics.study(b, l, res, 100.0, KV)["converters"]
    assert len(c) == 1 and c[0]["bus"] == 2 and c[0]["pulse"] == 6
    assert c[0]["mw"] == pytest.approx(20.0)
    assert c[0]["thd_i"] == pytest.approx(100 * np.sqrt(sum(1 / h ** 2 for h in SIX)))


def test_twelve_pulse_has_no_5th_and_7th():
    b, l, res = two_bus(pulse=12)
    out = harmonics.study(b, l, res, 100.0, KV)
    assert out["orders"] == [11, 13, 23, 25, 35, 37, 47, 49]
    six = harmonics.study(*two_bus(), 100.0, KV)
    assert out["thd"][1] < 0.75 * six["thd"][1]
    j = six["orders"].index(11)
    assert out["vh"][1, 0] == pytest.approx(six["vh"][1, j], rel=1e-12)


def test_the_rest_of_the_load_damps_the_distortion():
    whole = harmonics.study(*two_bus(conv=0.2, load=0.2), 100.0, KV)
    part = harmonics.study(*two_bus(conv=0.2, load=0.6), 100.0, KV)
    assert part["thd"][1] < whole["thd"][1]


def test_half_the_load_through_a_converter_keeps_the_power_factor():
    b, l, res = two_bus(conv=0.1, load=0.2, q=0.1)
    net = harmonics.Net(b, l, res, 100.0)
    s = (0.2 + 0.1j) / 2
    assert net.i1[1] == pytest.approx(np.conj(s / net.v[1]))
    assert net.p[1] == pytest.approx(0.1 / abs(net.v[1]) ** 2)
    assert net.q[1] == pytest.approx(0.05 / abs(net.v[1]) ** 2)


# -------------------------------------------------------------- resonance
def test_capacitor_resonates_with_the_supply_at_sqrt_sk_over_qc():
    b, l, res = two_bus(conv=0.0, load=0.0, sk=1000.0, x=0.0001, cap=0.2)   # 20 MVAr
    out = harmonics.scan(b, l, res, 100.0, KV, 1)
    want = np.sqrt(1 / ((0.0995 + 0.0001) * 0.2))        # 1 / sqrt(X B) = 7.09
    assert len(out["peaks"]) == 1
    assert out["peaks"][0]["h"] == pytest.approx(want, abs=0.06)
    assert "resonates near order 7.1" in out["words"]
    assert out["z_ohm"] == pytest.approx(out["z_pu"] * 11 ** 2 / 100)


def test_no_capacitor_no_resonance():
    b, l, res = two_bus(conv=0.0, load=0.0)
    out = harmonics.scan(b, l, res, 100.0, KV, 1)
    assert out["peaks"] == []
    assert (np.diff(out["z_pu"]) > 0).all()
    assert out["h"][0] == 1 and out["h"][-1] == 50 and len(out["h"]) == 491


def test_resonance_near_the_5th_blows_up_the_5th():
    plain = harmonics.study(*two_bus(), 100.0, KV)
    b, l, res = two_bus(cap=1 / (25 * 0.1995))           # tuned to order 5 with the supply
    out = harmonics.study(b, l, res, 100.0, KV)
    assert out["worst_h"][1] == 5
    assert out["vh"][1, 0] > 3 * plain["vh"][1, 0]
    assert out["summary"]["verdict"] == "over" and 2 in out["summary"]["over"]
    assert "mostly the 5th" in out["summary"]["words"]


# ------------------------------------------------------------------ case30
def dense(b, l, res, h, seq):
    """Y(h) built with the dense teaching Ybus on a scaled copy of the tables."""
    lh = l.copy()
    lh["X"], lh["B"] = h * l["X"], h * l["B"]
    if "Shift" in lh:
        lh["Shift"] = seq * lh["Shift"]
    Y = solver.build_ybus(len(b), lh)
    v = res["V (pu)"].to_numpy(float)
    part = 1 - np.divide(harmonics.size(b), b["Pd"], out=np.zeros(len(b)), where=b["Pd"] > 0)
    bs = b["Bs"].to_numpy(float)
    Y[np.diag_indices(len(b))] += (1j * np.where(bs > 0, h * bs, bs / h)
                                   + part * (b["Pd"] - 1j * b["Qd"] / h) / v ** 2)
    for i in np.flatnonzero(b["Type"] != "PQ"):
        Y[i, i] += 1 / (0.1 * 0.2 + 1j * h * 0.2)        # x''d 0.2 on the base, R = 0.1 X
    return Y


def test_case30_matches_a_dense_solve():
    b, l, res = case30({25: 1.0, 7: 0.5})
    assert (b["Qd"] >= 0).all()
    net = harmonics.Net(b, l, res, 100.0)
    out = harmonics.study(b, l, res, 100.0, np.full(30, 33.0))
    for j, h in ((0, 5), (1, 7), (6, 23)):
        seq = 1 if h % 6 == 1 else -1
        v = np.linalg.solve(dense(b, l, res, h, seq), net.injected(h))
        assert out["vh"][:, j] == pytest.approx(100 * np.abs(v) / res["V (pu)"], rel=1e-8)
    assert out["summary"]["worst_bus"] == int(np.argmax(out["thd"] / out["limit_thd"])) + 1
    assert out["ok"].tolist() == ((out["thd"] <= 5) & (out["worst_vh"] <= 3)).tolist()


def test_two_converters_add_as_phasors():
    b, l, res = case30({25: 1.0, 7: 0.5})
    both = harmonics.Net(b, l, res, 100.0).solve(5)[0]
    alone = []
    for i, share in ((25, 1.0), (7, 0.5)):
        bb, ll, rr = case30({i: share})
        net = harmonics.Net(bb, ll, rr, 100.0)
        # the other bus's load is all passive here, so use the first net's matrix
        alone.append(harmonics._lu(harmonics.Net(b, l, res, 100.0).ybus(5, -1)).solve(
            net.injected(5)))
    assert both == pytest.approx(alone[0] + alone[1], rel=1e-9)


def test_branches_out_of_service_carry_nothing():
    c = formats.read_matpower((DATA / "case30.m").read_text())
    bus, lines = c["bus"].copy(), c["lines"].copy()
    bus["Conv"] = 0.0
    bus.loc[bus.index[25], "Conv"] = bus["Pd"].iloc[25]
    lines["InService"] = 1
    lines.loc[lines.index[0], "InService"] = 0
    b, l, res = solved(bus, lines)
    out = harmonics.study(b, l, res, 100.0, np.full(30, 33.0))
    assert out["ih"].shape == (len(l), 16)
    assert out["i_rms"][0] == 0 and out["dir"][0] == 0 and out["i1"][0] == 0
    assert (out["i_rms"][1:] > 0).sum() >= 35


def test_no_converter_says_so():
    b, l, res = case30()
    out = harmonics.study(b, l, res, 100.0, np.full(30, 33.0))
    assert out["orders"] == [] and out["summary"]["verdict"] == "none"
    assert (out["thd"] == 0).all() and out["ok"].all()
    assert out["vh"].shape == (30, 0)


# ---------------------------------------------------------------- problems
def test_problems_in_the_converter_data():
    bus = pd.DataFrame({"Type": ["Slack", "PQ", "PQ"], "Pd": [0.0, 0.2, 0.2],
                        "Conv": [0.0, 0.3, 0.1], "Pulse": [None, 6, 18]})
    probs = harmonics.check(bus)
    assert len(probs) == 2
    assert "cannot be more than Pd (bus rows 2)" in probs[0]
    assert "Pulse must be 6 or 12 (bus rows 3)" in probs[1]
    bus["Conv"] = ["", "big", -1]
    assert "must be a number of 0 or more (bus rows 2, 3)" in harmonics.check(bus)[0]
    assert harmonics.check(bus.drop(columns=["Conv"])) == []


# --------------------------------------------------------------------- API
def api_case30(**cols):
    c = formats.read_matpower((DATA / "case30.m").read_text())
    bus = c["bus"].copy()
    for k, v in cols.items():
        bus[k] = v
    return {"bus": to_json(bus), "lines": to_json(c["lines"]),
            "settings": dict(CFG, base=c["base"])}


def conv_at(i, share=1.0):
    c = formats.read_matpower((DATA / "case30.m").read_text())
    conv = [0.0] * 30
    conv[i] = share * float(c["bus"]["Pd"].iloc[i])
    return conv


def test_api_harmonics_on_case30():
    case = api_case30(Conv=conv_at(25))
    r = client.post("/api/harmonics", json={"case": case})
    assert r.status_code == 200
    j = r.json()
    b, l, res = case30({25: 1.0})
    kv = np.array([row["kV"] for row in j["buses"]])
    assert set(kv) == {135.0}                       # the file's base kV, not the default
    want = harmonics.study(b, l, res, 100.0, kv)
    assert j["orders"] == SIX and j["scan"] is None and j["freq"] == 50
    assert [row["THD (%)"] for row in j["buses"]] == pytest.approx(want["thd"], rel=1e-6)
    assert j["buses"][25]["Largest"] == want["worst_h"][25]
    assert j["buses"][25]["OK"] is False and j["buses"][0]["OK"] is True
    assert j["buses"][0]["Limit (%)"] == 2.5 and j["buses"][0]["Limit one (%)"] == 1.5
    assert np.array(j["vh"]).shape == (30, 16)
    assert len(j["branches"]["i_rms"]) == len(case["lines"]) == len(j["branches"]["dir"])
    assert np.array(j["branches"]["ih"]).shape == (len(case["lines"]), 16)
    assert j["summary"]["verdict"] == "over" and j["summary"]["worst_bus"] == 26
    assert j["converters"] == [pytest.approx(want["converters"][0], rel=1e-6)]
    # the load flow ignores the converter column
    assert client.post("/api/loadflow", json=case).json()["res"] == \
        client.post("/api/loadflow", json=api_case30()).json()["res"]


def test_api_harmonics_scan_and_nominal_voltage():
    case = api_case30(Conv=conv_at(25), kV=None)
    j = client.post("/api/harmonics", json={"case": case, "scan": 26, "kv": 11}).json()
    assert j["buses"][0]["Limit (%)"] == 5 and j["buses"][0]["kV"] == 11
    s = j["scan"]
    assert len(s["h"]) == len(s["z_ohm"]) == 491 and "bus 26" in s["words"].lower()
    auto = client.post("/api/harmonics", json={"case": case, "scan": 0, "kv": 11}).json()
    assert auto["scan"]["bus"] == auto["summary"]["worst_bus"] == 26 and s["bus"] == 26
    assert auto["scan"]["z_ohm"] == s["z_ohm"]
    none = client.post("/api/harmonics", json={"case": api_case30(), "scan": 0}).json()
    assert none["scan"]["bus"] == 1


def test_api_harmonics_without_a_converter():
    j = client.post("/api/harmonics", json={"case": api_case30()}).json()
    assert j["summary"]["verdict"] == "none" and j["orders"] == [] and j["converters"] == []
    assert all(row["THD (%)"] == 0 and row["Largest"] is None for row in j["buses"])


def test_api_harmonics_problems():
    conv = conv_at(25, 2.0)
    r = client.post("/api/harmonics", json={"case": api_case30(Conv=conv)})
    assert r.status_code == 422 and "cannot be more than Pd" in r.json()["problems"][0]
    r = client.post("/api/harmonics?soft=true", json={"case": api_case30(), "scan": 99})
    assert r.status_code == 200 and "there is no bus 99" in r.json()["problems"][0]
    r = client.post("/api/harmonics", json={"case": api_case30(Conv=conv_at(25), Pulse=18)})
    assert r.status_code == 422 and "Pulse must be 6 or 12" in r.json()["problems"][0]


def test_api_converter_in_actual_units_is_megawatts():
    b, l, _ = two_bus()
    cols = ["Type", "V", "Pg", "Qg", "Pd", "Qd", "Bs", "Conv", "Sk", "kV"]
    pu = {"bus": b[cols].to_dict("records"), "lines": l.to_dict("records"), "settings": CFG}
    actual = {"bus": b[cols].assign(Pd=[0.0, 20.0], Conv=[0.0, 20.0]).to_dict("records"),
              "lines": l.assign(X=0.1 * 11 ** 2 / 100).to_dict("records"),
              "settings": dict(CFG, units="actual")}
    a = client.post("/api/harmonics", json={"case": pu}).json()
    m = client.post("/api/harmonics", json={"case": actual}).json()
    assert m["converters"][0]["mw"] == pytest.approx(20.0) == pytest.approx(a["converters"][0]["mw"])
    assert m["buses"][1]["THD (%)"] == pytest.approx(a["buses"][1]["THD (%)"], rel=1e-9)


def test_api_harmonics_use_the_banks_where_the_load_flow_left_them():
    bank = [0.0] * 30
    bank[25] = 0.2
    with_bank = client.post("/api/harmonics", json={
        "case": api_case30(Conv=conv_at(25), Bank=bank), "scan": 26}).json()
    without = client.post("/api/harmonics", json={
        "case": api_case30(Conv=conv_at(25)), "scan": 26}).json()
    assert without["scan"]["peaks"] == [] and len(with_bank["scan"]["peaks"]) >= 1
    assert with_bank["buses"][25]["THD (%)"] != pytest.approx(without["buses"][25]["THD (%)"])
