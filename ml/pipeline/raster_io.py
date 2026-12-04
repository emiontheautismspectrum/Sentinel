"""Small helpers to write and read GeoTIFFs on the pipeline grid."""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

import numpy as np
import rasterio

from .aoi import Grid


def write_geotiff(
    path: Path,
    arrays: Sequence[np.ndarray],
    grid: Grid,
    names: Sequence[str] | None = None,
    nodata: float | int | None = None,
) -> Path:
    """Write 2-D arrays (all the same dtype) as bands of one compressed GeoTIFF."""
    path.parent.mkdir(parents=True, exist_ok=True)
    dtype = arrays[0].dtype
    if dtype == bool:
        arrays, dtype = [a.astype("uint8") for a in arrays], np.dtype("uint8")
    profile = {
        "driver": "GTiff",
        "width": grid.width,
        "height": grid.height,
        "count": len(arrays),
        "dtype": dtype,
        "crs": grid.crs.to_wkt(),
        "transform": grid.transform,
        "compress": "deflate",
        "tiled": True,
        "blockxsize": 256,
        "blockysize": 256,
    }
    if grid.width < 256 or grid.height < 256:
        profile.update(tiled=False)
        profile.pop("blockxsize")
        profile.pop("blockysize")
    if nodata is not None:
        profile["nodata"] = nodata
    with rasterio.open(path, "w", **profile) as dst:
        for i, arr in enumerate(arrays, start=1):
            dst.write(arr.astype(dtype, copy=False), i)
            if names:
                dst.set_band_description(i, names[i - 1])
    return path


def read_geotiff(path: Path) -> tuple[np.ndarray, list[str | None]]:
    """Return (bands, descriptions); bands has shape (count, H, W)."""
    with rasterio.open(path) as src:
        return src.read(), list(src.descriptions)
