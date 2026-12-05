"""Stage-4 forest mask: union of WorldCover 2020/2021 before 2021 and the forest-context filter."""

import json

import numpy as np
import pytest

from pipeline import config
from pipeline.c4.forest import disc, forest_context, large_patches, near_farm


def test_mask_years_rule():
    assert config.baseline_mask_years(2018) == (2020, 2021)
    assert config.baseline_mask_years(2020) == (2020, 2021)
    assert config.baseline_mask_years(2021) == (2021,)
    assert config.baseline_mask_years(2024) == (2021,)
    assert "2020 v100 + WorldCover 2021 v200" in config.baseline_mask_label(2018)
    assert config.C4_FOREST_MIN_PATCH_HA == 5.0 and config.C4_FOREST_FARM_DIST_M == 30.0  # pre-declared values


def test_disc_radius_three_pixels():
    d = disc(3.0)
    assert d.shape == (7, 7) and d[3, 0] and d[0, 3] and not d[0, 0]
    assert d.sum() == 29  # centres within 3 px


def test_large_patches_eight_connected():
    tree = np.zeros((10, 10), bool)
    tree[0, 0] = tree[1, 1] = tree[2, 2] = True  # diagonal chain: one 8-connected patch of 3
    tree[5:7, 5:7] = True  # patch of 4
    keep = large_patches(tree, 4, 8)
    assert keep[5:7, 5:7].all() and not keep[0, 0]
    assert large_patches(tree, 3, 8)[0, 0] and not large_patches(tree, 3, 4)[0, 0]


def test_near_farm_is_within_distance_centre_to_centre():
    farm = np.zeros((1, 10), bool)
    farm[0, 0] = True
    nf = near_farm(farm, 30.0, 10.0)
    assert nf[0, :4].all() and not nf[0, 4:].any()  # 30 m is "within", 40 m is not


def _wc(shape, value):
    return np.full(shape, value, np.uint8)


def test_forest_context_patch_and_farm_rules():
    # 10 m pixels: 5 ha = 500 px
    wc20 = _wc((40, 60), 30)
    wc21 = _wc((40, 60), 30)
    wc20[0:25, 0:25] = 10  # 625 px = 6.25 ha forest block
    wc21[30:35, 40:50] = 10  # 50 px block only in 2021: small patch -> removed
    wc21[0:25, 24] = 40  # cropland in 2021 on the block's last column -> those pixels and 3 px around go
    tree, forest = forest_context([wc20, wc21])
    assert tree[0:25, 0:25].all() and tree[30:35, 40:50].all()
    assert not forest[30:35, 40:50].any()  # patch < 5 ha
    assert not forest[0:25, 24].any() and not forest[0:25, 21].any()  # 0 m and 30 m from cropland
    assert forest[0:25, 0:21].all()  # 40 m and more from cropland, patch >= 5 ha


def test_forest_filter_switch(monkeypatch):
    monkeypatch.setattr(config, "C4_FOREST_FILTER", False)
    wc = _wc((5, 5), 10)
    wc[0, 0] = 40
    tree, forest = forest_context([wc])
    assert (tree == forest).all() and forest.sum() == 24


def test_mask_effect_and_radiometry_modules_import():
    from validation import c4_mask_effect, c4_radiometry

    assert c4_mask_effect.REMOVED_IF_INSIDE_BELOW == 0.5
    assert c4_radiometry.PER_TILE > 0


# ---- review fixes ------------------------------------------------------------------------
def _key(filter_on, min_patch=0.5, forest_mask=True):
    k = {"season": ["07-01", "08-31"], "min_patch_ha": min_patch, "version": 3, "jobs": ["j1"]}
    if forest_mask:
        k["forest_mask"] = {"union_before_2021": True, "filter": filter_on, "min_patch_ha": 5.0, "connectivity": 8,
                            "farm_dist_m": 30.0, "farm_classes": [40, 50]}
    return k


