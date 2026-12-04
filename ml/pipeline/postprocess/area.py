"""Areas in hectares, always computed in a projected (metric) CRS, never in degrees.

UTM is conformal, not equal-area; within a zone the area scale error is below ~0.2 %,
which is far below the other error sources of this pipeline.
"""

from __future__ import annotations

import numpy as np
from pyproj import CRS
from shapely.geometry.base import BaseGeometry

from ..aoi import Grid

M2_PER_HA = 10_000.0


def _require_projected(crs: CRS | int | str) -> None:
    crs = CRS.from_user_input(crs)
    if not crs.is_projected:
        raise ValueError(f"Area needs a projected CRS, got {crs.to_string()}")


def area_ha(geom: BaseGeometry, crs: CRS | int | str) -> float:
    _require_projected(crs)
    return float(geom.area) / M2_PER_HA


def mask_area_ha(mask: np.ndarray, grid: Grid) -> float:
    _require_projected(grid.epsg)
    return float(np.count_nonzero(mask)) * grid.pixel_area_m2 / M2_PER_HA
