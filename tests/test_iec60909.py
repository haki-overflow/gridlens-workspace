"""Short circuit to IEC 60909 (iec60909.py): the equivalent voltage source at
the fault. Checked against closed forms on networks small enough to work by
hand, against a dense inverse built from the plain definition, and against
itself (the one-fault detail must repeat the all-bus table and obey Kirchhoff).
Not checked against IEC TR 60909-4: that document is not in the project."""
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import formats
import gridcore
import iec60909 as iec
from api.server import app

DATA = Path(__file__).parent / "data"
CFG = dict(taps=True, shunts=True, qlim=False, base=100.0, units="pu")
S3 = np.sqrt(3)
client = TestClient(app)


def case(types, branches, **bus_cols):
    """branches: (From, To, R, X[, Kind[, Rate]]) rows."""
    bus = pd.DataFrame({"Type": types, "V": 1.0, "Pg": 0.0, "Qg": 0.0, "Pd": 0.0, "Qd": 0.0,
                        "Bs": 0.0, **bus_cols})
    rows = [dict(From=r[0], To=r[1], R=r[2], X=r[3], B=0.0, Tap=1.0,
                 Kind=r[4] if len(r) > 4 else "line", Rate=r[5] if len(r) > 5 else 0.0)
            for r in branches]
    b, l, probs, _ = gridcore.prep_case(bus, pd.DataFrame(rows), CFG, open_ok=True)
    assert not probs, probs
    return b, l


def matpower(name):
    c = formats.read_matpower((DATA / f"{name}.m").read_text())
    b, l, probs, _ = gridcore.prep_case(c["bus"], c["lines"], dict(CFG, base=c["base"]))
    assert not probs, probs
    return b, l, c["base"]


def feeder_z(sk, c=1.1, base=100.0):
    """A grid connection's impedance (pu): Z = c base / Sk, X = 0.995 Z, R = 0.1 X."""
    x = 0.995 * c * base / sk
    return 0.1 * x + 1j * x


# ------------------------------------------------------------------ factors
def test_voltage_factor_by_voltage_level_and_case():
    assert list(iec.c_factor([110, 0.4], "max")) == [1.10, 1.05]
    assert list(iec.c_factor([110, 0.4], "min")) == [1.00, 0.95]
    with pytest.raises(ValueError):
        iec.c_factor([110], "typical")


def test_peak_factor_limits():
    assert iec.kappa(0) == pytest.approx(2.0)             # no resistance: the full offset
    assert iec.kappa(1e9) == pytest.approx(1.02)
    assert iec.kappa(0.1) == pytest.approx(1.02 + 0.98 * np.exp(-0.3))


def test_decay_factor_of_a_machine():
    assert iec.mu(2.0, 0.1) == 1.0                         # far from the generator
    assert iec.mu(5.0, 0.1) == pytest.approx(0.62 + 0.72 * np.exp(-0.32 * 5))
    assert iec.mu(5.0, 0.02) == pytest.approx(0.84 + 0.26 * np.exp(-0.26 * 5))
    assert iec.mu(5.0, 1.0) == pytest.approx(0.56 + 0.94 * np.exp(-0.38 * 5))
    mid = iec.mu(5.0, 0.075)                               # half way between 0.05 and 0.10 s
    assert mid == pytest.approx((iec.mu(5.0, 0.05) + iec.mu(5.0, 0.10)) / 2)
    assert np.all(np.diff(iec.mu(np.linspace(2.1, 12, 40), 0.1)) < 0)


# ------------------------------------------------------- worked by hand
def test_grid_connection_and_a_line_in_series():
    b, l = case(["Slack", "PQ"], [(1, 2, 0.02, 0.08)], Sk=[2000.0, 0])
    t, notes = iec.table(b, l, 100.0, 110.0)
    zq, zl = feeder_z(2000.0), 0.02 + 0.08j
    ib = 100 / (S3 * 110)
    assert t["Ik3 (kA)"][0] == pytest.approx(1.1 / abs(zq) * ib)
    # the fault power that was entered (X = 0.995 Z with R = 0.1 X is the standard's rounding)
    assert t["Sk (MVA)"][0] == pytest.approx(2000.0, rel=1e-4)
    assert t["Ik3 (kA)"][1] == pytest.approx(1.1 / abs(zq + zl) * ib)
    z = zq + zl                                             # a series path: 20 Hz gives R / X exactly
    assert t["R/X"][1] == pytest.approx(z.real / z.imag)
    assert t["ip (kA)"][1] == pytest.approx(iec.kappa(z.real / z.imag) * np.sqrt(2) * t["Ik3 (kA)"][1])
    assert t["Ib (kA)"][1] == pytest.approx(t["Ik3 (kA)"][1])     # a grid does not decay
    assert t["Ik2 (kA)"][1] == pytest.approx(S3 / 2 * t["Ik3 (kA)"][1])
    assert not notes