def test_run_mask_sets_and_restores(tmp_path, monkeypatch):
    from validation import challenge4 as c4

    monkeypatch.setattr(config, "C4_RESULTS_DIR", tmp_path)
    for name, key in (("old", _key(None, forest_mask=False)), ("nf", _key(False))):
        (tmp_path / name).mkdir()
        (tmp_path / name / "series_meta.json").write_text(json.dumps({"key": key, "pairs": []}))
    before = {k: getattr(config, k) for k in c4.MASK_SWITCHES}
    with c4.run_mask("old"):
        assert config.C4_MASK_UNION_BEFORE_2021 is False and config.C4_FOREST_FILTER is False
        assert config.baseline_mask_years(2018) == (2020,)
    assert {k: getattr(config, k) for k in c4.MASK_SWITCHES} == before
    with pytest.raises(RuntimeError):
        with c4.run_mask("nf"):
            assert config.C4_FOREST_FILTER is False and config.C4_MASK_UNION_BEFORE_2021 is True
            raise RuntimeError("boom")
    assert {k: getattr(config, k) for k in c4.MASK_SWITCHES} == before


def test_check_common_refuses_other_runs():
    from pipeline.errors import PipelineError
    from validation.challenge4 import check_common

    main = {"key": _key(True), "pairs": [{"idx": 0}]}
    check_common(main, {"key": _key(False), "pairs": [{"idx": 0}]}, "a", "b")  # only the filter differs
    for other in ({"key": _key(None, forest_mask=False), "pairs": [{"idx": 0}]},  # stage-3 run
                  {"key": _key(True), "pairs": [{"idx": 0}]},  # filtered run
                  {"key": _key(False, min_patch=0.1), "pairs": [{"idx": 0}]},  # other patch size
                  {"key": _key(False), "pairs": [{"idx": 1}]}):  # other pairs
        with pytest.raises(PipelineError):
            check_common(main, other, "a", "b")


def test_no_filter_run_cannot_use_default_folder():
    from pipeline.challenge import parse_args

    for argv in (["--district", "zaamin", "--no-forest-filter"],
                 ["--district", "zaamin", "--no-forest-filter", "--out-name", "zaamin"],
                 ["--aoi", "x/uz_demo.geojson", "--no-forest-filter", "--out-name", "aoi_uz_demo"],
                 ["--district", "zaamin", "--raw-dndvi"],
                 ["--district", "zaamin", "--raw-dndvi", "--out-name", "zaamin"]):
        with pytest.raises(SystemExit):
            parse_args(argv + ["--min-patch-ha", "0.5"])
    assert parse_args(["--district", "zaamin", "--no-forest-filter", "--out-name", "zaamin_nofilter",
                       "--min-patch-ha", "0.5"]).no_forest_filter


def test_means_skip_nan_per_value():
    from pipeline.c4.dating import Pair
    from pipeline.c4.outputs import _means
    from pipeline.c4.series import Series

    ids = np.array([[1, 1, 0], [2, 0, 0]])
    flat = np.array([0, 1, 3])
    vals = (flat, np.array([-0.4, -0.6, -0.3], np.float32), np.array([np.nan, 0.2, 0.1], np.float32),
            np.array([0.1, np.nan, np.nan], np.float32))
    pair = Pair(0, 2018, 2019, "annual")
    s = Series([pair], np.zeros((2, 3), np.uint16), np.zeros((2, 3), np.uint16), np.zeros((2, 3), np.uint16),
               0.5, -0.2, {0: vals})
    dv, nv, nb = _means(ids, 2, np.array([-1, 0, 0], np.int16), s)
    assert dv[1] == pytest.approx(-0.5) and nv[1] == pytest.approx(0.2) and nb[1] == pytest.approx(0.1)
    assert nv[2] == pytest.approx(0.1) and np.isnan(nb[2])


