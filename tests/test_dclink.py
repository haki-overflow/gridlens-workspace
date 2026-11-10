"""HVDC links (dclink.py): the converter equations against values worked by
hand, the limits (tap end stops, least firing angle), the AC/DC load flow as
a fixed point of the AC load flow and the DC equations, VSC links, the data
problems and the API."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import dclink
import formats
import gridcore
from api.schema import to_json
from api.server import app

DATA = Path(__file__).parent / "data"
CFG = dict(taps=True, shunts=True, qlim=False, base=100.0, units="pu")
client = TestClient(app)
CA, CG, D = np.cos(np.radians(15)), np.cos(np.radians(18)), dclink.XC / 2


# ---------------------------------------------------------- the converters
def test_lcc_at_rated_power_and_voltage():
    c = dclink.lcc(1.0, 0.0, 1.0, 1.0)
    assert c["id"] == pytest.approx(1) and c["vd_i"] == pytest.approx(1) and c["vd_r"] == pytest.approx(1)
    assert c["tap_i"] == pytest.approx(1) and c["tap_r"] == pytest.approx(1)
    assert c["alpha"] == pytest.approx(15) and c["gamma"] == 18 and c["limited"] == ""
    # cos(phi) = cos(angle) - xc / 2: both ends draw about half the power as MVAr
    assert c["q_r"] == pytest.approx(np.tan(np.arccos(CA - D)))
    assert c["q_i"] == pytest.approx(np.tan(np.arccos(CG - D)))
    assert 0.45 < c["q_r"] < 0.6 and 0.5 < c["q_i"] < 0.65


def test_lcc_line_loss_and_current():
    c = dclink.lcc(0.8, 0.02, 1.0, 1.0)
    idc = (-1 + np.sqrt(1 + 4 * 0.02 * 0.8)) / 0.04          # (1 + r id) id = p
    assert c["id"] == pytest.approx(idc) and c["p_r"] == pytest.approx(0.8)
    assert c["p_r"] - c["p_i"] == pytest.approx(0.02 * idc ** 2)
    assert c["vd_r"] == pytest.approx(1 + 0.02 * idc)
    assert c["tap_i"] == pytest.approx((CG - D + D * idc) / CG)
    assert c["q_i"] == pytest.approx(c["p_i"] * np.tan(np.arccos(CG / (1 + D * idc / (CG - D)))))


def test_taps_take_up_the_ac_voltage():
    a, b = dclink.lcc(0.9, 0.01, 1.0, 1.0), dclink.lcc(0.9, 0.01, 0.94, 1.05)
    for c in ("id", "p_r", "p_i", "q_r", "q_i", "alpha"):
        assert b[c] == pytest.approx(a[c])
    assert b["tap_r"] == pytest.approx(a["tap_r"] / 0.94) and b["tap_i"] == pytest.approx(a["tap_i"] / 1.05)


def test_inverter_tap_at_its_end_stop_lowers_the_dc_voltage():
    c = dclink.lcc(0.9, 0.01, 1.0, 0.8)
    ki = 1 / (CG - D)
    assert c["tap_i"] == dclink.TAP_MAX and c["limited"] == ""
    assert c["vd_i"] == pytest.approx(ki * (1.15 * 0.8 * CG - D * c["id"])) and c["vd_i"] < 1
    assert c["p_r"] == pytest.approx(0.9) and c["id"] > 0.9          # more current for the same power
    assert c["vd_r"] == pytest.approx(c["vd_i"] + 0.01 * c["id"])


def test_rectifier_out_of_voltage_limits_the_power():
    c = dclink.lcc(1.0, 0.01, 0.8, 1.0)
    kr = 1 / (CA - D)
    assert c["tap_r"] == dclink.TAP_MAX and c["alpha"] == pytest.approx(5) and "rectifier" in c["limited"]
    assert c["vd_r"] == pytest.approx(kr * (1.15 * 0.8 * np.cos(np.radians(5)) - D * c["id"]))
    assert c["vd_i"] == pytest.approx(1) and c["vd_r"] == pytest.approx(1 + 0.01 * c["id"])
    assert 0 < c["p_r"] < 1.0
    assert dclink.lcc(1.0, 0.01, 0.5, 1.0)["id"] == 0                # no voltage left: it stands still


# -------------------------------------------------------- the AC/DC solve
def grid(pdc=0.5, techn="LCC", x=0.1, rate=100.0, on=1, **more):
    """Two islands: Slack 1 - line - bus 2, and Slack 3 - line - bus 4 (load);
    a DC link from bus 2 to bus 4."""
    bus = pd.DataFrame({"Type": ["Slack", "PQ", "Slack", "PQ"], "V": 1.0, "Pg": 0.0, "Qg": 0.0,
                        "Pd": [0.0, 0.1, 0.0, 0.8], "Qd": [0.0, 0.0, 0.0, 0.2], "Bs": 0.0})
    lines = pd.DataFrame({"From": [1, 3, 2], "To": [2, 4, 4], "R": [0.01, 0.01, 0.0],
                          "X": [x, 0.1, 0.0], "B": 0.0, "Tap": 1.0, "Kind": ["line", "line", "dc"],
                          "Pdc": [0, 0, pdc], "Tech": ["", "", techn], "Rate": [0, 0, rate],
                          "InService": [1, 1, on], **more})
    return bus, lines


def solved(bus, lines, cfg=CFG):
    b, l, probs, notes = gridcore.prep_case(bus, lines, cfg)
    assert not probs, probs
    return b, l, gridcore.loadflow(b, l, "Newton-Raphson", 1e-10)


def test_prep_takes_the_link_out_of_the_ac_network():
    b, l, probs, notes = gridcore.prep_case(*grid(), CFG)
    assert not probs                                   # R = X = 0 on the link is fine
    assert l["InService"].tolist() == [1, 1, 0] and l["DcOn"].tolist() == [0, 0, 1]
    assert l["DcRate"].iloc[2] == 1.0 and dclink.present(l)
    assert any("2 islands" in n for n in notes)        # the link does not join them
    assert not any("out of service" in n for n in notes)


def test_ac_dc_load_flow_is_a_fixed_point():
    b, l, out = solved(*grid())
    res, flows, ok = out[:3]
    assert ok
    op = dclink.points(l, res["V (pu)"].to_numpy())[0]
    c = op["lcc"]
    assert op["p_from"] == pytest.approx(0.5) and op["p_to"] == pytest.approx(-(0.5 - 0.01 * c["id"] ** 2))
    assert op["q_from"] > 0.2 and op["q_to"] > 0.2      # both ends draw MVAr
    # the AC load flow with the converters as those loads gives the same voltages
    plain = gridcore._ac_loadflow(dclink.fold(b, l, [op]), l, "Newton-Raphson", 1e-10)[0]
    assert res["V (pu)"].to_numpy() == pytest.approx(plain["V (pu)"].to_numpy(), abs=1e-9)
    row = flows.iloc[2]
    assert row["P_ij"] == pytest.approx(0.5) and row["P_ji"] == pytest.approx(op["p_to"])
    assert row["Q_ij"] == pytest.approx(op["q_from"]) and row["Loss_P"] == pytest.approx(op["loss"])
    # the Slack of each island sees its end: bus 1 feeds the link, bus 3 is relieved by it
    assert res["P_inj"].iloc[0] > 0.6 and res["P_inj"].iloc[2] < 0.35
    assert gridcore.line_loading(flows, l, 100.0)["Loading (%)"].iloc[2] == pytest.approx(50)


def test_weak_ac_side_at_a_limit_still_closes():
    b, l, out = solved(*grid(pdc=0.9, x=0.22))
    res, _, ok = out[:3]
    v = res["V (pu)"].to_numpy()
    assert ok and v[1] < 0.86
    op = dclink.points(l, v)[0]
    # feeding the voltages straight back swings between two states here; Newton finds the
    # point between them: the tap at its end stop, the firing angle part of the way down
    assert op["lcc"]["tap_r"] == dclink.TAP_MAX and 5 < op["lcc"]["alpha"] < 15
    assert op["lcc"]["limited"] == "" and op["p_from"] == pytest.approx(0.9)
    plain = gridcore._ac_loadflow(dclink.fold(b, l, [op]), l, "Newton-Raphson", 1e-10)[0]
    assert v == pytest.approx(plain["V (pu)"].to_numpy(), abs=1e-7)


def test_power_the_other_way():
    b, l, out = solved(*grid(pdc=-0.3))
    op = dclink.points(l, out[0]["V (pu)"].to_numpy())[0]
    assert op["send"] == 4 and op["receive"] == 2
    assert op["p_to"] == pytest.approx(0.3) and -0.3 < op["p_from"] < -0.29


def test_link_out_of_service_does_nothing():
    b, l, out = solved(*grid(on=0))
    assert not dclink.present(l) and out[1]["P_ij"].iloc[2] == 0
    assert out[0]["P_inj"].iloc[0] == pytest.approx(0.1, abs=2e-3)


def test_vsc_link_feeds_reactive_power_and_loses_two_percent():
    b, l, out = solved(*grid(techn="VSC", Qf=[0, 0, 0.1], Qt=[0, 0, 0.2], DcLoss=[0, 0, 2.0]))
    op = dclink.points(l)[0]
    assert op["p_from"] == 0.5 and op["p_to"] == pytest.approx(-(0.5 - 0.01 - 0.02 * 0.25))
    assert op["q_from"] == -0.1 and op["q_to"] == -0.2
    lcc_v = solved(*grid())[2][0]["V (pu)"].to_numpy()
    assert out[0]["V (pu)"].iloc[1] > lcc_v[1] and out[0]["V (pu)"].iloc[3] > lcc_v[3]


def test_studies_hold_the_link_as_loads():
    bus, lines = grid()
    extra = pd.DataFrame({"From": [1], "To": [2], "R": [0.01], "X": [0.1], "B": 0.0, "Tap": 1.0,
                          "Kind": ["line"], "Pdc": [0], "Tech": [""], "Rate": [0], "InService": [1]})
    b, l, probs, _ = gridcore.prep_case(bus, pd.concat([lines, extra], ignore_index=True), CFG)
    assert not probs
    out = gridcore.run_study(b, l, "Newton-Raphson", 1e-8, 100.0, 0.9, 1.1)
    assert out["ok"] and out["dc"][0]["p_from_mw"] == pytest.approx(50)
    assert out["load"] == pytest.approx(90)                 # the case's own load, the link not counted
    assert out["cmp"]["Converged"].all()
    n1 = out["n1"]
    assert not n1["Outage"].astype(str).str.contains("2-4").any()   # the link is not an AC outage
    assert len(n1) == 3 and (n1["Status"] != "FAILED").all()
    # the outages were solved with the link's 50 MW and its MVAr drawn at bus 2
    held = dclink.held(b, l, out["res"])
    assert held["Pd"].iloc[1] == pytest.approx(0.6) and held["Qd"].iloc[1] > 0.2


def test_problems_in_the_link_data():
    def probs(**kw):
        return gridcore.prep_case(*grid(**kw), CFG)[2]
    assert "Tech must be LCC or VSC (branch rows 3)" in probs(techn="MMC")[0]
    assert "above the rating" in probs(pdc=1.2)[0]
    assert "above the rating" in probs(techn="VSC", pdc=0.9, Qf=[0, 0, 0.6])[0]
    assert "DcLoss must be from 0 to 20" in probs(DcLoss=[0, 0, 50])[0]
    bus, lines = grid()
    lines.loc[2, "To"] = 2
    assert "two different buses" in gridcore.prep_case(bus, lines, CFG)[2][0]
    lines.loc[2, "To"] = 4
    lines["Pdc"] = ["", "", "lots"]
    assert "Pdc must be a number" in gridcore.prep_case(bus, lines, CFG)[2][0]


def test_no_rate_takes_the_set_point_as_the_rating():
    b, l, out = solved(*grid(rate=0))
    assert l["DcRate"].iloc[2] == 0.5
    assert dclink.points(l)[0]["lcc"]["id"] == pytest.approx(dclink.lcc(1.0, 0.01, 1, 1)["id"])


# --------------------------------------------------------------------- API
def api_case(**kw):
    bus, lines = grid(**kw)
    return {"bus": to_json(bus), "lines": to_json(lines), "settings": CFG}


def test_api_loadflow_reports_the_link():
    j = client.post("/api/loadflow", json=api_case()).json()
    assert j["ok"] and len(j["dc"]) == 1
    d = j["dc"][0]
    assert d["k"] == 2 and d["tech"] == "LCC" and d["send"] == 2 and d["receive"] == 4
    assert d["p_from_mw"] == pytest.approx(50) and 49 < d["p_to_mw"] < 50
    assert d["alpha"] == pytest.approx(15) and d["limited"] == "" and d["loss_mw"] == pytest.approx(
        d["p_from_mw"] - d["p_to_mw"])
    assert j["flows"][2]["P_ij"] == pytest.approx(0.5) and j["loading"][2] == pytest.approx(50)
    assert "dc" not in client.post("/api/loadflow", json=api_case(on=0)).json()


def test_api_study_and_cascade_with_a_link():
    case = api_case()
    s = client.post("/api/study", json=case)
    assert s.status_code == 200 and s.json()["dc"][0]["p_from_mw"] == pytest.approx(50)
    c = client.post("/api/cascade", json=case).json()
    assert c["open"] == []                                   # a running link is not an open breaker
    assert c["steps"][0]["flows"][2]["P_ij"] == pytest.approx(0.5)
    live = client.post("/api/loadflow", json=case).json()
    assert [r["V (pu)"] for r in c["steps"][0]["res"]] == pytest.approx(
        [r["V (pu)"] for r in live["res"]], abs=1e-8)
    assert client.post("/api/validate?open_ok=true", json=case).json()["problems"] == []
    assert client.post("/api/timeline", json=case).json()["rows"][0]["ok"]


def test_api_link_in_actual_units_is_megawatts():
    bus, lines = grid()
    bus = bus.assign(kV=110.0, Pd=bus["Pd"] * 100, Qd=bus["Qd"] * 100)
    lines = lines.assign(R=lines["R"] * 121, X=lines["X"] * 121, Pdc=[0, 0, 50.0])
    actual = {"bus": to_json(bus), "lines": to_json(lines), "settings": dict(CFG, units="actual")}
    a = client.post("/api/loadflow", json=actual).json()
    p = client.post("/api/loadflow", json=api_case()).json()
    assert a["dc"][0]["p_from_mw"] == pytest.approx(50)
    assert [r["V (pu)"] for r in a["res"]] == pytest.approx([r["V (pu)"] for r in p["res"]], abs=1e-9)


def test_case30_with_a_link_between_two_of_its_buses():
    c = formats.read_matpower((DATA / "case30.m").read_text())
    link = {"From": 2, "To": 30, "R": 0, "X": 0, "B": 0, "Tap": 1, "Kind": "dc", "Pdc": 0.1, "Rate": 20}
    lines = pd.concat([c["lines"], pd.DataFrame([link])], ignore_index=True)
    b, l, out = solved(c["bus"], lines)
    plain = solved(c["bus"], c["lines"])[2]
    assert out[2] and len(out[1]) == len(lines)
    # 10 MW arrive at bus 30 (it has 10.6 MW of load), drawing MVAr there: the voltage moves
    assert out[1]["P_ji"].iloc[-1] == pytest.approx(-0.1, abs=2e-3)
    assert abs(out[0]["V (pu)"].iloc[29] - plain[0]["V (pu)"].iloc[29]) > 1e-3
