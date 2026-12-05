"""Features, feature-order checks, tiny train/predict, split leakage guards."""

import json
import time

import numpy as np
import pandas as pd
import pytest
import rasterio
from affine import Affine
from pyproj import Transformer

from pipeline import config
from pipeline.errors import PipelineError
from pipeline.features import FEATURE_NAMES, FEATURE_SET, build_features, check_feature_names, valid_rows
from pipeline.models import rf as rfmod
from training import leakage, train


def _bands(rng, shape, nir=0.3, red=0.03):
    return {"B02": np.full(shape, 0.02, np.float32), "B03": np.full(shape, 0.04, np.float32),
            "B04": (red + rng.normal(0, 0.003, shape)).astype(np.float32),
            "B08": (nir + rng.normal(0, 0.01, shape)).astype(np.float32),
            "B11": np.full(shape, 0.15, np.float32), "B12": np.full(shape, 0.07, np.float32)}


def test_features_names_order_and_values(rng):
    before, after = _bands(rng, (4, 5)), _bands(rng, (4, 5), nir=0.15, red=0.08)
    x = build_features(before, after)
    assert x.shape == (4, 5, len(FEATURE_NAMES)) and len(FEATURE_NAMES) == 21
    assert FEATURE_NAMES[:6] == ["B02_before", "B03_before", "B04_before", "B08_before", "B11_before", "B12_before"]
    i = FEATURE_NAMES.index
    ndvi_b = (before["B08"] - before["B04"]) / (before["B08"] + before["B04"])
    np.testing.assert_allclose(x[..., i("NDVI_before")], ndvi_b, rtol=1e-5)
    np.testing.assert_allclose(x[..., i("dNDVI")], x[..., i("NDVI_after")] - x[..., i("NDVI_before")], atol=1e-6)
    before["B04"][0, 0] = np.nan
    assert not valid_rows(build_features(before, after))[0, 0]


def test_feature_order_mismatch_raises():
    swapped = list(FEATURE_NAMES)
    swapped[0], swapped[1] = swapped[1], swapped[0]
    with pytest.raises(PipelineError, match="feature mismatch"):
        check_feature_names(swapped, "rf_test.json")
    with pytest.raises(PipelineError, match="feature mismatch"):
        check_feature_names(FEATURE_NAMES[:-1], "rf_test.json")
    check_feature_names(list(FEATURE_NAMES), "ok")  # identical list passes


def _tiny_pixels(tmp_path, rng, n=3000):
    """Separable synthetic pixels: loss = NIR drop."""
    for split in ("train", "val"):
        y = rng.random(n) < 0.2
        before = _bands(rng, (n,))
        after = _bands(rng, (n,))
        after["B08"] = np.where(y, 0.12, after["B08"]).astype(np.float32)
        after["B04"] = np.where(y, 0.07, after["B04"]).astype(np.float32)
        df = pd.DataFrame(build_features(before, after), columns=FEATURE_NAMES)
        df["label"] = y.astype(np.uint8)
        df["tile"] = pd.Categorical([f"UA_FOREST_CHANGE_{split.upper()}_00001"] * n)
        df.to_parquet(tmp_path / f"pixels_{split}.parquet", index=False)
        info = {"split": split, "features": FEATURE_NAMES, "tile_manifest_sha256": "x" * 64, "pixels": n}
        (tmp_path / f"pixels_{split}.json").write_text(json.dumps(info), encoding="utf-8")


def test_tiny_train_and_predict_under_10s(tmp_path, rng):
    _tiny_pixels(tmp_path, rng)
    t0 = time.perf_counter()
    params = {"n_estimators": 20, "max_depth": 8, "min_samples_leaf": 2, "class_weight": "balanced", "n_jobs": 1}
    meta = train.train(data_dir=tmp_path, artifacts_dir=tmp_path / "art", version="rf_tiny", rf_params=params)
    model = rfmod.load_model("rf_tiny", tmp_path / "art")
    before, after = _bands(rng, (20, 20)), _bands(rng, (20, 20))
    after["B08"][5:10, 5:10], after["B04"][5:10, 5:10] = 0.12, 0.07
    forest = np.ones((20, 20), bool)
    res = rfmod.detect_loss(model, before, after, forest)
    elapsed = time.perf_counter() - t0
    assert elapsed < 10, f"tiny train + predict took {elapsed:.1f} s"
    assert meta["features"] == FEATURE_NAMES and meta["feature_set"] == FEATURE_SET
    assert 0.05 <= meta["threshold"] <= 0.95 and meta["val_metrics"]["f1"] > 0.9
    assert res.loss[5:10, 5:10].all() and res.loss.sum() == 25
    assert len(meta["feature_importances"]) == len(FEATURE_NAMES)


def test_load_model_refuses_reordered_features(tmp_path, rng):
    _tiny_pixels(tmp_path, rng, n=500)
    params = {"n_estimators": 3, "max_depth": 3, "class_weight": "balanced", "n_jobs": 1}
    train.train(data_dir=tmp_path, artifacts_dir=tmp_path / "art", version="rf_x", rf_params=params)
    meta_path = tmp_path / "art" / "rf_x.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["features"] = list(reversed(meta["features"]))
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(PipelineError, match="feature mismatch"):
        rfmod.load_model("rf_x", tmp_path / "art")


