"""Per-pixel features for the Random Forest, shared by training and inference.

Both sources go through this one function, so the model sees the same features
in training (Ukraine dataset tiles) and in the pipeline (CDSE composites):

- the 6 spectral bands before and after, surface reflectance 0..1, in the order
  of the dataset's channels 1-6 (B2, B3, B4, B8, B11, B12 = pipeline B02, B03,
  B04, B08, B11, B12);
- NDVI, NBR, NDMI before and after, always recomputed from the bands with
  `processing.indices` (the dataset's own index channels are not used);
- the after - before difference of each index.

The list and order are saved with the model (`FEATURE_NAMES`); loading a model
whose list differs raises an error instead of predicting with shuffled inputs.
"""

from __future__ import annotations

from typing import Mapping

import numpy as np

from . import config
from .errors import PipelineError
from .processing.indices import INDEX_BANDS, normalized_difference

FEATURE_SET = "s2_bitemporal_v1"
BANDS = config.S2_SPECTRAL_BANDS
INDICES = tuple(INDEX_BANDS)  # NDVI, NBR, NDMI
FEATURE_NAMES = (
    [f"{b}_before" for b in BANDS]
    + [f"{b}_after" for b in BANDS]
    + [f"{i}_before" for i in INDICES]
    + [f"{i}_after" for i in INDICES]
    + [f"d{i}" for i in INDICES]
)


def build_features(before: Mapping[str, np.ndarray], after: Mapping[str, np.ndarray]) -> np.ndarray:
    """Stack features to shape (..., n_features) float32.

    `before` / `after` map pipeline band names to reflectance arrays of one shape.
    Pixels with any missing input get NaN features; `valid_rows` finds them.
    """
    missing = [b for b in BANDS if b not in before or b not in after]
    if missing:
        raise PipelineError(f"features need bands {list(BANDS)}; missing {missing}")
    layers = [np.asarray(before[b], np.float32) for b in BANDS] + [np.asarray(after[b], np.float32) for b in BANDS]
    idx_before = {i: normalized_difference(before[a], before[b]) for i, (a, b) in INDEX_BANDS.items()}
    idx_after = {i: normalized_difference(after[a], after[b]) for i, (a, b) in INDEX_BANDS.items()}
    layers += [idx_before[i] for i in INDICES] + [idx_after[i] for i in INDICES]
    layers += [idx_after[i] - idx_before[i] for i in INDICES]
    out = np.stack(layers, axis=-1).astype(np.float32, copy=False)
    assert out.shape[-1] == len(FEATURE_NAMES)
    return out


def valid_rows(x: np.ndarray) -> np.ndarray:
    """True where every feature of a pixel is finite."""
    return np.isfinite(x).all(axis=-1)


def check_feature_names(expected: list[str], source: str) -> None:
    """Raise if a saved model was trained on a different feature list or order."""
    if list(expected) != list(FEATURE_NAMES):
        diff = [(i, a, b) for i, (a, b) in enumerate(zip(expected, FEATURE_NAMES)) if a != b][:3]
        raise PipelineError(
            f"feature mismatch: {source} was trained on {len(expected)} features {list(expected)}, "
            f"the pipeline builds {len(FEATURE_NAMES)} ({FEATURE_SET}); first differences (position, model, "
            f"pipeline): {diff}. Retrain the model or use the matching code version."
        )
