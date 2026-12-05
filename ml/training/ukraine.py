"""Read Ukraine dataset tiles and build their forest-before masks.

A tile is a 256 x 256 GeoTIFF on a 10 m grid in EPSG:3857 (Web Mercator), so its
ground pixel size is 10 m x cos(latitude), about 6.5 m in Ukraine. Channels 1-6
are the bands B2, B3, B4, B8, B11, B12 as surface reflectance (0..1, float32);
channels 7-10 (the dataset's own indices) are not used, see `pipeline.features`.

Forest before (2017): Hansen treecover2000 >= config.UKR_FOREST_TREECOVER_MIN and
no Hansen loss before 2017, nearest-neighbour onto the tile grid. Hansen comes
through Earth Engine (`pipeline.reference.hansen`), cached per tile.
"""

from __future__ import annotations

import json
import logging
import math
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio
from pyproj import Transformer

from pipeline import config
from pipeline.aoi import Grid
from pipeline.errors import PipelineError

log = logging.getLogger(__name__)

PAIR_FIRST_YEAR = int(config.UKR_PERIOD[:4])  # 2017
PAIR_LAST_YEAR = int(config.UKR_PERIOD[-4:])  # 2020


@dataclass
class Tile:
    tile: str
    split: str
    before: dict[str, np.ndarray]  # pipeline band name -> reflectance
    after: dict[str, np.ndarray]
    label: np.ndarray  # bool, dataset change mask (label > 0)
    forest: np.ndarray  # bool, forest before (Hansen)
    grid: Grid
    pixel_m: float  # ground size of a pixel
    lossyear: np.ndarray  # Hansen lossyear on the tile grid (0 = none, k = 2000 + k)


def manifest(split: str, root: Path = config.UKR_DIR) -> dict:
    path = root / f"manifest_{split}.json"
    if not path.exists():
        raise PipelineError(f"{path} not found; run `python -m training.fetch --split {split}` first")
    return json.loads(path.read_text(encoding="utf-8"))


def read_grid(path: Path) -> Grid:
    with rasterio.open(path) as src:
        if src.crs is None or src.crs.to_epsg() != 3857:
            raise PipelineError(f"{path.name}: expected EPSG:3857, found {src.crs}")
        return Grid(epsg=3857, transform=src.transform, width=src.width, height=src.height)


def ground_pixel_m(grid: Grid) -> float:
    """Ground size of a Web Mercator pixel at the tile centre (scale factor 1/cos(lat))."""
    left, bottom, right, top = grid.bounds
    _, lat = Transformer.from_crs(3857, 4326, always_xy=True).transform((left + right) / 2, (bottom + top) / 2)
    return grid.pixel_size * math.cos(math.radians(lat))


def tile_bounds_wgs84(grid: Grid) -> tuple[float, float, float, float]:
    left, bottom, right, top = grid.bounds
    t = Transformer.from_crs(3857, 4326, always_xy=True)
    (w, e), (s, n) = zip(*(t.transform(x, y) for x, y in ((left, bottom), (right, top))))
    return w, s, e, n


def read_bands(path: Path) -> dict[str, np.ndarray]:
    with rasterio.open(path) as src:
        if src.count < len(config.UKR_BANDS):
            raise PipelineError(f"{path.name}: {src.count} bands, expected at least {len(config.UKR_BANDS)}")
        # Declared nodata becomes NaN, so fill values never reach the features.
        data = src.read(list(range(1, len(config.UKR_BANDS) + 1)), masked=True).astype(np.float32).filled(np.nan)
    return {config.UKR_TO_PIPELINE_BAND[b]: data[i] for i, b in enumerate(config.UKR_BANDS)}


def read_label(path: Path) -> np.ndarray:
    with rasterio.open(path) as src:
        lab = src.read(1)
    return np.nan_to_num(lab, nan=0.0) > 0  # dataset card: binary_mask = label > 0


def ensure_ee_project() -> None:
    os.environ.setdefault("EE_PROJECT", config.EE_PROJECT_DEFAULT)


def hansen_for(grid: Grid):
    from pipeline.reference.hansen import load_hansen

    ensure_ee_project()
    return load_hansen(grid)


def forest_before(hansen) -> np.ndarray:
    ly = hansen.lossyear
    no_earlier_loss = (ly == 0) | (ly >= PAIR_FIRST_YEAR - 2000)
    return (hansen.treecover2000 >= config.UKR_FOREST_TREECOVER_MIN) & no_earlier_loss


def load_tile(ref: dict, root: Path = config.UKR_DIR) -> Tile:
    grid = read_grid(root / ref["before"])
    for k in ("after", "label"):
        if read_grid(root / ref[k]) != grid:
            raise PipelineError(f"{ref['tile']}: {k} is not on the grid of the before image")
    hansen = hansen_for(grid)
    return Tile(
        tile=ref["tile"], split=ref["split"],
        before=read_bands(root / ref["before"]), after=read_bands(root / ref["after"]),
        label=read_label(root / ref["label"]), forest=forest_before(hansen), grid=grid,
        pixel_m=ground_pixel_m(grid), lossyear=hansen.lossyear,
    )


def prefetch_hansen(split: str, workers: int = 8, root: Path = config.UKR_DIR) -> int:
    """Fill the Hansen cache for every tile of a split (parallel Earth Engine requests)."""
    refs = manifest(split, root)["tiles"]
    grids = [read_grid(root / r["before"]) for r in refs]
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(hansen_for, grids))
    return len(grids)


def label_window_check(split: str, root: Path = config.UKR_DIR) -> dict:
    """Which Hansen loss-year window reproduces the dataset labels best (pooled IoU),
    and how many label pixels fall inside the forest-before mask."""
    windows = [(a, b) for a in range(2016, 2020) for b in range(2018, 2022) if a <= b]
    inter = {w: 0 for w in windows}
    union = {w: 0 for w in windows}
    n_label = n_label_forest = 0
    for ref in manifest(split, root)["tiles"]:
        t = load_tile(ref, root)
        n_label += int(t.label.sum())
        n_label_forest += int((t.label & t.forest).sum())
        for a, b in windows:
            h = (t.lossyear >= a - 2000) & (t.lossyear <= b - 2000)
            inter[(a, b)] += int((h & t.label).sum())
            union[(a, b)] += int((h | t.label).sum())
    iou = {f"{a}-{b}": round(inter[(a, b)] / union[(a, b)], 4) if union[(a, b)] else None for a, b in windows}
    best = max(iou, key=lambda k: iou[k] or -1)
    return {"split": split, "label_pixels": n_label, "label_pixels_in_forest_mask": n_label_forest,
            "share_in_forest_mask": round(n_label_forest / n_label, 4) if n_label else None,
            "hansen_window_iou": iou, "best_window": best}
