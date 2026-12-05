"""Baseline change detector: a single threshold on the NDVI difference.

loss = forest_before AND (NDVI_after - NDVI_before) <= threshold

Only pixels inside the AOI that have a valid NDVI in both periods can be flagged.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .. import config


@dataclass
class ThresholdResult:
    loss: np.ndarray  # (H, W) bool
    dndvi: np.ndarray  # (H, W) float32, NaN where undefined
    decidable: np.ndarray  # (H, W) bool: forest & AOI & NDVI defined in both periods
    params: dict = field(default_factory=dict)
    version: str = config.MODEL_VERSION


def detect_loss(
    ndvi_before: np.ndarray,
    ndvi_after: np.ndarray,
    forest_before: np.ndarray,
    aoi_mask: np.ndarray | None = None,
    threshold: float = config.DNDVI_THRESHOLD,
) -> ThresholdResult:
    dndvi = np.full(ndvi_before.shape, np.nan, dtype=np.float32)
    both = np.isfinite(ndvi_before) & np.isfinite(ndvi_after)
    np.subtract(ndvi_after, ndvi_before, out=dndvi, where=both)

    decidable = both & forest_before.astype(bool)
    if aoi_mask is not None:
        decidable &= aoi_mask
    loss = np.zeros(dndvi.shape, dtype=bool)
    np.less_equal(dndvi, threshold, out=loss, where=decidable)
    return ThresholdResult(loss=loss, dndvi=dndvi, decidable=decidable, params={"dndvi_threshold": float(threshold)})
