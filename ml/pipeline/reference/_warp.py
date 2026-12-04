"""Read the part of (remote or local) EPSG:4326 tiles that covers the pipeline grid
and resample it onto the grid with nearest neighbour (categorical data)."""

from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Iterable

import numpy as np
import rasterio
from rasterio.errors import RasterioIOError
from rasterio.warp import Resampling, reproject, transform_bounds
from rasterio.windows import Window, from_bounds

from .. import config
from ..aoi import Grid

log = logging.getLogger(__name__)


def grid_bounds_wgs84(grid: Grid) -> tuple[float, float, float, float]:
    """(west, south, east, north) of the grid; edges densified so curved UTM edges are covered."""
    return transform_bounds(grid.crs, "EPSG:4326", *grid.bounds, densify_pts=21)


def warp_tiles_to_grid(
    sources: Iterable[str],
    grid: Grid,
    dtype: str = "uint8",
    fill: int = 0,
    src_nodata: int | None = None,
    band: int = 1,
) -> tuple[np.ndarray, list[str]]:
    """Mosaic the given rasters onto the grid. Returns (array, sources actually read).

    `sources` are URLs (read lazily through GDAL /vsicurl/, only the needed window)
    or local paths. Missing remote tiles (e.g. open ocean) are skipped.
    """
    dst = np.full(grid.shape, fill, dtype=dtype)
    west, south, east, north = grid_bounds_wgs84(grid)
    used: list[str] = []
    with rasterio.Env(**config.GDAL_REMOTE_ENV):
        for source in sources:
            path = f"/vsicurl/{source}" if source.startswith("http") else str(Path(source))
            try:
                src = rasterio.open(path)
            except RasterioIOError as exc:
                log.warning("reference tile not available, skipped: %s (%s)", source, exc)
                continue
            with src:
                pad = 2 * abs(src.res[0])
                win = from_bounds(west - pad, south - pad, east + pad, north + pad, src.transform)
                col0 = max(0, math.floor(win.col_off))
                row0 = max(0, math.floor(win.row_off))
                col1 = min(src.width, math.ceil(win.col_off + win.width))
                row1 = min(src.height, math.ceil(win.row_off + win.height))
                if col1 <= col0 or row1 <= row0:
                    continue
                window = Window(col0, row0, col1 - col0, row1 - row0)
                data = src.read(band, window=window)
                reproject(
                    source=data,
                    destination=dst,
                    src_transform=src.window_transform(window),
                    src_crs=src.crs,
                    src_nodata=src_nodata,
                    dst_transform=grid.transform,
                    dst_crs=grid.crs,
                    dst_nodata=src_nodata,
                    init_dest_nodata=False,
                    resampling=Resampling.nearest,
                )
                used.append(source)
    return dst, used
