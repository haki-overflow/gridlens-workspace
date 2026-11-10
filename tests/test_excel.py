"""Excel case template (excel.py): a case written to .xlsx and read back is
the same case (same load flow), bus numbers that are not 1..N survive the
trip, and a badly filled workbook gets a plain-language error."""
import io

import numpy as np
import pandas as pd
import pytest
from openpyxl import load_workbook

import excel
import formats
import gridcore
from pathlib import Path

DATA = Path(__file__).parent / "data"
CFG = dict(qlim=False, taps=True, shunts=True, base=100.0, units="pu")


def volts(bus, lines, base=100.0):
    b, l, probs, _ = gridcore.prep_case(bus, lines, dict(CFG, base=base))
    assert not probs, probs
    res, _, ok, *_ = gridcore.loadflow(b, l, "Newton-Raphson", 1e-10)
    assert ok
    return res["V (pu)"].to_numpy(), res["Angle (deg)"].to_numpy()


def test_the_blank_template_is_the_demo_and_solves_the_same():
    c = excel.read(excel.template())
    assert c["name"] == "5-bus (demo)" and c["base"] == 100 and c["settings"]["units"] == "pu"
    bus, lines = gridcore.CASES["5-bus (demo)"]
    for a, b in zip(volts(c["bus"], c["lines"]), volts(bus, lines)):
        assert np.array_equal(a, b)


def test_sheets_headers_and_choices():
    wb = load_workbook(io.BytesIO(excel.template()))
    assert wb.sheetnames == ["Settings", "Buses", "Branches", "Read me"]
    head = [c.value for c in wb["Buses"][1]]
    assert head[:3] == ["Num", "Name", "Type"] and wb["Buses"]["C1"].comment is not None
    assert any("Slack,PV,PQ" in dv.formula1 for dv in wb["Buses"].data_validations.dataValidation)


def test_matpower_case_with_its_own_bus_numbers_round_trips():
    c = formats.read_case("case118.m", (DATA / "case118.m").read_text())
    c["bus"]["Num"] = c["bus"]["Num"] * 10           # numbers far from the rows
    data = excel.template(dict(name="case118", bus=c["bus"], lines=c["lines"],
                               settings=dict(base=c["base"], units="pu")))
    wb = load_workbook(io.BytesIO(data))
    assert wb["Branches"]["A2"].value == c["bus"]["Num"][c["lines"]["From"][0] - 1]   # written as numbers
    back = excel.read(data)
    assert list(back["lines"]["From"]) == list(c["lines"]["From"])
    for a, b in zip(volts(back["bus"], back["lines"], back["base"]), volts(c["bus"], c["lines"], c["base"])):
        assert np.abs(a - b).max() < 1e-12


def test_tap_changer_bus_is_written_and_read_as_a_number():
    bus = pd.DataFrame({"Num": [5, 7], "Type": ["Slack", "PQ"], "V": 1.0, "Pd": [0, 0.5]})
    lines = pd.DataFrame({"From": [1], "To": [2], "R": 0.01, "X": 0.1, "Ctrl": [2], "Vref": [1.0],
                          "Kind": ["trafo"]})
    data = excel.template(dict(name="t", bus=bus, lines=lines, settings={}))
    wb = load_workbook(io.BytesIO(data))
    head = [c.value for c in wb["Branches"][1]]
    assert wb["Branches"].cell(2, head.index("Ctrl") + 1).value == 7
    assert excel.read(data)["lines"]["Ctrl"].tolist() == [2]


def workbook(edit):
    wb = load_workbook(io.BytesIO(excel.template()))
    edit(wb)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


@pytest.mark.parametrize("edit, says", [
    (lambda wb: wb.remove(wb["Branches"]), "no 'Branches' sheet"),
    (lambda wb: wb["Buses"].cell(1, 3, "Kind of bus"), r"needs the column\(s\) Type"),
    (lambda wb: wb["Branches"].cell(3, 2, 99), "To must be a bus number"),
    (lambda wb: wb["Buses"].cell(3, 1, 1), "repeated: 1"),
    (lambda wb: wb["Settings"].cell(3, 2, "MW"), "Units must be pu or actual"),
])
def test_badly_filled_workbooks_say_what_is_wrong(edit, says):
    with pytest.raises(ValueError, match=says):
        excel.read(workbook(edit))


