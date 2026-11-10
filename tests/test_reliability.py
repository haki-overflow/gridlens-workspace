"""Cables and reliability of supply (cables.py, reliability.py,
/api/cable(s), /api/reliability): a cable's per-unit data from its
catalogue figures, and per bus how often and how long a branch outage
leaves it without supply, before and after a UPS."""
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import cables
import formats
import gridcore
import reliability
from api.schema import to_json
from api.server import app

DATA = Path(__file__).parent / "data"
client = TestClient(app)
CFG = dict(taps=True, shunts=True, qlim=False, base=100.0, units="pu")


def prep(bus, lines):
    b, l, probs, _ = gridcore.prep_case(bus, lines, CFG, open_ok=True)
    assert not probs, probs
    return b, l


def chain(**cols):
    """Slack 1 - 2 - 3 in a row (radial), loads of 20 and 30 MW at 2 and 3."""
    bus = pd.DataFrame({"Type": ["Slack", "PQ", "PQ"], "V": 1.0, "Pg": 0.0, "Qg": 0.0,
                        "Pd": [0.0, 0.2, 0.3], "Qd": [0.0, 0.05, 0.1], "Bs": 0.0})
    lines = pd.DataFrame({"From": [1, 2], "To": [2, 3], "R": 0.01, "X": 0.05, "B": 0.0, "Tap": 1.0})
    for k, v in cols.items():
        (bus if k == "Ups" else lines)[k] = v
    return prep(bus, lines)


# ------------------------------------------------------------------ cables
def test_cable_per_unit_from_the_catalogue_figures():
    kv, r, x, c, amps = cables.TYPES["11 kV 3-core 185 mm2"]
    out = cables.params("11 kV 3-core 185 mm2", 2.0, 11.0, base=100.0)
    z = 11.0 ** 2 / 100.0
    assert out["R"] == pytest.approx(2 * r / z)
    assert out["X"] == pytest.approx(2 * x / z)
    assert out["B"] == pytest.approx(2 * math.pi * 50 * c * 1e-6 * 2 * z)
    assert out["Rate"] == pytest.approx(math.sqrt(3) * 11 * amps / 1000)   # 6.48 MVA
    assert out["X"] / out["R"] == pytest.approx(x / r)


def test_cable_in_actual_units_and_at_60_hz():
    out = cables.params("33 kV 3-core 240 mm2", 5.0, 33.0, units="actual", freq=60.0)
    assert out["R"] == pytest.approx(5 * 0.098)                 # ohm, not scaled by f
    assert out["X"] == pytest.approx(5 * 0.110 * 60 / 50)       # ohm at 60 Hz
    assert out["B"] == pytest.approx(2 * math.pi * 60 * 0.26 * 5)   # uS


def test_cable_problems_and_notes():
    with pytest.raises(ValueError, match="no type"):
        cables.params("nope", 1, 11)
    with pytest.raises(ValueError, match="length"):
        cables.params("11 kV 3-core 185 mm2", 0, 11)
    assert cables.notes("11 kV 3-core 185 mm2", 33.0)
    assert not cables.notes("11 kV 3-core 185 mm2", 11.0)


def test_api_cable_and_library():
    types = client.get("/api/cables").json()["types"]
    assert [t["name"] for t in types] == list(cables.TYPES)
    j = client.post("/api/cable", json={"type": types[2]["name"], "km": 2, "kv": 33}).json()
    assert j["R"] == pytest.approx(cables.params(types[2]["name"], 2, 33)["R"]) and j["notes"]
    assert client.post("/api/cable", json={"type": "x", "km": 1, "kv": 11}).status_code == 422


def test_a_cable_is_a_line_to_the_load_flow():
    bus = pd.DataFrame({"Type": ["Slack", "PQ"], "V": 1.0, "Pg": 0.0, "Qg": 0.0,
                        "Pd": [0.0, 0.05], "Qd": [0.0, 0.02], "Bs": 0.0})
    p = cables.params("11 kV 3-core 300 mm2", 3, 11)
    lines = pd.DataFrame({"From": [1], "To": [2], "R": p["R"], "X": p["X"], "B": p["B"],
                          "Tap": 1.0, "Rate": p["Rate"]})
    r1 = gridcore.loadflow(*prep(bus, lines), "Newton-Raphson", 1e-10)[0]
    r2 = gridcore.loadflow(*prep(bus, lines.assign(Kind="cable")), "Newton-Raphson", 1e-10)[0]
    assert np.array_equal(r1["V (pu)"], r2["V (pu)"])


