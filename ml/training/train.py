"""Train the Random Forest and choose its probability threshold on the val split.

    python -m training.train

Reads data/training/pixels_{train,val}.parquet (`training.sample`), fits
RandomForestClassifier(class_weight="balanced", fixed seed, config.RF_PARAMS),
scans config.RF_THRESHOLD_GRID on the val pixels and keeps the threshold with the
highest F1. The test split and every evaluation AOI are never read here.

Writes ml/artifacts/rf_<version>.joblib (gitignored) and rf_<version>.json:
feature list and order, threshold, data manifests, val metrics, top feature
importances, library versions.
"""

from __future__ import annotations

import argparse
import json
import logging
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline import config
from pipeline.errors import PipelineError
from pipeline.features import FEATURE_NAMES, FEATURE_SET, check_feature_names
from pipeline.models.rf import artifact_paths, model_sha256, predict_proba
from pipeline.validation import scores

from .leakage import LeakageError

log = logging.getLogger("training.train")


def _load(split: str, data_dir: Path) -> tuple[np.ndarray, np.ndarray, dict]:
    pq, js = data_dir / f"pixels_{split}.parquet", data_dir / f"pixels_{split}.json"
    if not pq.exists() or not js.exists():
        raise PipelineError(f"{pq} not found; run `python -m training.sample --split {split}` first")
    info = json.loads(js.read_text(encoding="utf-8"))
    if info["split"] != split:
        raise LeakageError(f"{js.name} holds split {info['split']}")
    check_feature_names(info["features"], js.name)
    df = pd.read_parquet(pq)
    if df["tile"].astype(str).str.contains("_TEST_").any():
        raise LeakageError(f"test tiles found in {pq.name}")
    return df[FEATURE_NAMES].to_numpy(np.float32), df["label"].to_numpy().astype(bool), info


def confusion_at(prob: np.ndarray, y: np.ndarray, thr: float) -> dict[str, int]:
    p = prob >= thr
    return {"tp": int(np.sum(p & y)), "fp": int(np.sum(p & ~y)), "fn": int(np.sum(~p & y)), "tn": int(np.sum(~p & ~y))}


def choose_threshold(prob: np.ndarray, y: np.ndarray, grid=config.RF_THRESHOLD_GRID) -> tuple[float, list[dict]]:
    """Threshold with the highest F1 (ties: the lower threshold)."""
    curve = []
    for thr in grid:
        cm = confusion_at(prob, y, thr)
        curve.append({"threshold": float(thr), **scores(cm)})
    best = max(curve, key=lambda c: (c["f1"] or 0.0, -c["threshold"]))
    return best["threshold"], curve


def versions() -> dict:
    import joblib
    import sklearn

    return {"python": platform.python_version(), "scikit-learn": sklearn.__version__, "numpy": np.__version__,
            "pandas": pd.__version__, "joblib": joblib.__version__}


def train(data_dir: Path = config.TRAINING_DIR, artifacts_dir: Path = config.ARTIFACTS_DIR,
          version: str = config.RF_VERSION, rf_params: dict | None = None, seed: int = config.RANDOM_SEED) -> dict:
    import joblib
    from sklearn.ensemble import RandomForestClassifier

    x_tr, y_tr, info_tr = _load("train", data_dir)
    x_va, y_va, info_va = _load("val", data_dir)
    if not y_tr.any() or y_tr.all():
        raise PipelineError("train pixels must contain both classes")
    params = dict(config.RF_PARAMS if rf_params is None else rf_params)
    if isinstance(params.get("max_samples"), int):
        params["max_samples"] = min(params["max_samples"], len(y_tr))
    rf = RandomForestClassifier(random_state=seed, **params)
    t0 = time.perf_counter()
    rf.fit(x_tr, y_tr.astype(np.uint8))
    fit_s = time.perf_counter() - t0
    log.info("fitted %d trees on %d pixels in %.1f s", len(rf.estimators_), len(y_tr), fit_s)

    prob_va = predict_proba(rf, x_va)
    thr, curve = choose_threshold(prob_va, y_va)
    cm = confusion_at(prob_va, y_va, thr)
    imp = sorted(zip(FEATURE_NAMES, rf.feature_importances_), key=lambda kv: -kv[1])

    artifacts_dir.mkdir(parents=True, exist_ok=True)
    model_path, meta_path = artifact_paths(version, artifacts_dir)
    joblib.dump(rf, model_path, compress=3)
    meta = {
        "version": version,
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "estimator": "sklearn.ensemble.RandomForestClassifier",
        "params": {**params, "random_state": seed},
        "feature_set": FEATURE_SET,
        "features": FEATURE_NAMES,
        "threshold": thr,
        "threshold_rule": "maximum F1 on the val pixels over config.RF_THRESHOLD_GRID",
        "data": {"train": info_tr, "val": info_va},
        "val_metrics": {"threshold": thr, "confusion_matrix": cm, **scores(cm)},
        "val_curve": curve,
        "feature_importances": [{"feature": f, "importance": round(float(v), 5)} for f, v in imp],
        "fit_seconds": round(fit_s, 1),
        # Lets a clone without the (untracked) joblib tell fresh results from stale ones.
        "model_sha256": model_sha256(model_path),
        "libraries": versions(),
    }
    meta_path.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    log.info("threshold %.2f: val precision %s recall %s F1 %s -> %s", thr, meta["val_metrics"]["precision"],
             meta["val_metrics"]["recall"], meta["val_metrics"]["f1"], meta_path)
    for f, v in imp[:10]:
        log.info("  %-14s %.4f", f, v)
    return meta


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Train the RF and choose its threshold on val.")
    p.add_argument("--version", default=config.RF_VERSION)
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    try:
        train(version=args.version)
    except PipelineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
