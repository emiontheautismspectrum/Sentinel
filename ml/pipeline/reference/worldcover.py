"""Forest mask "before" from ESA WorldCover 10 m v200 (2021), class 10 = Tree cover.

Data: https://esa-worldcover.org/en/data-access (3x3 degree Cloud Optimized GeoTIFFs in
EPSG:4326 on the public AWS bucket `esa-worldcover`, tile named by its south-west
corner). The class legend ("10 Tree cover") is embedded in every tile's metadata.
"""

from __future__ import annotations

import logging
import math
from pathlib import Path

import numpy as np
import rasterio

from .. import config
from ..aoi import Grid
from ..errors import PipelineError
from ..period import Period
from ..raster_io import write_geotiff
from ._warp import grid_bounds_wgs84, warp_tiles_to_grid

log = logging.getLogger(__name__)


def mask_age_warning(before: Period) -> str | None:
    """Warn when the forest mask is newer than the start of the 'before' period.

    Forest cleared between the start of 'before' and the WorldCover year is not in
    the mask, so that loss can neither be detected nor evaluated.
    """
    if before.start.year >= config.WORLDCOVER_YEAR:
        return None
    return (
        f"The forest mask is ESA WorldCover {config.WORLDCOVER_YEAR}, but the 'before' period starts in "
        f"{before.start.year}: forest cleared before {config.WORLDCOVER_YEAR} is missing from the mask, "
        "so that loss can be neither detected nor evaluated."
    )


def tile_name(lat_sw: int, lon_sw: int) -> str:
    return f"{'N' if lat_sw >= 0 else 'S'}{abs(lat_sw):02d}{'E' if lon_sw >= 0 else 'W'}{abs(lon_sw):03d}"


def tiles_for_bounds(west: float, south: float, east: float, north: float, step: int = config.WORLDCOVER_TILE_DEG) -> list[str]:
    lats = range(math.floor(south / step) * step, math.floor(north / step) * step + step, step)
    lons = range(math.floor(west / step) * step, math.floor(east / step) * step + step, step)
    return [tile_name(lat, lon) for lat in lats for lon in lons]


def landcover(grid: Grid, cache_dir: Path = config.CACHE_DIR, year: int = config.WORLDCOVER_YEAR) -> np.ndarray:
    """WorldCover class codes of `year` (2020 or 2021) on the grid (uint8, 0 = no data). Cached per grid."""
    if year not in config.WORLDCOVER_URLS:
        raise PipelineError(f"No ESA WorldCover map for {year} (available: {sorted(config.WORLDCOVER_URLS)}).")
    cache = cache_dir / "reference" / f"worldcover_{year}_{grid.key()}.tif"
    if cache.exists():
        with rasterio.open(cache) as src:
            return src.read(1)
    urls = [config.WORLDCOVER_URLS[year].format(tile=t) for t in tiles_for_bounds(*grid_bounds_wgs84(grid))]
    classes, used = warp_tiles_to_grid(urls, grid, src_nodata=config.WORLDCOVER_NODATA)
    if not used:
        raise PipelineError("No ESA WorldCover tile exists for this AOI (outside the product's coverage?).")
    write_geotiff(cache, [classes], grid, names=["worldcover_class"], nodata=config.WORLDCOVER_NODATA)
    return classes


def forest_mask(grid: Grid, cache_dir: Path = config.CACHE_DIR, year: int = config.WORLDCOVER_YEAR) -> np.ndarray:
    """True where WorldCover `year` (default 2021) says Tree cover."""
    return landcover(grid, cache_dir, year) == config.WORLDCOVER_TREE_CLASS
