"""Decision rules and helpers of the generated stage 2 report."""

import numpy as np
import pytest

from pipeline.metrics import all_metrics
from training.report import ground_km, l2_decision


def _run(found: int, false: int = 0, ref: int = 100) -> dict:
    """One AOI's metrics: `ref` reference loss pixels in a row, `found` of them predicted,
    plus `false` predicted pixels far away from any reference loss."""
    shape = (40, 400)
    r = np.zeros(shape, bool)
    p = np.zeros(shape, bool)
    r[0, :ref] = True
    p[0, :found] = True
    p[39, 400 - false:] = True
    return all_metrics(p, r, np.ones(shape, bool), 10.0)


def test_rf_must_win_on_a_majority_of_aois():
    # RF wins one big AOI by far, loses or ties the others: pooled and mean favour RF,
    # but that is one AOI out of four, so Level 2 is not better.
    aois = ["a", "b", "c", "d"]
    res = {"rf": [("a", _run(90, ref=300)), ("b", _run(0)), ("c", _run(0)), ("d", _run(0))],
           "threshold": [("a", _run(5, ref=300)), ("b", _run(3)), ("c", _run(0)), ("d", _run(0))]}
    d = l2_decision(res, aois)
    assert d["rf_wins"] == ["a"] and d["threshold_wins"] == ["b"] and d["neither"] == ["c", "d"]
    assert d["pooled"] is True and d["mean"] is True and d["earlier_rule"] is True
    assert d["majority"] is False and d["better"] is False


def test_rf_better_when_it_wins_most_aois_pooled_and_on_average():
    aois = ["a", "b", "c"]
    res = {"rf": [("a", _run(80)), ("b", _run(70)), ("c", _run(10))],
           "threshold": [("a", _run(40)), ("b", _run(30)), ("c", _run(20))]}
    d = l2_decision(res, aois)
    assert d["rf_wins"] == ["a", "b"] and d["majority"] is True and d["better"] is True


def test_half_of_the_aois_is_not_a_majority():
    aois = ["a", "b"]
    res = {"rf": [("a", _run(90)), ("b", _run(10))], "threshold": [("a", _run(10)), ("b", _run(20))]}
    d = l2_decision(res, aois)
    assert d["pooled"] is True and d["majority"] is False and d["better"] is False


def test_missing_aoi_leaves_level_2_undecided():
    res = {"rf": [("a", _run(90))], "threshold": [("a", _run(10)), ("b", _run(10))]}
    assert l2_decision(res, ["a", "b"])["better"] is None


def test_ground_distance():
    a = np.array([[30.0, 50.0]])
    b = np.array([[30.0, 51.0], [31.0, 50.0]])
    d = ground_km(a, b)[0]
    assert d[0] == pytest.approx(111.2, abs=0.2)  # one degree of latitude
    assert d[1] == pytest.approx(111.2 * np.cos(np.radians(50)), abs=0.3)