def test_minimum_case_only_changes_the_source_voltage():
    b, l = case(["Slack", "PQ"], [(1, 2, 0.02, 0.08)], Sk=[2000.0, 0])
    hi, lo = (iec.table(b, l, 100.0, 110.0, k)[0] for k in ("max", "min"))
    assert np.allclose(lo["Ik3 (kA)"] / hi["Ik3 (kA)"], 1.0 / 1.1)


def test_two_transformers_in_parallel_at_400_v():
    """A 20 kV grid (10 kA) feeds a 400 V busbar through a 630 kVA and a
    400 kVA transformer (uk 4 %, 410 V secondaries), each over a short cable;
    two feeders go on from the busbar. Ohms at 400 V, worked in series and
    parallel with KT = 0.95 cmax / (1 + 0.6 xT)."""
    un, base = 0.4, 1.0
    zb = un ** 2 / base
    zq_abs = 1.1 * 20 / (S3 * 10) * (0.41 / 20) ** 2
    zq = 0.0995 * zq_abs + 0.995j * zq_abs

    def trafo(s, uk, pk_kw):
        z, r = uk * 0.41 ** 2 / s, pk_kw * 1e-3 * 0.41 ** 2 / s ** 2
        x = np.sqrt(z * z - r * r)
        return r + 1j * x, 0.95 * 1.05 / (1 + 0.6 * x * s / 0.41 ** 2)
    (t1, k1), (t2, k2) = trafo(0.63, 0.04, 6.5), trafo(0.4, 0.04, 4.6)
    l1, l2 = 0.5 * (0.077 + 0.079j) * 0.010, 0.5 * (0.208 + 0.068j) * 0.004
    l3, l4 = (0.271 + 0.087j) * 0.020, (0.3704 + 0.297j) * 0.050
    a, c = k1 * t1 + l1, k2 * t2 + l2
    z1 = zq + a * c / (a + c)
    hand = [1.05 * un / S3 / abs(z) for z in (z1, z1 + l3, z1 + l3 + l4)]
    assert hand == pytest.approx([34.12, 21.42, 6.94], abs=0.005)        # kA, for the record

    rate = lambda s: s * (un / 0.41) ** 2          # so that X pu x Rate / base is x on the rating
    b, l = case(["Slack"] + ["PQ"] * 5,
                [(1, 2, t1.real / zb, t1.imag / zb, "trafo", rate(0.63)),
                 (1, 3, t2.real / zb, t2.imag / zb, "trafo", rate(0.4)),
                 (2, 4, l1.real / zb, l1.imag / zb), (3, 4, l2.real / zb, l2.imag / zb),
                 (4, 5, l3.real / zb, l3.imag / zb), (5, 6, l4.real / zb, l4.imag / zb)],
                Sk=[1.05 * base / (zq_abs / zb), 0, 0, 0, 0, 0])
    t, _ = iec.table(b, l, base, un)
    assert list(t["c"]) == [1.05] * 6
    assert list(t["Ik3 (kA)"][3:]) == pytest.approx(hand, rel=1e-9)