def test_not_a_workbook():
    with pytest.raises(ValueError, match="not an Excel workbook"):
        excel.read(b"Type,V\nSlack,1\n")


def test_a_word_in_a_number_column_is_left_for_validation():
    c = excel.read(workbook(lambda wb: wb["Buses"].cell(3, 6, "lots")))   # Pd of bus 2
    probs = gridcore.prep_case(c["bus"], c["lines"], CFG)[2]
    assert any("Pd" in p and "not a number" in p for p in probs)


def test_empty_rows_are_skipped_and_types_are_tidied():
    def edit(wb):
        wb["Buses"].insert_rows(3)
        wb["Buses"].cell(4, 3, "pv")
    c = excel.read(workbook(edit))
    assert len(c["bus"]) == 5 and c["bus"]["Type"][1] == "PV"


# ------------------------------------------------------------------- API
import base64  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

from api.server import app  # noqa: E402

client = TestClient(app)


def test_api_template_export_and_import_round_trip():
    r = client.get("/api/template.xlsx")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.openxml")
    assert "gridlens-template.xlsx" in r.headers["content-disposition"]
    case = client.get("/api/case/IEEE 14-bus").json()
    case["settings"]["freq"] = 60.0
    x = client.post("/api/export.xlsx", json=case)
    assert x.status_code == 200 and 'filename="IEEE_14-bus.xlsx"' in x.headers["content-disposition"]
    back = client.post("/api/import", json={"filename": "IEEE_14-bus.xlsx",
                                            "data": base64.b64encode(x.content).decode()}).json()
    assert back["problems"] == [] and back["name"] == "IEEE 14-bus"
    assert back["settings"]["freq"] == 60.0 and back["settings"]["taps"]
    assert len(back["bus"]) == len(case["bus"]) and len(back["lines"]) == len(case["lines"])
    a = client.post("/api/loadflow", json={**case, "settings": back["settings"]}).json()["res"]
    b = client.post("/api/loadflow", json={**back, "settings": back["settings"]}).json()["res"]
    assert a == b


def test_api_bad_workbook_is_a_422():
    r = client.post("/api/import", json={"filename": "x.xlsx", "data": base64.b64encode(b"nope").decode()})
    assert r.status_code == 422 and "not an Excel workbook" in r.json()["problems"][0]


def test_converter_columns_survive_the_trip():
    bus, lines = gridcore.CASES["5-bus (demo)"]
    bus = bus.assign(Conv=[0.0, 0.1, 0.0, 0.0, 0.0], Pulse=[None, 12, None, None, None])
    raw = excel.template({"name": "c", "bus": bus.to_dict("records"),
                          "lines": lines.to_dict("records"), "settings": CFG})
    head = [c.value for c in load_workbook(io.BytesIO(raw))["Buses"][1]]
    assert head.index("Conv") + 1 == head.index("Pulse") and "Motor" not in head
    back = excel.read(raw)["bus"]
    assert back["Conv"].tolist() == [0.0, 0.1, 0.0, 0.0, 0.0] and back["Pulse"].iloc[1] == 12


def test_dc_link_columns_survive_the_trip():
    bus, lines = gridcore.CASES["5-bus (demo)"]
    link = {"From": 2, "To": 5, "R": 0, "X": 0, "B": 0, "Kind": "dc", "Pdc": 0.1, "Tech": "VSC", "Rate": 20}
    lines = pd.concat([lines, pd.DataFrame([link])], ignore_index=True)
    raw = excel.template({"name": "c", "bus": bus.to_dict("records"),
                          "lines": lines.to_dict("records"), "settings": CFG})
    back = excel.read(raw)["lines"]
    last = back.iloc[-1]
    assert last["Kind"] == "dc" and last["Tech"] == "VSC" and last["Pdc"] == 0.1 and last["Rate"] == 20
    assert not np.array_equal(volts(bus, back)[0], volts(*gridcore.CASES["5-bus (demo)"])[0])