# -------------------------------------------------------------- reliability
def test_radial_chain_by_hand():
    out = reliability.study(*chain())
    lam, r = reliability.DEFAULTS["line"]
    b = out["buses"]
    # bus 2 is lost when 1-2 fails, bus 3 when either fails
    assert b["Failures (/yr)"].tolist() == pytest.approx([0, lam, 2 * lam])
    assert b["Without supply (h/yr)"].tolist() == pytest.approx([0, lam * r, 2 * lam * r])
    assert b["ENS (MWh/yr)"].tolist() == pytest.approx([0, 20 * lam * r, 30 * 2 * lam * r])
    assert out["summary"]["ens_mwh"] == pytest.approx(20 * lam * r + 60 * lam * r)
    assert out["summary"]["worst_bus"] == 3
    assert b["Availability (%)"][2] == pytest.approx(100 * (1 - 2 * lam * r / 8760))
    first = out["outages"].iloc[0]                  # 1-2 costs the most: both loads
    assert (first["From"], first["To"], first["Buses lost"]) == (1, 2, "2, 3")


def test_ups_carries_the_short_outages():
    out = reliability.study(*chain(Ups=[0.0, 0.0, 8.0], Fail=[0.5, 1.0], Repair=[8.0, 16.0]))
    b = out["buses"].iloc[2]
    assert b["Failures (/yr)"] == pytest.approx(1.5)
    assert b["Reaching load (/yr)"] == pytest.approx(0.5 * math.exp(-1) + 1.0 * math.exp(-0.5))
    assert b["Load out (h/yr)"] == pytest.approx(0.5 * 8 * math.exp(-1) + 16 * math.exp(-0.5))
    assert b["Without supply (h/yr)"] == pytest.approx(0.5 * 8 + 16)
    assert out["buses"]["Load out (h/yr)"][1] == pytest.approx(4.0)     # no UPS at bus 2


def test_defaults_by_kind_and_given_values():
    _, l = chain(Kind=["cable", "trafo"])
    fail, rep = reliability.rates(l)
    assert (fail.tolist(), rep.tolist()) == ([reliability.DEFAULTS["cable"][0],
                                              reliability.DEFAULTS["trafo"][0]],
                                             [reliability.DEFAULTS["cable"][1],
                                              reliability.DEFAULTS["trafo"][1]])
    _, l = chain(Kind=["cable", "dc?"], Fail=[np.nan, 2.0], Repair=[5.0, np.nan])
    fail, rep = reliability.rates(l)
    assert fail.tolist() == [0.1, 2.0] and rep.tolist() == [5.0, 8.0]


def test_a_ring_loses_nothing_and_zero_rate_never_fails():
    bus = pd.DataFrame({"Type": ["Slack", "PQ", "PQ"], "V": 1.0, "Pg": 0.0, "Qg": 0.0,
                        "Pd": [0.0, 0.2, 0.3], "Qd": 0.0, "Bs": 0.0})
    lines = pd.DataFrame({"From": [1, 2, 3], "To": [2, 3, 1], "R": 0.01, "X": 0.05, "B": 0.0,
                          "Tap": 1.0, "Fail": [0.5, 0.5, 0.0]})
    out = reliability.study(*prep(bus, lines))
    assert len(out["outages"]) == 2 and out["summary"]["ens_mwh"] == 0
    assert "None of the 2" in out["summary"]["words"]