def test_radiometry_verdict_uses_level_and_baselines(monkeypatch, tmp_path):
    from validation import challenge4_text as ct

    rows = [{"year": y, "cached_tiles": 1, "tiles_of_area": 1, "B02": b, "B04": 0.07, "B08": 0.28, "NDVI": 0.6,
             "median_clear_obs": 20.0, "l2a_baselines": {bl: 20}}
            for y, b, bl in ((2020, 0.039, "05.00"), (2021, 0.047, "05.00"), (2022, 0.039, "05.10"))]
    data = {"uz_control_ugam": {"stable_forest_ha": 900.0, "rows": rows}}
    load = lambda p: data.get(p.stem) if p.parent.name == "radiometry" else None  # noqa: E731
    txt = ct._radiometry_section(load)
    assert "none (all years are 04.00 or later)" in txt and "BOA offset is removed in every year" in txt
    assert "0.0080 in B02" in txt
    rows[2]["B02"] = 0.14
    assert "must be checked" in ct._radiometry_section(load)


def test_firms_chunks_of_five_days_and_errors_without_key(tmp_path, monkeypatch):
    from datetime import date

    from pipeline.c4 import ancillary

    calls = []

    class Resp:
        def __init__(self, status, text):
            self.status_code, self.text = status, text

        def raise_for_status(self):
            pass

        def json(self):
            return {"current_transactions": 0, "transaction_limit": 5000}

    def fake_get(url, timeout, headers):
        if "mapkey_status" in url:
            return Resp(200, "{}")
        calls.append(url)
        if "/BAD/" in url:
            return Resp(400, "Invalid day range. Expects [1..5]. secretkey123")
        return Resp(200, "latitude,longitude,acq_date\n40.0,68.5,2020-07-03\n")

    monkeypatch.setenv("FIRMS_MAP_KEY", "secretkey123")
    monkeypatch.setattr(ancillary.requests, "get", fake_get)
    monkeypatch.setattr(config, "FIRMS_SOURCES", ("MODIS_SP",))
    hs = ancillary.firms_hotspots((68.0, 39.5, 68.9, 40.1), date(2020, 7, 1), date(2020, 7, 12), 32642,
                                  cache_dir=tmp_path)
    assert hs.checked and len(calls) == 3  # 5 + 5 + 2 days
    assert all(u.rstrip("/").split("/")[-2] in ("5", "2") for u in calls)
    hs2 = ancillary.firms_hotspots((68.0, 39.5, 68.9, 40.1), date(2020, 7, 1), date(2020, 7, 12), 32642,
                                   cache_dir=tmp_path)
    assert len(calls) == 3 and len(hs2.points_utm) == len(hs.points_utm)  # answers cached
    monkeypatch.setattr(config, "FIRMS_SOURCES", ("BAD",))
    bad = ancillary.firms_hotspots((68.0, 39.5, 68.9, 40.1), date(2020, 7, 1), date(2020, 7, 3), 32642,
                                   cache_dir=tmp_path)
    assert not bad.checked and "Expects [1..5]" in bad.note and "secretkey123" not in bad.note


def test_firms_waits_for_the_transaction_window(tmp_path, monkeypatch):
    from datetime import date

    from pipeline.c4 import ancillary

    status = iter([4990, 4990, 0, 0, 0])  # full, full, then free (one read after the refusal)
    data = iter([(400, "Exceeding allowed transaction limit."), (200, "latitude,longitude,acq_date\n"),
                 (200, "latitude,longitude,acq_date\n")])
    sent = []

    class Resp:
        def __init__(self, status, text, js=None):
            self.status_code, self.text, self._js = status, text, js

        def raise_for_status(self):
            pass

        def json(self):
            return self._js

    def fake_get(url, timeout, headers):
        if "mapkey_status" in url:
            return Resp(200, "", {"current_transactions": next(status), "transaction_limit": 5000})
        sent.append(url)
        return Resp(*next(data))

    monkeypatch.setenv("FIRMS_MAP_KEY", "k")
    monkeypatch.setattr(ancillary.requests, "get", fake_get)
    monkeypatch.setattr(ancillary.time, "sleep", lambda s: None)
    monkeypatch.setattr(config, "FIRMS_SOURCES", ("MODIS_SP",))
    monkeypatch.setattr(config, "FIRMS_WORKERS", 1)
    hs = ancillary.firms_hotspots((68.0, 39.5, 68.9, 40.1), date(2020, 7, 1), date(2020, 7, 10), 32642,
                                  cache_dir=tmp_path)
    assert hs.checked and len(sent) == 3  # no data request while the key was full; the refused one repeated


