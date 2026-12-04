"""Per-observation validity from the Sentinel-2 Scene Classification Layer (SCL).

SCL class codes follow SentiWiki, Sentinel-2 Processing, Level-2A
"Table 3: Scene classification values" (https://sentiwiki.copernicus.eu/web/s2-processing):
0 NO_DATA, 1 SATURATED_OR_DEFECTIVE, 2 CAST_SHADOWS, 3 CLOUD_SHADOWS, 4 VEGETATION,
5 NOT_VEGETATED, 6 WATER, 7 UNCLASSIFIED, 8 CLOUD_MEDIUM_PROBABILITY,
9 CLOUD_HIGH_PROBABILITY, 10 THIN_CIRRUS, 11 SNOW or ICE.

The invalid set lives in config.SCL_INVALID_CLASSES (no data, defective, cloud
shadow, medium/high cloud, cirrus, snow). Class 2 (topographic cast shadow) is kept
on purpose: in mountains it is permanent and masking it would remove whole slopes.
"""

from __future__ import annotations

from typing import Iterable

import numpy as np

from .. import config
from ..sources import SceneStack


def scl_valid(scl: np.ndarray, invalid_classes: Iterable[int] = config.SCL_INVALID_CLASSES) -> np.ndarray:
    """True where the SCL class is usable (not cloud, shadow, cirrus, snow or no data)."""
    return ~np.isin(scl, np.asarray(tuple(invalid_classes), dtype=scl.dtype))


def valid_observations(stack: SceneStack, invalid_classes: Iterable[int] = config.SCL_INVALID_CLASSES) -> np.ndarray:
    """(T, H, W) boolean: SCL says clear AND every spectral band has data (DN != S2_DN_NODATA)."""
    valid = scl_valid(stack.scl, invalid_classes)
    for arr in stack.bands.values():
        valid &= arr != config.S2_DN_NODATA
    return valid
