"""Imagery sources. Every source returns a SceneStack on the pipeline grid.

Contract (shared by `copernicus` and `local_files`):
- one entry per acquisition date inside the period, sorted by date;
- spectral bands B02, B03, B04, B08, B11, B12 as int16 digital numbers (DN) on the
  10 m pipeline grid, where reflectance = (DN + S2_DN_OFFSET) * S2_DN_SCALE and DN 0
  means no data;
- the SCL band as uint8 on the same grid (nearest-neighbour resampled).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np

from ..aoi import Grid
from ..period import Period


@dataclass
class SceneStack:
    period: Period
    grid: Grid
    dates: list[date]
    bands: dict[str, np.ndarray]  # band -> (T, H, W) int16 DN (CDSE delivers int16)
    scl: np.ndarray  # (T, H, W) uint8

    def __post_init__(self) -> None:
        t = len(self.dates)
        expected = (t, *self.grid.shape)
        for name, arr in self.bands.items():
            if arr.shape != expected:
                raise ValueError(f"band {name} has shape {arr.shape}, expected {expected}")
        if self.scl.shape != expected:
            raise ValueError(f"SCL has shape {self.scl.shape}, expected {expected}")
