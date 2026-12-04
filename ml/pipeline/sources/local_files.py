"""Read pre-downloaded Sentinel-2 L2A scenes from GeoTIFFs (offline source).

Same output contract as `copernicus` (see `sources/__init__.py`). Input layout:

    data/inputs/                    (or --inputs-dir)
      <anything>_2023-06-14_<anything>.tif   one acquisition per file; the date is
      <anything>_20230619_<anything>.tif     taken from YYYY-MM-DD or YYYYMMDD in the name

Each file holds B02, B03, B04, B08, B11, B12 (DN) and SCL. Bands are matched by
their band description; files without descriptions must have exactly these 7 bands
in this order. Any CRS/resolution is accepted: bands are resampled onto the 10 m
pipeline grid with nearest neighbour. Pixels outside a file's footprint become no
data (DN 0, SCL 0). Only files whose date falls inside the period are used.
"""

from __future__ import annotations

import logging
import re
from datetime import date
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import Resampling, reproject

from .. import config
from ..aoi import AOI, Grid
from ..errors import PipelineError
from ..period import Period
from . import SceneStack

log = logging.getLogger(__name__)

_DATE_RE = re.compile(r"(?<!\d)(\d{4})-?(\d{2})-?(\d{2})(?!\d)")


def date_from_name(name: str) -> date | None:
    for y, m, d in _DATE_RE.findall(name):
        try:
            return date(int(y), int(m), int(d))
        except ValueError:
            continue
    return None


def _band_indexes(src: rasterio.DatasetReader, path: Path) -> dict[str, int]:
    desc = [(d or "").strip().upper() for d in src.descriptions]
    if all(b in desc for b in config.S2_ALL_BANDS):
        return {b: desc.index(b) + 1 for b in config.S2_ALL_BANDS}
    if src.count == len(config.S2_ALL_BANDS) and not any(desc):
        return {b: i + 1 for i, b in enumerate(config.S2_ALL_BANDS)}
    raise PipelineError(
        f"{path.name}: cannot identify bands {', '.join(config.S2_ALL_BANDS)} "
        f"(descriptions: {src.descriptions}, count: {src.count})."
    )


def read_scene(path: Path, grid: Grid) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """One scene file -> (spectral DN bands, SCL) on the pipeline grid."""
    with rasterio.open(path) as src:
        idx = _band_indexes(src, path)
        out = {}
        for band, i in idx.items():
            dtype = np.uint8 if band == config.S2_SCL_BAND else np.uint16
            dst = np.zeros(grid.shape, dtype=dtype)
            reproject(
                source=rasterio.band(src, i),
                destination=dst,
                src_nodata=src.nodata if src.nodata is not None else 0,
                dst_transform=grid.transform,
                dst_crs=grid.crs,
                dst_nodata=0,
                resampling=Resampling.nearest,
            )
            out[band] = dst
    scl = out.pop(config.S2_SCL_BAND)
    return out, scl


def stack_from_files(files: list[tuple[date, Path]], aoi: AOI, period: Period) -> SceneStack:
    """Build a SceneStack from per-date GeoTIFFs (shared by both sources)."""
    files = sorted(f for f in files if period.contains(f[0]))
    if not files:
        raise PipelineError(f"Period {period.label}: no Sentinel-2 scenes found.")
    grid = aoi.grid
    t = len(files)
    bands = {b: np.zeros((t, *grid.shape), dtype=np.uint16) for b in config.S2_SPECTRAL_BANDS}
    scl = np.zeros((t, *grid.shape), dtype=np.uint8)
    for k, (_, path) in enumerate(files):
        scene, scl[k] = read_scene(path, grid)
        for b in config.S2_SPECTRAL_BANDS:
            bands[b][k] = scene[b]
    return SceneStack(period=period, grid=grid, dates=[d for d, _ in files], bands=bands, scl=scl)


def fetch_scenes(aoi: AOI, period: Period, inputs_dir: Path = config.INPUTS_DIR) -> SceneStack:
    inputs_dir = Path(inputs_dir)
    if not inputs_dir.is_dir():
        raise PipelineError(f"Local inputs folder not found: {inputs_dir}")
    files = []
    for path in sorted(inputs_dir.rglob("*")):
        if path.suffix.lower() not in (".tif", ".tiff"):
            continue
        day = date_from_name(path.name)
        if day is None:
            log.warning("skipping %s: no date in the file name", path.name)
            continue
        files.append((day, path))
    return stack_from_files(files, aoi, period)
