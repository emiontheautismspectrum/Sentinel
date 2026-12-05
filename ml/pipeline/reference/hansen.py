"""Hansen / UMD / GLAD Global Forest Change (GFC) reference labels.

Version and encoding (official download page,
https://storage.googleapis.com/earthenginepartners-hansen/GFC-2025-v1.13/download.html,
and the Earth Engine catalog entry UMD/hansen/global_forest_change_2025_v1_13):
- lossyear: 0 = no loss, 1..25 = stand-replacement loss detected primarily in 2001..2025;
- treecover2000: canopy closure in 2000 for vegetation taller than 5 m, percent 0..100.
Native grid: 1 arc-second (~30 m), EPSG:4326, 10x10 degree tiles named by the
north-west corner.

Access: Google Earth Engine when EE_PROJECT is set and Earth Engine initialises,
otherwise the tiles are read directly from the official GLAD/UMD bucket. Either way
the data is resampled to the 10 m pipeline grid with nearest neighbour.
"""

from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio
import requests

from .. import config
from ..aoi import Grid
from ..errors import PipelineError
from ..period import Period
from ..raster_io import write_geotiff
from ._warp import grid_bounds_wgs84, warp_tiles_to_grid

log = logging.getLogger(__name__)

LAYERS = ("lossyear", "treecover2000")


@dataclass
class HansenLayers:
    lossyear: np.ndarray  # uint8, 0 = no loss, k = loss in 2000 + k
    treecover2000: np.ndarray  # uint8 percent
    version: str
    access: str  # "earthengine" or "direct"


def tile_name(lat_top: int, lon_left: int) -> str:
    return f"{abs(lat_top):02d}{'N' if lat_top >= 0 else 'S'}_{abs(lon_left):03d}{'E' if lon_left >= 0 else 'W'}"


def tiles_for_bounds(west: float, south: float, east: float, north: float, step: int = config.HANSEN_TILE_DEG) -> list[str]:
    tops = range(math.floor(south / step) * step + step, math.floor(north / step) * step + 2 * step, step)
    lefts = range(math.floor(west / step) * step, math.floor(east / step) * step + step, step)
    return [tile_name(top, left) for top in tops for left in lefts]


def label_years(before: Period, after: Period) -> tuple[int, int]:
    """Hansen loss years that count as 'loss between the periods'.

    From the year of the midpoint of the 'before' period to the year of the
    midpoint of the 'after' period, both inclusive (summer 2023 vs summer 2024 ->
    2023..2024; Oct 2022-Mar 2023 vs Oct 2023-Mar 2024 -> 2022..2023). Periods
    are limited to 12 months for evaluation, so a midpoint stands for its period.
    """
    return before.midpoint.year, after.midpoint.year


def label_coverage(year_from: int, year_to: int, last_year: int = config.HANSEN_LAST_YEAR) -> tuple[str, str | None]:
    """How much of the label window the Hansen version covers.

    Returns ("complete" | "partial" | "none", warning text or None).
    """
    version = config.HANSEN_VERSION
    if year_to <= last_year:
        return "complete", None
    if year_from > last_year:
        return "none", (
            f"Hansen {version} has loss years up to {last_year}; the whole label window "
            f"{year_from}-{year_to} is later, so precision, recall, F1 and IoU are not computed."
        )
    missing = str(last_year + 1) if year_to == last_year + 1 else f"{last_year + 1}-{year_to}"
    return "partial", (
        f"Hansen {version} has loss years up to {last_year}; labels for {missing} are missing, so the "
        "Hansen loss area and precision are lower bounds and recall is not reliable."
    )


def loss_label(lossyear: np.ndarray, year_from: int, year_to: int) -> np.ndarray:
    """True where Hansen loss year is within [year_from, year_to]."""
    lo, hi = year_from - 2000, year_to - 2000
    return (lossyear >= max(lo, 1)) & (lossyear <= hi)


def load_hansen(grid: Grid, cache_dir: Path = config.CACHE_DIR) -> HansenLayers:
    cache = cache_dir / "reference" / f"hansen_{config.HANSEN_VERSION}_{grid.key()}.tif"
    if cache.exists():
        with rasterio.open(cache) as src:
            access = src.tags().get("access", "cache")
            return HansenLayers(src.read(1), src.read(2), config.HANSEN_VERSION, access)

    arrays, access = None, "direct"
    if os.environ.get("EE_PROJECT"):
        try:
            arrays = _via_earthengine(grid, cache_dir)
            access = "earthengine"
        except Exception as exc:  # any EE failure (auth, quota, network) falls back to the public tiles
            log.warning("Earth Engine access failed (%s); falling back to direct tile download.", exc)
    if arrays is None:
        arrays = _via_direct(grid)

    write_geotiff(
        cache, [arrays["lossyear"], arrays["treecover2000"]], grid, names=list(LAYERS),
        tags={"access": access, "version": config.HANSEN_VERSION},
    )
    return HansenLayers(arrays["lossyear"], arrays["treecover2000"], config.HANSEN_VERSION, access)


def _via_direct(grid: Grid) -> dict[str, np.ndarray]:
    tiles = tiles_for_bounds(*grid_bounds_wgs84(grid))
    out = {}
    for layer in LAYERS:
        urls = [config.HANSEN_URL.format(version=config.HANSEN_VERSION, layer=layer, tile=t) for t in tiles]
        arr, used = warp_tiles_to_grid(urls, grid)
        if not used:
            raise PipelineError(f"No Hansen {layer} tile exists for this AOI ({', '.join(tiles)}).")
        out[layer] = arr
    return out


def _via_earthengine(grid: Grid, cache_dir: Path) -> dict[str, np.ndarray]:
    import ee  # imported lazily: only needed on this path

    ee.Initialize(project=os.environ["EE_PROJECT"])
    west, south, east, north = grid_bounds_wgs84(grid)
    pad = 2 * config.HANSEN_PIXEL_DEG
    region = ee.Geometry.Rectangle([west - pad, south - pad, east + pad, north + pad], proj="EPSG:4326", geodesic=False)
    image = ee.Image(config.HANSEN_EE_ASSET).select(list(LAYERS)).unmask(0).toUint8()
    url = image.getDownloadURL(
        {
            "region": region,
            "crs": "EPSG:4326",
            # native Hansen grid: 1 arc-second, aligned to whole degrees
            "crs_transform": [config.HANSEN_PIXEL_DEG, 0, 0, 0, -config.HANSEN_PIXEL_DEG, 0],
            "format": "GEO_TIFF",
        }
    )
    tmp = cache_dir / "reference" / f"hansen_ee_{grid.key()}_native.tif"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    resp = requests.get(url, timeout=300)
    resp.raise_for_status()
    tmp.write_bytes(resp.content)
    with rasterio.open(tmp) as src:
        names = list(src.descriptions)
    out = {}
    for i, layer in enumerate(LAYERS):
        band = names.index(layer) + 1 if layer in names else i + 1
        out[layer], _ = warp_tiles_to_grid([str(tmp)], grid, band=band)
    return out