def test_one_generator_decays_and_is_corrected():
    b, l = case(["Slack", "PQ"], [(1, 2, 0.0, 0.05)], Sr=[50.0, 0], Xd=[0.15, 0])
    t, notes = iec.table(b, l, 100.0, 20.0, tmin=0.1)
    x = 0.15 * 100 / 50
    kg = 1.1 / (1 + 0.15 * np.sqrt(1 - 0.85 ** 2))
    zg = kg * (0.07 * x + 1j * x)                           # below 100 MVA: RG = 0.07 X''d
    ib = 100 / (S3 * 20)
    ik = 1.1 / (zg + 0.05j)                                 # a phasor
    assert t["Ik3 (kA)"][1] == pytest.approx(abs(ik) * ib)
    m = iec.mu(abs(ik) * 100 / 50, 0.1)                     # its current on its own rating
    assert m < 1
    # all of the current is the generator's: Ib = Ik'' (1 - (1 - mu) j x''dK Ik'' / c)
    assert t["Ib (kA)"][1] == pytest.approx(abs(ik * (1 - 1j * zg.imag * ik / 1.1 * (1 - m))) * ib)
    assert t["Ib (kA)"][1] < t["Ik3 (kA)"][1]
    at_gen = iec.table(b, l, 100.0, 20.0, tmin=0.1)[0]      # at its terminals: Ib = mu Ik'' (but for RG)
    r = 1.1 / abs(zg) * 100 / 50
    assert at_gen["Ib (kA)"][0] == pytest.approx(iec.mu(r, 0.1) * at_gen["Ik3 (kA)"][0], rel=5e-3)
    assert not notes


def test_defaults_are_named():
    b, l = case(["Slack", "PQ"], [(1, 2, 0.0, 0.1, "trafo")])
    _, notes = iec.table(b, l, 100.0, 110.0)
    assert any("no rating (Sr)" in n for n in notes) and any("no Rate" in n for n in notes)


# ------------------------------------------------------- earth faults
def ring(**kw):
    return case(["Slack", "PQ", "PV", "PQ"],
                [(1, 2, 0.01, 0.1), (2, 3, 0.02, 0.12), (3, 4, 0.01, 0.08), (4, 1, 0.015, 0.09)],
                Sk=[1500.0, 0, 0, 0], Sr=[0, 0, 80.0, 0], **kw)


def test_equal_sequence_impedances_make_every_fault_alike():
    b, l = ring()
    t, _ = iec.table(b, l.assign(K0=1.0), 100.0, 110.0)       # Z0 = Z1 = Z2 everywhere
    assert np.allclose(t["Ik1 (kA)"], t["Ik3 (kA)"])
    assert np.allclose(t["IkE2E (kA)"], t["Ik3 (kA)"])
    t3, _ = iec.table(b, l, 100.0, 110.0)                      # lines at Z0 = 3 Z1: less to earth
    assert (t3["Ik1 (kA)"] < t3["Ik3 (kA)"]).all()


def test_no_earthed_neutral_no_earth_fault_current():
    b, l = ring(K0=0.0)
    t, _ = iec.table(b, l, 100.0, 110.0)
    assert (t["Ik1 (kA)"] == 0).all() and (t["IkE2E (kA)"] == 0).all()
    assert (t["Ik3 (kA)"] > 0).all()
    f = iec.fault(b, l, 100.0, 110.0, 2, "SLG")
    assert f["ik_ka"] == 0
    two = iec.fault(b, l, 100.0, 110.0, 2, "DLG")              # it is a line-to-line fault then
    assert two["ik_ka"] == pytest.approx(t["Ik2 (kA)"][1]) and two["ie_ka"] == 0


def test_vector_group_decides_the_zero_sequence_path():
    def chain(vector):
        b, l = case(["Slack", "PQ", "PQ"], [(1, 2, 0.0, 0.1, "trafo", 100.0), (2, 3, 0.01, 0.1)],
                    Sk=[1000.0, 0, 0])
        return b, l.assign(Vector=[vector, ""])
    zq, z = feeder_z(1000.0), 0.01 + 0.1j
    kt = 0.95 * 1.1 / (1 + 0.6 * 0.1)
    z1 = zq + kt * 0.1j + z
    ib = 100 / (S3 * 110)
    for vector, z0 in (("YNyn0", zq + kt * 0.1j + 3 * z),      # through the transformer to the grid
                       ("Dyn5", kt * 0.1j + 3 * z),            # the star point at bus 2 is the path
                       ("YNd11", None), ("Yy0", None)):        # nothing earthed on the bus 2 side
        t, _ = iec.table(*chain(vector), 100.0, 110.0)
        want = 0 if z0 is None else 3 * 1.1 / abs(2 * z1 + z0) * ib
        assert t["Ik1 (kA)"][2] == pytest.approx(want), vector
        assert t["Ik3 (kA)"][2] == pytest.approx(1.1 / abs(z1) * ib)
    t, _ = iec.table(*chain("YNd11"), 100.0, 110.0)            # earthed at bus 1 for the grid side
    assert t["Ik1 (kA)"][0] == pytest.approx(3 * 1.1 / abs(2 * zq + zq * kt * 0.1j / (zq + kt * 0.1j)) * ib)


