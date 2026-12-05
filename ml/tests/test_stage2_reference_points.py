"""Stratified (Stehman 2014 / Olofsson 2014) estimators on examples with known answers."""

import pytest

NL = chr(10)

from pipeline.errors import PipelineError
from validation.reference_points import assess, estimate, read_labels, wilson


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
    # V(precision) = (1 - 10/100) * s2_y / 10 with s2_y = 10*0.8*0.2/9 = 0.016, so
    # n_eff = 0.8*0.2/0.016 = 10 = the 10 mapped points: Wilson 8 of 10 = [0.4902, 0.9433].
    assert r["n_eff"]["precision"] == pytest.approx(10)
    assert r["precision_ci"] == pytest.approx([0.4902, 0.9433], abs=1e-4)
    assert "precision" not in r["ci_notes"]
    assert res["reference_loss_share"]["estimate"] == pytest.approx(170 / 1000, abs=1e-4)
    assert r["f1_ci"][0] <= r["f1"] <= r["f1_ci"][1]


def test_census_has_zero_variance_and_true_values():
    # Every pixel of both strata is a point: estimates equal the population values exactly.
    p1, l1 = _points("predicted_loss", 20, 15, True, False)
    p0, l0 = _points("predicted_no_loss", 30, 5, False, False, start=20)
    res = estimate(p1 + p0, {**l1, **l0}, {"predicted_loss": 20, "predicted_no_loss": 30})
    thr = res["models"]["threshold"]
    assert thr["precision"] == 0.75 and thr["recall"] == pytest.approx(15 / 20)
    # No sampling variance: flagged, and the interval falls back to the 20 points behind it.
    assert "design variance 0" in thr["ci_notes"]["precision"]
    assert thr["precision_ci"] == wilson(0.75, 20, 1.959964)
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


def test_stratum_without_labelled_points_is_refused():
    # All "predicted_no_loss" points unsure: that stratum would silently drop out and
    # recall would look perfect. The estimate must refuse instead.
    p1, l1 = _points("predicted_loss", 10, 10, True, True)
    p0, l0 = _points("predicted_no_loss", 10, 0, False, False, start=10)
    l0 = {k: "unsure" for k in l0}
    with pytest.raises(PipelineError, match="fewer than 2"):
        estimate(p1 + p0, {**l1, **l0}, {"predicted_loss": 100, "predicted_no_loss": 100000})


def test_paired_f1_difference():
    # rf maps loss on the 8 reference-loss points only, threshold on all 10 points of the
    # stratum: rf is clearly better on the same points.
    pts = [{"id": f"P{i:03d}", "stratum": "predicted_loss", "pred_threshold": True, "pred_rf": i < 8}
           for i in range(10)]
    pts += [{"id": f"P{i:03d}", "stratum": "predicted_no_loss", "pred_threshold": False, "pred_rf": False}
            for i in range(10, 20)]
    labels = {p["id"]: ("loss" if int(p["id"][1:]) < 8 else "no_loss") for p in pts}
    res = estimate(pts, labels, {"predicted_loss": 100, "predicted_no_loss": 900}, bootstrap=500)
    d = res["delta_f1_rf_minus_threshold"]
    assert d["estimate"] == pytest.approx(res["models"]["rf"]["f1"] - res["models"]["threshold"]["f1"], abs=1e-4)
    assert d["ci"][0] <= d["estimate"] <= d["ci"][1]
    assert d["estimate"] > 0


def test_labels_of_another_sheet_version_are_refused(tmp_path):
    p1, l1 = _points("predicted_loss", 2, 1, True, True)
    p0, l0 = _points("predicted_no_loss", 2, 0, False, False, start=2)
    pts = [{**p, "lon": 70.0 + i / 100, "lat": 40.0} for i, p in enumerate(p1 + p0)]
    meta = {"aoi": "uz_fake", "period_before": "a", "period_after": "b", "models": {}, "points": pts,
            "stratum_pixels": {"predicted_loss": 10, "predicted_no_loss": 100}}
    import json

    (tmp_path / "points.json").write_text(json.dumps(meta), encoding="utf-8")
    rows = [f"{p['id']},{p['lon']},{p['lat']},{l}" for p, l in zip(pts, ["loss", "no_loss", "no_loss", "no_loss"])]
    good = tmp_path / "good.csv"
    good.write_text(NL.join(["point_id,lon,lat,label", *rows, ""]), encoding="utf-8")
    assert assess(tmp_path / "points.json", good)["points_used"] == 4
    moved = tmp_path / "moved.csv"
    moved.write_text(NL.join(["point_id,lon,lat,label", *rows, ""]).replace("70.0,", "70.5,"), encoding="utf-8")
    with pytest.raises(PipelineError, match="another version of the sheet"):
        assess(tmp_path / "points.json", moved)


def test_model_that_maps_no_loss_has_f1_zero_and_the_difference_is_defined():
    # rf maps nothing (precision undefined) while the reference has loss: recall 0, F1 0,
    # so the rf - threshold difference can still decide the default model.
    p1, l1 = _points("predicted_loss", 10, 8, True, False)
    p0, l0 = _points("predicted_no_loss", 10, 0, False, False, start=10)
    res = estimate(p1 + p0, {**l1, **l0}, {"predicted_loss": 100, "predicted_no_loss": 900}, bootstrap=300)
    rf = res["models"]["rf"]
    assert rf["precision"] is None and rf["recall"] == 0 and rf["f1"] == 0
    d = res["delta_f1_rf_minus_threshold"]
    assert d["estimate"] is not None and d["estimate"] < 0 and d["ci"][1] < 0


