"""24 h day (timeline.py): the case as entered is the evening peak, the day
scales the loads and feeds in solar. Hour 19 with no solar must be the case
itself, noon must have the solar taken off, and the day summary must be the
load flow of each moment."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import formats
import gridcore
import timeline
from solver import solve_loadflow

DATA = Path(__file__).parent / "data"
CFG = dict(taps=True, shunts=True, qlim=False, base=100.0, units="pu")


def feeder(solar=0.0, rate=0.0, load=0.9):
    """Slack 1 feeds bus 2 (the load, and the solar) over two lines; bus 3
    hangs on bus 2 with a small load."""
    bus = pd.DataFrame({"Type": ["Slack", "PQ", "PQ"], "V": 1.0, "Pg": 0.0, "Qg": 0.0,
                        "Pd": [0.0, load, 0.1], "Qd": [0.0, 0.3, 0.02], "Bs": 0.0,
                        "Solar": [0.0, solar, 0.0]})
    lines = pd.DataFrame({"From": [1, 1, 2], "To": [2, 2, 3], "R": 0.01, "X": 0.1, "B": 0.0,
                          "Tap": 1.0, "Rate": [rate, rate, 0.0]})
    b, l, probs, _ = gridcore.prep_case(bus, lines, CFG, open_ok=True)
    assert not probs, probs
    return b, l


def opened(l, *rows):
    l = l.copy()
    l.loc[list(rows), "InService"] = 0.0
    return l


# ------------------------------------------------------------ the two curves
def test_defaults_are_a_peak_at_19_and_sun_from_6_to_18():
    load, sun = timeline.profile()
    assert load.shape == sun.shape == (24,)
    assert load.max() == load[19] == 1.0 and sun.max() == sun[12] == 1.0
    assert (sun[:7] == 0).all() and (sun[18:] == 0).all()
    assert timeline.profile({})[0].tolist() == list(timeline.LOAD)


def test_share_is_a_straight_line_between_the_hours_and_wraps_at_midnight():
    curve = np.arange(24.0)
    assert timeline.share(curve, 3) == 3 and timeline.share(curve, 3.25) == 3.25
    assert timeline.share(curve, 23.5) == pytest.approx(11.5)      # half way from 23 back to 0
    assert timeline.share(curve, 24) == timeline.share(curve, 0) == 0
    assert timeline.share(curve, 27) == 3


def test_a_given_curve_replaces_the_default_and_the_other_stays():
    load, sun = timeline.profile({"load": [0.5] * 24})
    assert (load == 0.5).all() and sun.tolist() == list(timeline.SUN)
    load, sun = timeline.profile({"sun": [1] * 24, "load": None})
    assert (sun == 1).all() and load.tolist() == list(timeline.LOAD)


@pytest.mark.parametrize("day, word", [
    ({"load": [1] * 23}, "24 hourly"), ({"sun": [1] * 25}, "24 hourly"),
    ({"load": [1] * 23 + ["x"]}, "24 numbers"), ({"load": "abc"}, "24 numbers"),
    ({"sun": [1] * 23 + [float("nan")]}, "24 hourly"), ({"load": [1] * 23 + [-0.1]}, "negative"),
    ({"load": 3}, "24 hourly")])
def test_a_bad_profile_says_what_is_wrong(day, word):
    with pytest.raises(ValueError, match=word) as e:
        timeline.profile(day)
    assert str(e.value).startswith("Day profile: " + next(iter(day)))


# ---------------------------------------------------------------- one moment
def test_hour_19_is_the_case_as_entered():
    b, _ = feeder(solar=0.4)
    at = timeline.at_hour(b, 19)
    pd.testing.assert_frame_equal(at, b)


def test_noon_scales_the_load_and_takes_the_solar_off():
    b, _ = feeder(solar=0.4)
    at = timeline.at_hour(b, 12)
    k = timeline.LOAD[12]
    assert at["Pd"].tolist() == pytest.approx([0.0, 0.9 * k - 0.4, 0.1 * k])
    assert at["Qd"].tolist() == pytest.approx([0.0, 0.3 * k, 0.02 * k])      # solar at unity pf
    assert at.drop(columns=["Pd", "Qd"]).equals(b.drop(columns=["Pd", "Qd"]))
    assert b["Pd"].tolist() == [0.0, 0.9, 0.1]                               # the case is untouched


def test_solar_above_the_load_feeds_back():
    b, _ = feeder(solar=2.0)
    assert timeline.at_hour(b, 12)["Pd"][1] < 0


def test_no_solar_column_and_bad_solar_cells_count_as_none():
    b, _ = feeder()
    assert (timeline.solar(b.drop(columns="Solar")) == 0).all()
    b["Solar"] = ["x", -1.0, None]
    assert (timeline.solar(b) == 0).all()
    assert timeline.at_hour(b.drop(columns="Solar"), 12)["Pd"][1] == pytest.approx(0.9 * 0.90)


def test_own_curves_are_used():
    b, _ = feeder(solar=0.4)
    load, sun = timeline.profile({"load": [0.5] * 24, "sun": [0.25] * 24})
    assert timeline.at_hour(b, 3.3, load, sun)["Pd"][1] == pytest.approx(0.45 - 0.1)


# ------------------------------------------------------------------ the day
def test_the_day_has_a_row_every_quarter_hour_and_ends_where_it_starts():
    b, l = feeder(solar=0.4)
    day = timeline.day(b, l)
    assert list(day.columns) == list(timeline.COLUMNS) and len(day) == 97
    assert day["hour"].tolist() == [k / 4 for k in range(97)]
    first, last = day.iloc[0].drop("hour"), day.iloc[-1].drop("hour")
    pd.testing.assert_series_equal(first, last, check_names=False)
    assert day["ok"].all() and (day["trips"] == 0).all() and (day["dead"] == 0).all()


def test_each_row_is_the_load_flow_of_that_moment():
    b, l = feeder(solar=0.4, rate=60.0)
    day = timeline.day(b, l, vmin=0.99, vmax=0.995)
    for hour in (0, 7.25, 12, 19):
        row = day[day["hour"] == hour].iloc[0]
        at = timeline.at_hour(b, hour)
        res, flows, ok, _ = solve_loadflow(at, l)
        assert ok
        pct = gridcore.line_loading(flows, l, 100.0)["Loading (%)"].to_numpy(float)
        v = res["V (pu)"].to_numpy()
        assert row["load_mw"] == pytest.approx(100 * timeline.share(timeline.LOAD, hour))
        assert row["solar_mw"] == pytest.approx(40 * timeline.share(timeline.SUN, hour))
        assert row["loss_mw"] == pytest.approx(flows["Loss_P"].sum() * 100)
        assert row["slack_mw"] == pytest.approx(res["P_inj"][0] * 100)
        # what the Slack makes is the load, less the solar, plus the losses
        assert row["slack_mw"] == pytest.approx(row["load_mw"] - row["solar_mw"] + row["loss_mw"])
        assert row["vmin"] == pytest.approx(v.min()) and row["vmax"] == pytest.approx(v.max())
        assert row["max_loading"] == pytest.approx(np.nanmax(pct))
        assert row["over"] == (np.nan_to_num(pct) > 100).sum()
        assert row["low"] == (v < 0.99).sum() and row["high"] == (v > 0.995).sum()
    peak = day[day["hour"] == 19].iloc[0]
    assert peak["solar_mw"] == 0 and peak["load_mw"] == pytest.approx(100.0)
    assert day["load_mw"].max() == peak["load_mw"]
    assert day["low"].max() > 0 and day["high"].max() > 0     # limits tight on purpose


def test_solar_relieves_the_lines_at_noon():
    b, l = feeder(rate=45.0)
    sunny, _ = feeder(solar=0.6, rate=45.0)
    dull, bright = timeline.day(b, l), timeline.day(sunny, l)
    noon = dull["hour"] == 12
    assert dull[noon]["max_loading"].iloc[0] > bright[noon]["max_loading"].iloc[0]
    night = dull["hour"] == 21
    assert dull[night]["max_loading"].iloc[0] == pytest.approx(bright[night]["max_loading"].iloc[0])


def test_no_ratings_means_no_loading_and_no_overloads():
    b, l = feeder()
    day = timeline.day(b, l)
    assert day["max_loading"].isna().all() and (day["over"] == 0).all()


def test_an_open_breaker_gives_trips_and_dark_buses_at_the_hours_that_overload():
    # one line carries the lot once the other is open: above its rating in the evening only
    b, l = feeder(rate=90.0)
    assert (timeline.day(b, l)["over"] == 0).all()
    day = timeline.day(b, opened(l, 0))
    peak, night = day[day["hour"] == 19].iloc[0], day[day["hour"] == 3].iloc[0]
    assert night["trips"] == 0 and night["dead"] == 0 and night["lost_mw"] == 0
    assert peak["trips"] == 1 and peak["dead"] == 2
    assert peak["lost_mw"] == pytest.approx(100.0) and peak["over"] == 0
    assert peak["slack_mw"] == pytest.approx(0, abs=1e-9) and peak["vmin"] == 1.0
    assert day["ok"].all()


def test_an_hour_that_does_not_solve_is_a_row_marked_not_ok():
    b, l = feeder(load=12.0)                               # beyond what two lines carry at the peak
    day = timeline.day(b, l, fallback=False)
    peak = day[day["hour"] == 19].iloc[0]
    assert not peak["ok"] and np.isnan(peak["slack_mw"]) and np.isnan(peak["vmin"])
    assert peak["load_mw"] == pytest.approx(1210.0)
    assert day["ok"].any() and not day["ok"].all()


def test_case30_day_matches_the_plain_load_flow_at_the_peak():
    c = formats.read_matpower((DATA / "case30.m").read_text())
    b, l, probs, _ = gridcore.prep_case(c["bus"], c["lines"], dict(CFG, base=c["base"]))
    assert not probs
    day = timeline.day(b, l, c["base"], step=1.0)
    assert len(day) == 25
    res, flows, ok, *_ = gridcore.loadflow(b, l, "Newton-Raphson", 1e-8, False, "flat", True)
    peak = day[day["hour"] == 19].iloc[0]
    assert ok and peak["ok"]
    assert peak["loss_mw"] == pytest.approx(flows["Loss_P"].sum() * c["base"])
    assert peak["vmin"] == pytest.approx(res["V (pu)"].min())
    assert peak["load_mw"] == pytest.approx(b["Pd"].sum() * c["base"])
    assert peak["loss_mw"] == day["loss_mw"].max()