def test_the_relays_act_after_an_outage():
    # two parallel paths to bus 3; each alone is rated below the load, so
    # losing one trips the other and bus 3 is lost by either
    bus = pd.DataFrame({"Type": ["Slack", "PQ", "PQ"], "V": 1.0, "Pg": 0.0, "Qg": 0.0,
                        "Pd": [0.0, 0.0, 0.6], "Qd": 0.0, "Bs": 0.0})
    lines = pd.DataFrame({"From": [1, 1, 2], "To": [3, 2, 3], "R": 0.01, "X": 0.05, "B": 0.0,
                          "Tap": 1.0, "Rate": [40.0, 0.0, 40.0]})
    out = reliability.study(*prep(bus, lines))
    o = out["outages"].set_index("Branch")
    assert o.loc[1, "Buses lost"] == "3" and o.loc[1, "Trips"] == 1
    assert o.loc[3, "Buses lost"] == "3" and o.loc[2, "Buses lost"] == "2, 3"   # 2 cut off, 3 tripped


def test_an_overload_in_the_case_as_given_does_not_trip_by_itself():
    bus = pd.DataFrame({"Type": ["Slack", "PQ"], "V": 1.0, "Pg": 0.0, "Qg": 0.0,
                        "Pd": [0.0, 0.5], "Qd": 0.0, "Bs": 0.0})
    lines = pd.DataFrame({"From": [1, 1], "To": [2, 2], "R": 0.01, "X": 0.05, "B": 0.0,
                          "Tap": 1.0, "Rate": [20.0, 0.0]})
    out = reliability.study(*prep(bus, lines))
    assert out["over"].tolist() == [0] and not len(out["dark"])
    assert "branch(es) 1" in out["summary"]["words"]
    # losing the unrated line puts all 50 MW on the rated one: it trips
    assert out["outages"].set_index("Branch").loc[2, "Buses lost"] == "2"


def test_problems():
    bus = pd.DataFrame({"Ups": [0, -1]})
    lines = pd.DataFrame({"Fail": [-1, 1], "Repair": [0, ""]})
    p = reliability.check(bus, lines)
    assert any("Ups" in x and "rows 2" in x for x in p)
    assert any("Fail" in x and "rows 1" in x for x in p)
    assert any("Repair" in x and "rows 1)" in x for x in p)


def api_case30(**cols):
    c = formats.read_matpower((DATA / "case30.m").read_text())
    bus = c["bus"].copy()
    for k, v in cols.items():
        bus[k] = v
    return {"bus": to_json(bus), "lines": to_json(c["lines"]), "settings": dict(CFG, base=c["base"])}


def test_api_reliability_on_case30():
    j = client.post("/api/reliability", json=api_case30()).json()
    assert len(j["buses"]) == 30 and j["over"] == [10] and j["dark"] == []
    lost = {tuple(r["Buses lost"].split(", ")) for r in j["outages"] if r["Buses lost"]}
    assert ("26",) in lost                                    # 25-26 is radial
    assert j["lost"]["34"] == [26]
    assert j["defaults"]["cable"] == {"fail": 0.1, "repair": 72.0}
    ups = [0.0] * 30
    ups[25] = 24.0
    k = client.post("/api/reliability", json=api_case30(Ups=ups)).json()
    assert k["buses"][25]["Load out (h/yr)"] < j["buses"][25]["Load out (h/yr)"] / 10
    assert k["summary"]["ens_mwh"] < j["summary"]["ens_mwh"]


def test_api_reliability_problems():
    case = api_case30(Ups=[-1.0] * 30)
    assert client.post("/api/reliability", json=case).status_code == 422
    j = client.post("/api/reliability?soft=true", json=case).json()
    assert j["problems"][0].startswith("Reliability: Ups")


def test_excel_keeps_the_cable_and_reliability_columns():
    import excel
    b, l = chain(Ups=[0.0, 0.0, 8.0], Kind=["line", "cable"], Fail=[np.nan, 0.2], Repair=[np.nan, 48.0])
    l = l.assign(Cable=["", "11 kV 3-core 185 mm2"], Km=[np.nan, 2.0])
    back = excel.read(excel.template(dict(name="t", bus=b[["Type", "V", "Pd", "Qd", "Ups"]],
                                          lines=l[["From", "To", "R", "X", "Kind", "Cable", "Km", "Fail", "Repair"]],
                                          settings={})))
    assert back["bus"]["Ups"].tolist() == [0, 0, 8]
    assert back["lines"]["Kind"].tolist() == ["line", "cable"]
    assert back["lines"]["Cable"].iloc[1] == "11 kV 3-core 185 mm2" and back["lines"]["Repair"].iloc[1] == 48
