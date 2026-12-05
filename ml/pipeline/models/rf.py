"""Random Forest change detector trained on the Ukraine forest change dataset.

loss = forest_before AND P(loss | features) >= threshold

The model file `ml/artifacts/rf_<version>.joblib` comes with
`rf_<version>.json`: feature list and order, probability threshold (chosen on the
dataset's val split), training data manifest, val metrics and library versions.
Loading checks the feature list against `pipeline.features` and refuses a mismatch.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

import numpy as np

from .. import config
from ..errors import PipelineError
from ..features import FEATURE_SET, build_features, check_feature_names, valid_rows


@dataclass
class RFModel:
    estimator: object  # sklearn RandomForestClassifier
    meta: dict
    path: Path

    @property
    def version(self) -> str:
        return self.meta["version"]

    @property
    def threshold(self) -> float:
        return float(self.meta["threshold"])


@dataclass
class RFResult:
    loss: np.ndarray  # (H, W) bool
    prob: np.ndarray  # (H, W) float32 loss probability, NaN where undecidable
    decidable: np.ndarray  # (H, W) bool: forest & AOI & all features valid
    params: dict = field(default_factory=dict)
    version: str = config.RF_VERSION


def artifact_paths(version: str = config.RF_VERSION, artifacts_dir: Path = config.ARTIFACTS_DIR) -> tuple[Path, Path]:
    return artifacts_dir / f"{version}.joblib", artifacts_dir / f"{version}.json"


def load_model(version: str = config.RF_VERSION, artifacts_dir: Path = config.ARTIFACTS_DIR) -> RFModel:
    model_path, meta_path = artifact_paths(version, artifacts_dir)
    if not model_path.exists() or not meta_path.exists():
        raise PipelineError(
            f"RF model {version} not found in {artifacts_dir} (need {model_path.name} and {meta_path.name}); "
            "train it with `python -m training.train` or run with --model threshold."
        )
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("feature_set") != FEATURE_SET:
        raise PipelineError(f"feature mismatch: {meta_path.name} uses feature set {meta.get('feature_set')!r}, "
                            f"the pipeline builds {FEATURE_SET!r}.")
    check_feature_names(meta.get("features", []), meta_path.name)
    import joblib  # lazy: only the rf path needs scikit-learn

    if meta.get("model_sha256") and model_sha256(model_path) != meta["model_sha256"]:
        raise PipelineError(f"{model_path.name} is not the model its card {meta_path.name} describes "
                            "(SHA-256 differs); retrain or restore the matching pair.")
    est = joblib.load(model_path)
    n_in = getattr(est, "n_features_in_", None)
    if n_in != len(meta["features"]):
        raise PipelineError(f"feature mismatch: {model_path.name} expects {n_in} features, its JSON lists "
                            f"{len(meta['features'])}.")
    return RFModel(est, meta, model_path)


def predict_proba(estimator, x: np.ndarray, batch: int = config.RF_PREDICT_BATCH) -> np.ndarray:
    """P(loss) for rows of x (n, n_features); rows must be finite."""
    out = np.empty(len(x), dtype=np.float32)
    pos = list(estimator.classes_).index(1)
    for i in range(0, len(x), batch):
        out[i:i + batch] = estimator.predict_proba(x[i:i + batch])[:, pos]
    return out


def probability_raster(estimator, before: Mapping[str, np.ndarray], after: Mapping[str, np.ndarray],
                       where: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(prob, decidable): prob is NaN outside `where` or where a feature is missing."""
    x = build_features(before, after)
    decidable = where.astype(bool) & valid_rows(x)
    prob = np.full(decidable.shape, np.nan, dtype=np.float32)
    if decidable.any():
        prob[decidable] = predict_proba(estimator, x[decidable])
    return prob, decidable


def detect_loss(model: RFModel, before: Mapping[str, np.ndarray], after: Mapping[str, np.ndarray],
                forest_before: np.ndarray, aoi_mask: np.ndarray | None = None,
                threshold: float | None = None) -> RFResult:
    where = forest_before.astype(bool)
    if aoi_mask is not None:
        where = where & aoi_mask
    prob, decidable = probability_raster(model.estimator, before, after, where)
    thr = model.threshold if threshold is None else float(threshold)
    loss = np.zeros(prob.shape, dtype=bool)
    np.greater_equal(prob, thr, out=loss, where=decidable)
    return RFResult(loss=loss, prob=prob, decidable=decidable, version=model.version,
                    params={"probability_threshold": thr, "feature_set": FEATURE_SET, "model_file": model.path.name,
                            "model_sha256": model_sha256(model.path)})


def model_sha256(path: Path) -> str:
    """Fingerprint of a saved model: a retrained model under the same version differs."""
    import hashlib

    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def patch_confidence(prob: np.ndarray, patch_mask: np.ndarray, polygons, grid) -> list[float]:
    """Mean predicted probability inside each polygon (pixel-centre rule, like the mask)."""
    from rasterio import features

    polygons = list(polygons)
    if not polygons:
        return []
    # One raster of polygon numbers (patches do not overlap), then sums per number.
    ids = features.rasterize([(poly, i + 1) for i, poly in enumerate(polygons)], out_shape=grid.shape,
                             transform=grid.transform, fill=0, dtype="int32")
    ok = patch_mask & np.isfinite(prob) & (ids > 0)
    n = len(polygons) + 1
    sums = np.bincount(ids[ok], weights=prob[ok].astype(np.float64), minlength=n)
    counts = np.bincount(ids[ok], minlength=n)
    return [round(float(sums[i] / counts[i]), 4) if counts[i] else None for i in range(1, n)]
