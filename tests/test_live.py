"""Live mode: /api/loadflow is the load flow of /api/study and nothing else,
so it must give the same numbers, refuse the same bad data and be quick
enough to run again after every edit (the gate: case2383wp in under 200 ms)."""
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.server import app
from gridcore import CASES

DATA = Path(__file__).parent / "data"
client = TestClient(app)


def preset(name, **settings):
    c = client.get(f"/api/case/{name}").json()
    c["settings"].update(settings)
    return c


def imported(name):
    r = client.post("/api/import", json={"filename": f"{name}.m",
                                         "text": (DATA / f"{name}.m").read_text()})
    assert r.status_code == 200, r.text
    return {k: r.json()[k] for k in ("bus", "lines", "settings")}


def live(case):
    r = client.post("/api/loadflow", json=case)
    assert r.status_code == 200, r.text
    return r.json()


def same_as_study(case):
    out, study = live(case), client.post("/api/study", json=case).json()
    assert out["res"] == study["res"] and out["flows"] == study["flows"]
    assert out["ok"] == study["ok"] and out["iterations"] == study["its"]
    assert out["loss_mw"] == study["loss"] and out["base"] == study["base"]
    assert out["loading"] == [row["Loading (%)"] for row in study["loading"]]
    return out


@pytest.mark.parametrize("name", list(CASES))
@pytest.mark.parametrize("settings", [{}, {"qlim": True}, {"method": "Fast Decoupled"},
                                      {"taps": True, "shunts": True}])
def test_same_numbers_as_the_study(name, settings):
    out = same_as_study(preset(name, **settings))
    assert out["ok"] and len(out["loading"]) == len(out["flows"])


def test_same_numbers_on_an_imported_case_with_ratings():
    out = same_as_study(imported("case30"))
    assert any(p is not None for p in out["loading"])    # case30 has ratings


def test_no_rating_gives_null_loading():
    assert live(preset("5-bus (demo)"))["loading"] == [None] * 7


def test_a_case_that_does_not_solve_is_an_answer_not_an_error():
    case = preset("5-bus (demo)")
    for row in case["bus"]:
        row["Pd"] = row["Pd"] * 20
    out = same_as_study(case)
    assert out["ok"] is False


def test_bad_data_is_a_422_with_problems():
    case = preset("5-bus (demo)")
    case["lines"][0]["To"] = 99
    r = client.post("/api/loadflow", json=case)
    assert r.status_code == 422
    assert r.json()["problems"] == client.post("/api/validate", json=case).json()["problems"]
    case = preset("5-bus (demo)")
    for row in case["bus"]:
        row["Type"] = "PQ"
    r = client.post("/api/loadflow", json=case)
    assert r.status_code == 422 and "Slack" in r.json()["problems"][0]


def test_soft_answers_bad_data_with_200_and_the_same_problems():
    case = preset("5-bus (demo)")
    case["lines"][0]["To"] = 99
    hard = client.post("/api/loadflow", json=case)
    soft = client.post("/api/loadflow?soft=true", json=case)
    assert hard.status_code == 422 and soft.status_code == 200
    assert soft.json() == hard.json() and soft.json()["problems"]
    good = preset("5-bus (demo)")
    assert client.post("/api/loadflow?soft=true", json=good).json() == live(good)


def test_gate_case2383wp_answers_in_under_200_ms():
    raw = json.dumps(imported("case2383wp"))
    best = 1e9
    for _ in range(5):
        t = time.perf_counter()
        r = client.post("/api/loadflow", content=raw,
                        headers={"content-type": "application/json"})
        best = min(best, time.perf_counter() - t)
    assert r.status_code == 200 and r.json()["ok"]
    assert best < 0.2, f"{best * 1000:.0f} ms"