def test_training_refuses_test_tiles(tmp_path, rng):
    _tiny_pixels(tmp_path, rng, n=200)
    df = pd.read_parquet(tmp_path / "pixels_train.parquet")
    df["tile"] = pd.Categorical(["UA_FOREST_CHANGE_TEST_00007"] * len(df))
    df.to_parquet(tmp_path / "pixels_train.parquet", index=False)
    with pytest.raises(leakage.LeakageError, match="test tiles"):
        train.train(data_dir=tmp_path, artifacts_dir=tmp_path / "art", version="rf_y",
                    rf_params={"n_estimators": 2, "n_jobs": 1})


# --------------------------------------------------------------------------- leakage
def _tile(root, rel, lon, lat, size_px=256):
    x, y = Transformer.from_crs(4326, 3857, always_xy=True).transform(lon, lat)
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(path, "w", driver="GTiff", width=size_px, height=size_px, count=1, dtype="float32",
                       crs="EPSG:3857", transform=Affine(10, 0, x, 0, -10, y)) as dst:
        dst.write(np.zeros((1, size_px, size_px), np.float32))


def _ref(root, split, n, lon, lat):
    tile = f"UA_FOREST_CHANGE_{split.upper()}_{n:05d}"
    r = {"tile": tile, "split": split, "before": f"{split}/A/{tile}_2017-2020_A.tif",
         "after": f"{split}/A/{tile}_2020-2024_A.tif", "label": f"{split}/label/{tile}_2017-2020_label.tif"}
    for k in ("before", "after", "label"):
        _tile(root, r[k], lon, lat)
    return r


def test_leakage_guards(tmp_path):
    tr = _ref(tmp_path, "train", 1, 30.0, 50.0)
    te_far = _ref(tmp_path, "test", 2, 31.0, 50.0)
    te_overlap = _ref(tmp_path, "test", 3, 30.01, 49.99)  # 256 x 10 m tiles: these two overlap
    leakage.assert_disjoint([tr], [te_far], tmp_path)
    with pytest.raises(leakage.LeakageError, match="overlaps test tile"):
        leakage.assert_disjoint([tr], [te_overlap], tmp_path)
    with pytest.raises(leakage.LeakageError, match="not a train tile"):
        leakage.assert_split_clean("train", [{**te_far, "split": "train"}], tmp_path)
    with pytest.raises(leakage.LeakageError, match="belongs to test"):
        leakage.assert_split_clean("train", [te_far], tmp_path)
    # A training tile on top of a hold-out AOI (uz_test_zaamin, about 68.51 E 39.64 N) must be refused.
    on_aoi = _ref(tmp_path, "train", 4, 68.50, 39.66)
    with pytest.raises(leakage.LeakageError, match="evaluation AOI"):
        leakage.assert_outside_aois([on_aoi], tmp_path, config.AOIS_DIR)
    leakage.assert_outside_aois([tr], tmp_path, config.AOIS_DIR)
    # Without the test manifest the train/test check cannot run, so sampling must stop.
    with pytest.raises(leakage.LeakageError, match="manifest_test.json is missing"):
        leakage.assert_split_clean("train", [tr], tmp_path)
    assert {"uz_test_zaamin.geojson", "uz_demo_namangan.geojson"} <= set(leakage.holdout_aois())


def test_card_fingerprint_guards_the_model_file(tmp_path, rng, monkeypatch):
    _tiny_pixels(tmp_path, rng, n=500)
    params = {"n_estimators": 3, "max_depth": 3, "class_weight": "balanced", "n_jobs": 1}
    meta = train.train(data_dir=tmp_path, artifacts_dir=tmp_path / "art", version="rf_s", rf_params=params)
    model_path = tmp_path / "art" / "rf_s.joblib"
    assert meta["model_sha256"] == rfmod.model_sha256(model_path)
    rfmod.load_model("rf_s", tmp_path / "art")  # the matching pair loads

    # The report reads the fingerprint from the tracked card, so a clone without the
    # joblib still tells fresh results from stale ones; with neither it cannot check.
    from training import report

    monkeypatch.setattr(report.config, "ARTIFACTS_DIR", tmp_path / "art")
    monkeypatch.setattr(rfmod.config, "ARTIFACTS_DIR", tmp_path / "art")
    monkeypatch.setattr(rfmod, "artifact_paths", lambda v, d=tmp_path / "art": (d / f"{v}.joblib", d / f"{v}.json"))
    model_path.rename(tmp_path / "moved.joblib")
    assert report._rf_sha("rf_s") == meta["model_sha256"]
    assert not report._stale(meta["model_sha256"], "rf_s")
    assert report._stale("0" * 64, "rf_s")
    (tmp_path / "art" / "rf_s.json").unlink()
    assert report._rf_sha("rf_s") is None and not report._stale("0" * 64, "rf_s")

    # A joblib that is not the one the card describes is refused.
    train.train(data_dir=tmp_path, artifacts_dir=tmp_path / "art", version="rf_s", rf_params=params)
    card = json.loads((tmp_path / "art" / "rf_s.json").read_text(encoding="utf-8"))
    card["model_sha256"] = "0" * 64
    (tmp_path / "art" / "rf_s.json").write_text(json.dumps(card), encoding="utf-8")
    with pytest.raises(PipelineError, match="SHA-256 differs"):
        rfmod.load_model("rf_s", tmp_path / "art")
