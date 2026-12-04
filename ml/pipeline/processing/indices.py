"""Vegetation indices as normalized differences of surface reflectance.

NDVI = (B08 - B04) / (B08 + B04)
NBR  = (B08 - B12) / (B08 + B12)
NDMI = (B08 - B11) / (B08 + B11)

Pixels where an input is NaN (no data) or the denominator is zero get NaN, and no
numpy warning is raised. Downstream masks always test `np.isfinite` explicitly.
"""

from __future__ import annotations

from typing import Mapping

import numpy as np

INDEX_BANDS = {"NDVI": ("B08", "B04"), "NBR": ("B08", "B12"), "NDMI": ("B08", "B11")}


def normalized_difference(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    a = np.asarray(a, dtype=np.float32)
    b = np.asarray(b, dtype=np.float32)
    num = a - b  # NaN propagates silently
    den = a + b
    out = np.full(np.broadcast_shapes(a.shape, b.shape), np.nan, dtype=np.float32)
    ok = np.isfinite(num) & np.isfinite(den) & (den != 0)
    np.divide(num, den, out=out, where=ok)
    # Slightly negative reflectance (possible after offset correction) can push the
    # ratio outside [-1, 1]; clip so all indices stay in their defined range.
    np.clip(out, -1.0, 1.0, out=out)
    return out


def ndvi(bands: Mapping[str, np.ndarray]) -> np.ndarray:
    return normalized_difference(bands["B08"], bands["B04"])


def nbr(bands: Mapping[str, np.ndarray]) -> np.ndarray:
    return normalized_difference(bands["B08"], bands["B12"])


def ndmi(bands: Mapping[str, np.ndarray]) -> np.ndarray:
    return normalized_difference(bands["B08"], bands["B11"])


def compute_indices(bands: Mapping[str, np.ndarray]) -> dict[str, np.ndarray]:
    return {name: normalized_difference(bands[a], bands[b]) for name, (a, b) in INDEX_BANDS.items()}
