"""Decision rules and helpers of the generated stage 2 report."""

import numpy as np
import pytest

from pipeline.metrics import all_metrics
from training.report import ground_km, l2_decision, paired_means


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


def test_gain_sentence_only_when_pooled_and_mean_favour_rf():
    aois = ["a", "b", "c", "d"]
    res = {"rf": [("a", _run(90, ref=300)), ("b", _run(0)), ("c", _run(0)), ("d", _run(0))],
           "threshold": [("a", _run(5, ref=300)), ("b", _run(3)), ("c", _run(0)), ("d", _run(0))]}
    assert l2_decision(res, aois)["gain_only_from"] == ["a"]
    # RF wins a small AOI but loses a big one: pooled is against RF, so no "gain comes from" claim.
    res = {"rf": [("a", _run(9, ref=10)), ("b", _run(10, ref=500))],
           "threshold": [("a", _run(1, ref=10)), ("b", _run(400, ref=500))]}
    d = l2_decision(res, ["a", "b"])
    assert d["rf_wins"] == ["a"] and d["pooled"] is False and d["gain_only_from"] == []


def test_mean_over_aois_is_paired():
    # rf has no defined F1 on "b" (nothing predicted, no reference); the threshold's 0 there
    # must not count against it alone: "b" is left out of both means.
    empty = all_metrics(np.zeros((5, 5), bool), np.zeros((5, 5), bool), np.ones((5, 5), bool), 10.0)
    assert empty["strict"]["f1"] is None
    res = {"rf": [("a", _run(50)), ("b", empty)], "threshold": [("a", _run(40)), ("b", _run(0, false=20, ref=0))]}
    m = paired_means(res)
    assert m["rf"]["strict"] == pytest.approx(_run(50)["strict"]["f1"], abs=1e-4)
    assert m["threshold"]["strict"] == pytest.approx(_run(40)["strict"]["f1"], abs=1e-4)


def _scaling_json(tmp_path, dataset_factor=1.0, with_cdse=True):
    import json

    from pipeline import config
    from training import scaling_check

    def st(med):
        return {"p5": med / 2, "median": med, "p95": med * 2, "pixels": 1000}

    base = {"B02": 0.02, "B03": 0.04, "B04": 0.025, "B08": 0.27, "B11": 0.15, "B12": 0.07, "NDVI": 0.8}
    ds = {k: st(v * (dataset_factor if k != "NDVI" else 1)) for k, v in base.items()}
    cdse = {"uz_x": {"run": "uz_x", "period_before": "p", **{k: st(v * 1.5) for k, v in base.items()}}} if with_cdse else {}
    idx = {k: {"max_abs_diff": 0.5, "median_abs_diff": 0.005} for k in ("NDVI", "NBR", "NDMI")}
    res = {"dataset": {"source": "fake", **ds}, "cdse": cdse,
           "median_ratio_cdse_to_dataset": scaling_check.median_ratios(ds, cdse),
           "dataset_index_channels_vs_recomputed": idx, "verdict": scaling_check.verdict(ds, cdse)}
    (tmp_path / "scaling_check.json").write_text(json.dumps(res), encoding="utf-8")
    return config


def test_scaling_section_reports_a_dn_scale_mismatch(tmp_path, monkeypatch):
    from training import report

    config = _scaling_json(tmp_path, dataset_factor=10000)  # dataset in DN, composites in reflectance
    monkeypatch.setattr(config, "TRAINING_DIR", tmp_path)
    txt = report.section_scaling()
    assert "scale mismatch suspected" in txt and "not valid" in txt and "rules out" not in txt


def test_scaling_section_without_composites_and_when_fine(tmp_path, monkeypatch):
    from training import report

    config = _scaling_json(tmp_path, with_cdse=False)
    monkeypatch.setattr(config, "TRAINING_DIR", tmp_path)
    assert "not checked (no CDSE composite found)" in report.section_scaling()
    _scaling_json(tmp_path)
    txt = report.section_scaling()
    assert "no gross scaling error" in txt and "1.5x" in txt and "Stale" not in txt


def test_labelling_block_reports_agreement_and_strata(tmp_path, monkeypatch):
    import json

    from training import report

    pts = [{"id": f"P{i:03d}", "stratum": "predicted_loss" if i < 4 else "predicted_no_loss",
            "lon": 68.0 + i / 1000, "lat": 39.0} for i in range(8)]
    meta = {"points": pts, "allocation": {"predicted_loss": 4, "predicted_no_loss": 4}}
    (tmp_path / "points_uz_x.json").write_text(json.dumps(meta), encoding="utf-8")

    def write(name, labels):
        rows = ["point_id,lon,lat,label"] + [f"{p['id']},{p['lon']},{p['lat']},{lab}" for p, lab in zip(pts, labels)]
        (tmp_path / name).write_text("\n".join(rows) + "\n", encoding="utf-8")

    write("ann_labels_uz_x.csv", ["loss", "loss", "unsure", "loss", "loss", "no_loss", "no_loss", "no_loss"])
    write("bot_labels_uz_x.csv", ["loss", "loss", "loss", "loss", "no_loss", "no_loss", "no_loss", "no_loss"])
    write("labels_uz_x.csv", ["loss", "loss", "loss", "loss", "no_loss", "no_loss", "no_loss", "no_loss"])
    monkeypatch.setitem(report.LEVEL1_NOTES, "uz_x", {
        "interpreters": {"ann": "Ann (human)", "bot": "Bot (AI)"}, "adjudicated_by": "bot",
        "seen_before_labelling": {"bot": ["P004"]}, "labelling": "Bot saw P004 first."})
    ref = {"labels_csv": "labels_uz_x.csv", "models": {"rf": {"mapped_loss_points": 0}}}
    txt = "\n".join(report.labelling_block("uz_x", tmp_path, meta, ref))
    assert "Two interpreters labelled the sheet independently: Ann (human), Bot (AI). Bot saw P004 first." in txt
    # 7 points both decided, 6 agree; P004 is the disagreement and was seen first.
    assert "both decided (loss or no_loss) on 7, agreeing on 6" in txt and "Decided disagreements: P004" in txt
    assert "P004 is one of these disagreements" in txt
    assert "Bot (AI)'s on 8 of 8 points" in txt and "Ann (human) 6 of 7" in txt
