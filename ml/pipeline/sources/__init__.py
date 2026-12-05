"""Imagery sources. Every source returns a SceneStack on the pipeline grid.

Contract (shared by `copernicus` and `local_files`):
- one entry per acquisition date inside the period, sorted by date;
- spectral bands B02, B03, B04, B08, B11, B12 as int16 digital numbers (DN) on the
  10 m pipeline grid, harmonized so that reflectance = (DN + S2_DN_OFFSET) * S2_DN_SCALE
  (no BOA_ADD_OFFSET left), with config.S2_DN_NODATA (-32768) as no data;
- the SCL band as uint8 on the same grid (nearest-neighbour resampled).
"""

from __future__ import annotations

from dataclasses import dataclass, field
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
    input_offset: int = 0  # BOA_ADD_OFFSET found in the inputs (0 or -1000), already removed
    warnings: list[str] = field(default_factory=list)  # e.g. dropped files; copied to result.json
    offset_confirmed: bool = True  # input_offset confirmed independently (or explicit / backend)
    offset_basis: str = "backend collection metadata"

    def __post_init__(self) -> None:
        t = len(self.dates)
        expected = (t, *self.grid.shape)
        for name, arr in self.bands.items():
            if arr.shape != expected:
                raise ValueError(f"band {name} has shape {arr.shape}, expected {expected}")
        if self.scl.shape != expected:
            raise ValueError(f"SCL has shape {self.scl.shape}, expected {expected}")