class _Resp:
    def __init__(self, status, text, js=None):
        self.status_code, self.text, self._js = status, text, js

    def raise_for_status(self):
        pass

    def json(self):
        return self._js


def _firms(monkeypatch, tmp_path, fake_get, days, workers=1):
    from datetime import date, timedelta

    from pipeline.c4 import ancillary

    monkeypatch.setenv("FIRMS_MAP_KEY", "k")
    monkeypatch.setattr(ancillary.requests, "get", fake_get)
    monkeypatch.setattr(ancillary.time, "sleep", lambda s: None)
    monkeypatch.setattr(config, "FIRMS_SOURCES", ("MODIS_SP",))
    monkeypatch.setattr(config, "FIRMS_WORKERS", workers)
    start = date(2020, 7, 1)
    return ancillary.firms_hotspots((68.0, 39.5, 68.9, 40.1), start, start + timedelta(days=days - 1), 32642,
                                    cache_dir=tmp_path)


def test_firms_bad_status_answer_fails_fast(tmp_path, monkeypatch):
    sent = []

    for answer, note in [({"error": "Invalid API call."}, "no transaction limit"), (["x"], "unexpected answer")]:
        def fake_get(url, timeout, headers, answer=answer):
            if "mapkey_status" in url:
                return _Resp(200, "", answer)
            sent.append(url)
            return _Resp(200, "latitude,longitude,acq_date\n")

        hs = _firms(monkeypatch, tmp_path, fake_get, 5)
        assert not hs.checked and note in hs.note and not sent


def test_firms_full_status_after_a_refusal_is_not_an_invalid_key(tmp_path, monkeypatch):
    # each batch overshoots: refused, then the status shows the key full; three such rounds must not end the fetch
    status = iter([0, 4990, 4990, 0, 4990, 4990, 0, 4990, 4990, 0])
    data = iter([(400, "Exceeding allowed transaction limit.")] * 3 + [(200, "latitude,longitude,acq_date\n")] * 2)
    sent = []

    def fake_get(url, timeout, headers):
        if "mapkey_status" in url:
            return _Resp(200, "", {"current_transactions": next(status), "transaction_limit": 5000})
        sent.append(url)
        return _Resp(*next(data))

    hs = _firms(monkeypatch, tmp_path, fake_get, 10)
    assert hs.checked and len(sent) == 5


def test_firms_requests_running_at_a_refusal_are_not_sent_again(tmp_path, monkeypatch):
    import threading

    sent, lock, first = [], threading.Lock(), threading.Event()

    def fake_get(url, timeout, headers):
        if "mapkey_status" in url:
            return _Resp(200, "", {"current_transactions": 0, "transaction_limit": 5000})
        with lock:
            sent.append(url)
        if url.rstrip("/").endswith("/2020-07-01") and not first.is_set():
            first.set()
            return _Resp(400, "Exceeding allowed transaction limit.")
        threading.Event().wait(0.1)  # still running when the refusal comes
        return _Resp(200, "latitude,longitude,acq_date\n")

    hs = _firms(monkeypatch, tmp_path, fake_get, 40, workers=4)  # 8 chunks of 5 days
    assert hs.checked and len(sent) == 9 and len(set(sent)) == 8  # only the refused chunk twice