# ------------------------------------------- the plain definition, dense
def dense(b, l, base, kv):
    """Zkk from numpy.linalg.inv of a Ybus built branch by branch."""
    n = len(b)
    Y = np.zeros((n, n), complex)
    for _, r in l.iterrows():
        z = complex(r["R"], r["X"])
        if r.get("Kind") == "trafo" or abs(r["Tap"] - 1) > 1e-9 or r.get("Shift", 0) != 0:
            sr = r["Rate"] if r["Rate"] > 0 else base
            z *= 0.95 * 1.1 / (1 + 0.6 * abs(z.imag) * sr / base)
        i, j = int(r["From"]) - 1, int(r["To"]) - 1
        Y[i, i] += 1 / z; Y[j, j] += 1 / z; Y[i, j] -= 1 / z; Y[j, i] -= 1 / z
    kg = 1.1 / (1 + 0.2 * np.sqrt(1 - 0.85 ** 2))
    for i in np.flatnonzero(b["Type"].to_numpy() != "PQ"):
        Y[i, i] += 1 / (kg * (0.05 * 0.2 + 0.2j))            # base 100 MVA: RG = 0.05 X''d
    return np.diag(np.linalg.inv(Y))


@pytest.mark.parametrize("name", ["case14", "case30", "case118"])
def test_table_equals_the_dense_inverse(name):
    b, l, base = matpower(name)
    assert base == 100.0
    t, _ = iec.table(b, l, base, 110.0)
    assert np.allclose(t["Ik3 (pu)"], 1.1 / np.abs(dense(b, l, base, 110.0)), rtol=1e-10)
    assert (t["ip (kA)"] > np.sqrt(2) * 1.02 * t["Ik3 (kA)"] * (1 - 1e-12)).all()
    assert (t["ip (kA)"] <= 2 * np.sqrt(2) * t["Ik3 (kA)"]).all()
    assert (t["Ib (kA)"] <= t["Ik3 (kA)"] * (1 + 1e-12)).all()


def test_gate_every_bus_of_case118_in_under_a_second():
    b, l, base = matpower("case118")
    iec.table(b, l, base, 138.0)
    t0 = time.perf_counter()
    iec.table(b, l, base, 138.0)
    assert time.perf_counter() - t0 < 1.0


# ------------------------------------------------------- one fault in detail
@pytest.mark.parametrize("kind,col", [("3-phase", "Ik3 (kA)"), ("SLG", "Ik1 (kA)"),
                                      ("LL", "Ik2 (kA)")])
def test_detail_repeats_the_table(kind, col):
    b, l, base = matpower("case30")
    t, _ = iec.table(b, l, base, 132.0)
    for at in (1, 8, 30):
        f = iec.fault(b, l, base, 132.0, at, kind)
        assert f["ik_ka"] == pytest.approx(t[col][at - 1], rel=1e-9)
        assert f["ip_ka"] == pytest.approx(t["kappa"][at - 1] * np.sqrt(2) * t[col][at - 1], rel=1e-9)
        if kind == "3-phase":
            assert f["ib_ka"] == pytest.approx(t["Ib (kA)"][at - 1], rel=1e-9)
            assert f["sk_mva"] == pytest.approx(t["Sk (MVA)"][at - 1], rel=1e-9)
    e = iec.fault(b, l, base, 132.0, 8, "DLG")
    assert e["ie_ka"] == pytest.approx(t["IkE2E (kA)"][7], rel=1e-9)


def test_three_phase_fault_voltages_and_currents_add_up():
    b, l = ring()
    f = iec.fault(b, l, 100.0, 110.0, 2)
    v = f["voltages"]
    assert v["Va"][1] == pytest.approx(0, abs=1e-12)           # the faulted bus is at zero
    assert ((v[["Va", "Vb", "Vc"]] >= -1e-12) & (v[["Va", "Vb", "Vc"]] <= 1 + 1e-12)).all().all()
    assert np.allclose(v["Va"], v["Vb"]) and np.allclose(v["Va"], v["Vc"])
    br = f["branches"]
    # both branches at bus 2 carry current into it, and nothing else feeds the fault
    assert br["Dir"][0] == 1 and br["Dir"][1] == -1
    assert br["I to (kA)"][0] + br["I from (kA)"][1] >= f["ik_ka"] - 1e-9     # magnitudes
    # a line carries the same current at both ends
    assert np.allclose(br["I from (kA)"], br["I to (kA)"])
    src = f["sources"]
    assert list(src["Bus"]) == [1, 3] and list(src["Kind"]) == ["grid", "generator"]
    # what the sources feed in is what the branches at their buses take away
    assert src["I (kA)"][0] <= br["I from (kA)"][0] + br["I to (kA)"][3] + 1e-9


