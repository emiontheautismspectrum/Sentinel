"""Small helpers to write and read GeoTIFFs on the pipeline grid."""

from __future__ import annotations

import os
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
    tags: dict[str, str] | None = None,
) -> Path:
    """Write 2-D arrays (all the same dtype) as bands of one compressed GeoTIFF.

    The file is written under a temporary name and renamed at the end, so an
    interrupted write never leaves a truncated file that looks complete (caches).
    """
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
    tmp = path.with_name(path.name + ".part")
    with rasterio.open(tmp, "w", **profile) as dst:
        for i, arr in enumerate(arrays, start=1):
            dst.write(arr.astype(dtype, copy=False), i)
            if names:
                dst.set_band_description(i, names[i - 1])
        if tags:
            dst.update_tags(**tags)
    os.replace(tmp, path)
    return path