def test_cause_recomputed_from_published_evidence():
    import itertools
    import math

    from pipeline import cause as cm
    from validation import challenge4_text as ct

    for dndvi, dnbr, pp, fc, rd, dndbi in itertools.product(
            (-0.25, -0.35), (0.05, 0.30, None), (0.2, 0.6), (None, 0, 2), (None, 50.0, 500.0, math.inf), (0.02, 0.2)):
        c = cm.classify(dndvi, dnbr, pp, fc, rd, dndbi)
        props = {"cause_evidence": c.cause_evidence, "roads_checked": rd is not None, "firms_checked": fc is not None,
                 "firms_count": fc, "mean_dnbr": dnbr, "mean_dndbi": dndbi}
        for other in (dndvi, dndvi + 0.08, dndvi - 0.08):
            got, want = ct._recause(props, other), cm.classify(other, dnbr, pp, fc, rd, dndbi)
            assert (got.presumed_cause, got.cause_confidence) == (want.presumed_cause, want.cause_confidence)


def test_labelled_sheet_section(tmp_path):
    from validation import challenge4_text as ct

    pts = [{"id": f"P{i:03d}", "lon": 69.0 + i / 1000, "lat": 41.0, "stratum": "predicted_loss" if i <= 4 else
            "predicted_no_loss", "pred_threshold": i <= 4} for i in range(1, 9)]
    m = {"aoi": "c4_x_2023_2024", "pair": "2023_2024", "period_before": "2023-07-01/2023-08-31",
         "period_after": "2024-07-01/2024-08-31", "allocation": {"predicted_loss": 4, "predicted_no_loss": 4},
         "stratum_pixels": {"predicted_loss": 100, "predicted_no_loss": 10000}, "points": pts}
    final = ["loss", "loss", "no_loss", "unsure", "no_loss", "no_loss", "no_loss", "loss"]
    emi = {"P002": "no_loss", "P008": "", "P004": "loss"}  # her originals where the review records a difference

    def write(name, rows, head):
        (tmp_path / name).write_text("\n".join([head] + rows) + "\n", encoding="utf-8")

    write("labels_c4_x_2023_2024.csv", [f"{p['id']},{p['lon']},{p['lat']},{lab}" for p, lab in zip(pts, final)],
          "point_id,lon,lat,label")
    write("claude_labels_c4_x_2023_2024.csv", [f"{p['id']},{lab}" for p, lab in zip(pts, final)], "point_id,label")
    write("label_review_c4_x_2023_2024.csv", [f"{k},{v},{final[int(k[1:]) - 1]},{final[int(k[1:]) - 1]},x"
                                               for k, v in emi.items()], "point_id,emi_original,claude_blind,final,note")
    text = "\n".join(ct._labelled_sheet(tmp_path, m))
    assert "covers only pair 2023_2024" in text and "Claude, an AI" in text and "after seeing the AI's labels" in text
    assert "accepted the AI's label on 3 of 3" in text and "Emi left P008 empty" in text
    assert "| predicted_loss | 100 | 4 | 3 | 2 | 1 |" in text  # final labels: 3 used, 2 loss, 1 unsure
    assert "1 is (P008)" in text  # the only loss point of predicted_no_loss in the final labels
    assert ct._labelled_sheet(tmp_path / "missing", m) is None
    first = [emi.get(p["id"], lab) for p, lab in zip(pts, final)]
    write("emi_labels_c4_x_2023_2024.csv", [f"{p['id']},{p['lon']},{p['lat']},{lab}" for p, lab in zip(pts, first)],
          "point_id,lon,lat,label")
    assert "it matches the emi_original column" in "\n".join(ct._labelled_sheet(tmp_path, m))
    first[0] = "no_loss"  # P001 differs from the final label but is not a review point
    write("emi_labels_c4_x_2023_2024.csv", [f"{p['id']},{p['lon']},{p['lat']},{lab}" for p, lab in zip(pts, first)],
          "point_id,lon,lat,label")
    assert "does **not** match" in "\n".join(ct._labelled_sheet(tmp_path, m))