def test_radial_fault_current_is_the_same_all_the_way():
    b, l = case(["Slack", "PQ", "PQ"], [(1, 2, 0.01, 0.1), (2, 3, 0.02, 0.1)], Sk=[800.0, 0, 0])
    f = iec.fault(b, l, 100.0, 110.0, 3)
    assert np.allclose(f["branches"]["I from (kA)"], f["ik_ka"])
    assert f["sources"]["I (kA)"][0] == pytest.approx(f["ik_ka"])
    assert list(f["branches"]["Dir"]) == [1, 1]
    up = iec.fault(b, l, 100.0, 110.0, 2)                      # nothing flows beyond the fault
    assert up["branches"]["I from (kA)"][1] == pytest.approx(0, abs=1e-9)
    assert up["branches"]["Dir"][1] == 0


def test_earth_fault_branch_currents_through_a_dyn_transformer():
    b, l = case(["Slack", "PQ", "PQ"], [(1, 2, 0.0, 0.1, "trafo", 100.0), (2, 3, 0.01, 0.1)],
                Sk=[1000.0, 0, 0])
    f = iec.fault(b, l.assign(Vector=["Dyn5", ""]), 100.0, 110.0, 3, "SLG")
    br = f["branches"]
    assert br["I from (kA)"][1] == pytest.approx(f["ik_ka"])  # the line carries the fault current
    # delta side: no zero sequence, so the grid side sees 2/3 of it in its worst phase
    assert br["I from (kA)"][0] == pytest.approx(2 / 3 * f["ik_ka"])
    assert br["I to (kA)"][0] == pytest.approx(f["ik_ka"])
    assert f["ie_ka"] == pytest.approx(f["ik_ka"])
    assert f["ib_ka"] is None and f["sk_mva"] is None


# ------------------------------------------------------- awkward cases
def test_open_breaker_leaves_a_bus_without_current():
    b, l = case(["Slack", "PQ", "PQ"], [(1, 2, 0.01, 0.1), (2, 3, 0.02, 0.1)], Sk=[800.0, 0, 0])
    l = l.assign(InService=[1.0, 0.0])
    t, notes = iec.table(b, l, 100.0, 110.0)
    assert t["Ik3 (kA)"][2] == 0 and t["Ib (kA)"][2] == 0 and t["Ik1 (kA)"][2] == 0
    assert t["Ik3 (kA)"][1] > 0
    assert any("no generator or grid connection" in n for n in notes)
    f = iec.fault(b, l, 100.0, 110.0, 3)
    assert f["ik_ka"] == 0 and (f["branches"]["I from (kA)"] == 0).all()


def test_bad_short_circuit_data_is_named():
    b, l = ring()
    probs = iec.check(b.assign(Sk=[-1, 0, 0, 0], Xd=[0.2, 0, 0.2, "x"]),
                      l.assign(K0=[3, 0, 3, 3], Vector=["", "Dzn", "", ""]))
    text = " ".join(probs)
    assert "Sk" in text and "Xd" in text and "K0" in text and "Vector" in text
    assert "row(s) 2" in text
    assert not iec.check(b, l) and not iec.check(b.assign(Xd=[None, "", 0.2, 0.3]), l)
    with pytest.raises(ValueError):
        iec.fault(b, l, 100.0, 110.0, 9)
    with pytest.raises(ValueError):
        iec.fault(b, l, 100.0, 110.0, 1, "arc")


# ------------------------------------------------------------------ the API
def imported(name):
    r = client.post("/api/import", json={"filename": f"{name}.m",
                                         "text": (DATA / f"{name}.m").read_text()})
    assert r.status_code == 200, r.text
    return {k: r.json()[k] for k in ("bus", "lines", "settings")}