def test_wilson_interval_known_values():
    z = 1.959964
    assert wilson(0.5, 10, z) == pytest.approx([0.2366, 0.7634], abs=1e-4)
    assert wilson(0.0, 10, z) == pytest.approx([0.0, 0.2775], abs=1e-4)  # upper = z^2 / (n + z^2)
    assert wilson(1.0, 50, z) == pytest.approx([0.9287, 1.0], abs=1e-4)  # lower = n / (n + z^2)


def test_all_correct_gives_a_flagged_interval_of_nonzero_width():
    # Both models map exactly the reference loss: precision = recall = F1 = 1. A normal
    # interval would be [1, 1]; the Wilson interval keeps the uncertainty of the 10
    # mapped points, and recall also the loss the 10 no-loss points may have missed.
    p1, l1 = _points("predicted_loss", 10, 10, True, True)
    p0, l0 = _points("predicted_no_loss", 10, 0, False, False, start=10)
    res = estimate(p1 + p0, {**l1, **l0}, {"predicted_loss": 100, "predicted_no_loss": 900}, bootstrap=200)
    for m in ("threshold", "rf"):
        r = res["models"][m]
        assert r["precision"] == r["recall"] == r["f1"] == 1.0
        assert r["precision_ci"] == pytest.approx([0.7225, 1.0], abs=1e-4)
        assert "estimate 1" in r["ci_notes"]["precision"] and "estimate 1" in r["ci_notes"]["recall"]
        # 100 / (100 + 900 * 0.2775): Wilson upper bound of 0 loss in 10 points of the other stratum
        assert r["recall_ci"] == pytest.approx([0.2859, 1.0], abs=1e-4) and "widened" in r["ci_notes"]["recall"]
        assert r["f1_ci"] == [1.0, 1.0] and "zero width" in r["ci_notes"]["f1"]
    d = res["delta_f1_rf_minus_threshold"]
    assert d["estimate"] == 0 and d["ci"] == [0.0, 0.0] and "zero width" in d["ci_note"]
    share = res["reference_loss_share"]
    assert share["estimate"] == pytest.approx(0.1) and "design variance 0" in share["ci_note"]
    assert share["ci"][0] < 0.1 < share["ci"][1]


def test_empty_stratum():
    # A stratum without pixels and without points drops out: the estimate uses the other one.
    p1, l1 = _points("predicted_loss", 10, 6, True, False)
    res = estimate(p1, l1, {"predicted_loss": 100, "predicted_no_loss": 0}, bootstrap=200)
    thr = res["models"]["threshold"]
    assert res["points_used_per_stratum"] == {"predicted_loss": 10, "predicted_no_loss": 0}
    assert thr["precision"] == pytest.approx(0.6) and thr["recall"] == 1.0
    assert thr["precision_ci"][0] < 0.6 < thr["precision_ci"][1]
    # The model that maps nothing: precision undefined, flagged, no interval.
    rf = res["models"]["rf"]
    assert rf["precision"] is None and rf["precision_ci"] is None and "undefined" in rf["ci_notes"]["precision"]
    # A stratum with pixels but no points at all is refused, not silently dropped.
    with pytest.raises(PipelineError, match="fewer than 2"):
        estimate(p1, l1, {"predicted_loss": 100, "predicted_no_loss": 900})


def test_recall_interval_counts_loss_the_sample_may_have_missed():
    # All 10 loss points of a small stratum are found; a huge stratum has 0 loss in 100
    # points. Wilson 0/100 allows a loss share up to 0.037 there, i.e. recall down to
    # about 1000 / (1000 + 1e6 * 0.037) = 0.026, not just the uncertainty of 10 points.
    p1, l1 = _points("predicted_loss", 10, 10, True, True)
    p0, l0 = _points("predicted_no_loss", 100, 0, False, False, start=10)
    res = estimate(p1 + p0, {**l1, **l0}, {"predicted_loss": 1000, "predicted_no_loss": 1_000_000}, bootstrap=100)
    r = res["models"]["rf"]
    assert r["recall"] == 1.0
    assert r["recall_ci"][0] == pytest.approx(1000 / (1000 + 1e6 * 0.036994), abs=2e-3)
    assert "predicted_no_loss (100 points" in r["ci_notes"]["recall"]
    # Precision does not depend on unseen loss: its interval stays the Wilson one.
    assert r["precision_ci"] == pytest.approx([0.7225, 1.0], abs=1e-4)


def test_interpreter_agreement_and_kappa():
    from validation.reference_points import agreement

    # 50 decided points: 20 both loss, 5 a-loss/b-no_loss, 10 a-no_loss/b-loss, 15 both no_loss:
    # p_o = 0.7, p_a(loss) = 0.5, p_b(loss) = 0.6, p_e = 0.5, kappa = 0.4. Plus 3 points a is unsure about.
    pairs = [("loss", "loss")] * 20 + [("loss", "no_loss")] * 5 + [("no_loss", "loss")] * 10 \
        + [("no_loss", "no_loss")] * 15 + [("unsure", "loss")] * 3
    ids = [f"P{i:03d}" for i in range(len(pairs))]
    a = {i: x for i, (x, _) in zip(ids, pairs)}
    b = {i: y for i, (_, y) in zip(ids, pairs)}
    r = agreement(a, b, ids)
    assert (r["points"], r["both_decided"], r["both_decided_agree"], r["identical"]) == (53, 50, 35, 35)
    assert r["kappa"] == pytest.approx(0.4)
    assert r["table"]["unsure|loss"] == 3 and r["table"]["no_loss|loss"] == 10
    assert len(r["disagree_decided"]) == 15
    # One label used by both: chance agreement is 1, kappa undefined and flagged.
    one = agreement({"P1": "loss", "P2": "loss"}, {"P1": "loss", "P2": "loss"}, ["P1", "P2"])
    assert one["kappa"] is None and "single label" in one["kappa_note"]
