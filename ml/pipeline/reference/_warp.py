"""Read the part of (remote or local) EPSG:4326 tiles that covers the pipeline grid
and resample it onto the grid with nearest neighbour (categorical data)."""

from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Iterable

import numpy as np
import rasterio
import requests
from rasterio.errors import RasterioError
from rasterio.warp import Resampling, reproject, transform_bounds
from rasterio.windows import Window, from_bounds

from .. import config
from ..aoi import Grid
from ..errors import PipelineError

log = logging.getLogger(__name__)


def grid_bounds_wgs84(grid: Grid) -> tuple[float, float, float, float]:
    """(west, south, east, north) of the grid; edges densified so curved UTM edges are covered."""
    return transform_bounds(grid.crs, "EPSG:4326", *grid.bounds, densify_pts=21)


def remote_tile_exists(url: str) -> bool:
    """True if the tile exists, False on HTTP 404 (e.g. no tile over open ocean).

    Any other answer or a network failure raises PipelineError, so a transient
    problem never turns into a silently missing tile.
    """
    try:
        resp = requests.head(url, timeout=60, allow_redirects=True)
    except requests.RequestException as exc:
        raise PipelineError(f"Cannot reach reference tile {url}: {exc}") from None
    if resp.status_code == 404:
        return False
    if resp.status_code != 200:
        raise PipelineError(f"Reference tile {url} answered HTTP {resp.status_code}; try again later.")
    return True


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
    or local paths. Remote tiles that do not exist (HTTP 404) are skipped; any
    other read failure raises PipelineError.
    """
    dst = np.full(grid.shape, fill, dtype=dtype)
    west, south, east, north = grid_bounds_wgs84(grid)
    used: list[str] = []
    with rasterio.Env(**config.GDAL_REMOTE_ENV):
        for source in sources:
            remote = source.startswith("http")
            if remote and not remote_tile_exists(source):
                log.info("no reference tile at %s (HTTP 404), skipped", source)
                continue
            path = f"/vsicurl/{source}" if remote else str(Path(source))
            try:
                with rasterio.open(path) as src:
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
            except RasterioError as exc:
                raise PipelineError(f"Failed to read reference tile {source}: {exc}") from None
            used.append(source)
    return dst, used