def test_api_table_is_the_engine_with_each_bus_on_its_own_kv():
    c = imported("case118")
    out = client.post("/api/shortcircuit", json={"case": c})
    assert out.status_code == 200, out.text
    out = out.json()
    b, l, base = matpower("case118")
    kv = formats.read_matpower((DATA / "case118.m").read_text())["bus"]["kV"].to_numpy(float)
    assert sorted(set(kv)) == [138.0, 161.0, 345.0]
    t, notes = iec.table(b, l, base, kv)
    assert [r["Ik3 (kA)"] for r in out["table"]] == pytest.approx(list(t["Ik3 (kA)"]), rel=1e-12)
    assert list(out["table"][0]) == iec.COLUMNS
    assert out["notes"] == notes and out["level"] == "max" and out["tmin"] == 0.1
    low = client.post("/api/shortcircuit", json={"case": c, "level": "min"}).json()
    assert low["table"][4]["Ik3 (kA)"] == pytest.approx(out["table"][4]["Ik3 (kA)"] / 1.1)
    # case14 has no kV in the file: the kv of the request is used
    c14 = imported("case14")
    a, b2 = (client.post("/api/shortcircuit", json={"case": c14, "kv": k}).json()["table"]
             for k in (33, 66))
    assert a[3]["Ik3 (kA)"] == pytest.approx(2 * b2[3]["Ik3 (kA)"])
    assert a[3]["Sk (MVA)"] == pytest.approx(b2[3]["Sk (MVA)"])


def test_api_one_fault_and_open_breakers():
    c = imported("case30")
    c["lines"][0]["InService"] = 0
    r = client.post("/api/shortcircuit/fault", json={"case": c, "bus": 8, "kind": "SLG"})
    assert r.status_code == 200, r.text
    f = r.json()
    assert f["bus"] == 8 and f["kind"] == "SLG" and f["ik_ka"] > 0 and f["ib_ka"] is None
    assert len(f["branches"]) == len(c["lines"]) and len(f["voltages"]) == len(c["bus"])
    assert f["branches"][0]["I from (kA)"] == 0 and f["branches"][0]["Dir"] == 0
    assert {s["Kind"] for s in f["sources"]} == {"generator"}
    assert min(v["Va"] for v in f["voltages"]) == pytest.approx(0, abs=1e-9)


def test_api_refuses_bad_short_circuit_data():
    c = imported("case14")
    c["bus"][0]["Sk"] = -5
    assert client.post("/api/shortcircuit", json={"case": c}).status_code == 422
    soft = client.post("/api/shortcircuit?soft=true", json={"case": c})
    assert soft.status_code == 200 and soft.json()["problems"] and "table" not in soft.json()
    c["bus"][0]["Sk"] = 5000
    for body in ({"bus": 99}, {"kind": "arc"}, {"level": "typical"}, {"tmin": 0}):
        r = client.post("/api/shortcircuit/fault", json={"case": c, **body})
        assert r.status_code == 422, body
        soft = client.post("/api/shortcircuit/fault?soft=true", json={"case": c, **body})
        assert soft.status_code == 200 and soft.json()["problems"], body
    ok = client.post("/api/shortcircuit/fault", json={"case": c}).json()
    assert ok["sources"][0] == {"Bus": 1, "Kind": "grid", "I (kA)": ok["sources"][0]["I (kA)"]}


def test_api_actual_units_keep_the_ratings_in_mva():
    c = client.get("/api/case/5-bus (demo)").json()
    pu = client.post("/api/shortcircuit", json={"case": c, "kv": 110}).json()["table"]
    base = c["settings"]["base"]
    c["settings"]["units"] = "actual"
    zb = 110 ** 2 / base
    for r in c["bus"]:
        r.update(kV=110, **{k: r.get(k, 0) * base for k in ("Pg", "Qg", "Pd", "Qd")}, Sr=base)
    for r in c["lines"]:
        r.update(R=r["R"] * zb, X=r["X"] * zb, B=r.get("B", 0) / zb * 1e6)
    act = client.post("/api/shortcircuit", json={"case": c, "kv": 110})
    assert act.status_code == 200, act.text
    assert [r["Ik3 (kA)"] for r in act.json()["table"]] == pytest.approx(
        [r["Ik3 (kA)"] for r in pu], rel=1e-9)
