"""Stratified (Stehman 2014 / Olofsson 2014) estimators on examples with known answers."""

import numpy as np
import pytest

from validation.reference_points import estimate, read_labels


def _points(stratum, n, n_ref_loss, pred_thr, pred_rf, start=0):
    return [{"id": f"P{start + i:03d}", "stratum": stratum, "pred_threshold": pred_thr, "pred_rf": pred_rf}
            for i in range(n)], {f"P{start + i:03d}": ("loss" if i < n_ref_loss else "no_loss") for i in range(n)}


def test_hand_computed_example():
    # Stratum "predicted_loss": N=100, 10 points, both models map loss, 8 are reference loss.
    # Stratum "predicted_no_loss": N=900, 10 points, nothing mapped, 1 is reference loss.
    p1, l1 = _points("predicted_loss", 10, 8, True, True)
    p0, l0 = _points("predicted_no_loss", 10, 1, False, False, start=10)
    res = estimate(p1 + p0, {**l1, **l0}, {"predicted_loss": 100, "predicted_no_loss": 900})
    r = res["models"]["rf"]
    assert r["precision"] == pytest.approx(0.8)
    # recall = 100*0.8 / (100*0.8 + 900*0.1) = 80 / 170
    assert r["recall"] == pytest.approx(80 / 170, abs=1e-4)
    # V(precision) = (1 - 10/100) * s2_y / 10 with s2_y = 10*0.8*0.2/9 -> SE = 0.12649
    se = np.sqrt(0.9 * (10 * 0.8 * 0.2 / 9) / 10)
    assert r["precision_ci"] == pytest.approx([0.8 - 1.959964 * se, 1.0], abs=1e-3)
    assert res["reference_loss_share"]["estimate"] == pytest.approx(170 / 1000, abs=1e-4)
    assert r["f1_ci"][0] <= r["f1"] <= r["f1_ci"][1]


def test_census_has_zero_variance_and_true_values():
    # Every pixel of both strata is a point: estimates equal the population values exactly.
    p1, l1 = _points("predicted_loss", 20, 15, True, False)
    p0, l0 = _points("predicted_no_loss", 30, 5, False, False, start=20)
    res = estimate(p1 + p0, {**l1, **l0}, {"predicted_loss": 20, "predicted_no_loss": 30})
    thr = res["models"]["threshold"]
    assert thr["precision"] == 0.75 and thr["precision_ci"] == [0.75, 0.75]
    assert thr["recall"] == pytest.approx(15 / 20) and thr["recall_ci"] == pytest.approx([0.75, 0.75])
    assert res["models"]["rf"]["precision"] is None  # rf maps no loss: precision undefined
    assert res["models"]["rf"]["recall"] == 0.0


def test_unsure_and_empty_are_excluded_and_counted(tmp_path):
    p1, l1 = _points("predicted_loss", 4, 2, True, True)
    l1["P000"] = "unsure"
    l1["P001"] = ""
    res = estimate(p1, l1, {"predicted_loss": 10})
    assert (res["points_used"], res["excluded_unsure"], res["excluded_unlabelled"]) == (2, 1, 1)
    csv = tmp_path / "labels.csv"
    csv.write_text("point_id,lon,lat,label\nP000,1,2,loss\nP001,1,2,maybe\n", encoding="utf-8")
    from pipeline.errors import PipelineError

    with pytest.raises(PipelineError, match="unknown label"):
        read_labels(csv)
