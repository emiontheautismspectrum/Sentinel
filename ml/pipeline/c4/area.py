"""Study area of a Challenge 4 run: a district (or an AOI), its 10 m UTM grid, the
forest processing domain and the tiles in which imagery is requested.

- Geometry: Polygon or MultiPolygon in EPSG:4326 (districts are not limited to the
  100 km2 of pipeline.run). UTM zone of the centroid (both districts: 42N).
- Grid: 10 m, aligned to whole C4_TILE_M (10 km) in UTM, so every tile is an exact
  window of the grid.
- Domain: district & (WorldCover 2020 OR 2021 tree cover, dilated by
  C4_DOMAIN_BUFFER_M with a square window), rounded up to whole C4_DOMAIN_CELL_M
  (1 km) cells. Only domain pixels are processed; everything else in the district is
  non-forest by both maps.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import shapely
from affine import Affine
from pyproj import Transformer
from rasterio import features
from scipy import ndimage
from shapely.geometry import MultiPolygon, Polygon, box, mapping, shape
from shapely.ops import unary_union

from .. import config
from ..aoi import Grid, round_coords, utm_epsg
from ..errors import PipelineError

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Tile:
    tile_id: str  # "T<row>_<col>" in tiles of the grid
    row0: int  # pixel window in the area grid
    col0: int
    height: int
    width: int

    def grid(self, parent: Grid) -> Grid:
        t = parent.transform * Affine.translation(self.col0, self.row0)
        return Grid(epsg=parent.epsg, transform=t, width=self.width, height=self.height)

    @property
    def window(self) -> tuple[slice, slice]:
        return slice(self.row0, self.row0 + self.height), slice(self.col0, self.col0 + self.width)


@dataclass
class StudyArea:
    name: str
    kind: str  # "district" or "aoi"
    geometry_wgs84: Polygon | MultiPolygon
    geometry_utm: Polygon | MultiPolygon
    epsg: int
    grid: Grid
    properties: dict = field(default_factory=dict)

    @property
    def area_km2(self) -> float:
        return self.geometry_utm.area / 1e6

    def key(self) -> str:
        geom = json.dumps(round_coords(mapping(self.geometry_wgs84), 7), sort_keys=True)
        return hashlib.sha256((geom + self.grid.key()).encode()).hexdigest()[:16]

    def mask(self) -> np.ndarray:
        """True for grid pixels whose centre is inside the area."""
        return features.geometry_mask([self.geometry_utm], out_shape=self.grid.shape,
                                      transform=self.grid.transform, invert=True)


def load_area(path: Path, kind: str = "district") -> StudyArea:
    path = Path(path)
    if not path.is_file():
        raise PipelineError(f"Study area file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if data.get("type") == "FeatureCollection":
        if len(data.get("features") or []) != 1:
            raise PipelineError(f"{path.name}: expected exactly one feature.")
        data = data["features"][0]
    props = (data.get("properties") or {}) if data.get("type") == "Feature" else {}
    geom = shape(data["geometry"] if data.get("type") == "Feature" else data)
    if not isinstance(geom, (Polygon, MultiPolygon)) or geom.is_empty or not geom.is_valid:
        raise PipelineError(f"{path.name}: the geometry must be a valid Polygon or MultiPolygon.")
    c = geom.centroid
    lat_lo, lat_hi = config.AOI_EXPECTED_LAT
    lon_lo, lon_hi = config.AOI_EXPECTED_LON
    if not (lat_lo <= c.y <= lat_hi and lon_lo <= c.x <= lon_hi):
        raise PipelineError(f"{path.name}: centroid {c.x:.3f}, {c.y:.3f} is outside the expected region.")
    epsg = utm_epsg(c.x, c.y)
    to_utm = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True).transform
    geom_utm = shapely.transform(geom, to_utm, interleaved=False)
    name = str(props.get("name") or path.stem)
    return StudyArea(name=name, kind=kind, geometry_wgs84=geom, geometry_utm=geom_utm, epsg=epsg,
                     grid=aligned_grid(geom_utm, epsg), properties=props)


def aligned_grid(geom_utm, epsg: int, pixel: float = config.PIXEL_SIZE_M, align: float = config.C4_TILE_M) -> Grid:
    minx, miny, maxx, maxy = geom_utm.bounds
    left, bottom = math.floor(minx / align) * align, math.floor(miny / align) * align
    right, top = math.ceil(maxx / align) * align, math.ceil(maxy / align) * align
    return Grid(epsg=epsg, transform=Affine(pixel, 0.0, left, 0.0, -pixel, top),
                width=int(round((right - left) / pixel)), height=int(round((top - bottom) / pixel)))


def tree_union(wc2020: np.ndarray, wc2021: np.ndarray) -> np.ndarray:
    tree = config.WORLDCOVER_TREE_CLASS
    return (wc2020 == tree) | (wc2021 == tree)


def domain_cells(tree: np.ndarray, area_mask: np.ndarray, pixel_m: float = config.PIXEL_SIZE_M,
                 buffer_m: float = config.C4_DOMAIN_BUFFER_M, cell_m: float = config.C4_DOMAIN_CELL_M) -> np.ndarray:
    """(rows, cols) boolean array of cells in the domain.

    A cell is in the domain if it holds an area pixel and a tree pixel lies within
    `buffer_m` (square window) of one of its pixels. The grid must be a whole number
    of cells (guaranteed by aligned_grid).
    """
    k = int(round(cell_m / pixel_m))
    h, w = tree.shape
    if h % k or w % k:
        raise ValueError("grid is not a whole number of cells")
    b = int(round(buffer_m / pixel_m))
    grown = ndimage.maximum_filter(tree.astype(np.uint8), size=2 * b + 1, mode="constant") > 0 if b else tree
    occ = grown.reshape(h // k, k, w // k, k).any(axis=(1, 3))
    inside = area_mask.reshape(h // k, k, w // k, k).any(axis=(1, 3))
    return occ & inside


def cells_to_pixels(cells: np.ndarray, k: int) -> np.ndarray:
    return np.repeat(np.repeat(cells, k, axis=0), k, axis=1)


def make_tiles(cells: np.ndarray, grid: Grid, cell_m: float = config.C4_DOMAIN_CELL_M,
               tile_m: float = config.C4_TILE_M) -> list[Tile]:
    """Tiles (C4_TILE_M squares, windows of the grid) holding at least one domain cell."""
    k = int(round(cell_m / grid.pixel_size))
    per = int(round(tile_m / cell_m))
    tiles = []
    for tr in range(math.ceil(cells.shape[0] / per)):
        for tc in range(math.ceil(cells.shape[1] / per)):
            if cells[tr * per:(tr + 1) * per, tc * per:(tc + 1) * per].any():
                r0, c0 = tr * per * k, tc * per * k
                tiles.append(Tile(f"T{tr:03d}_{tc:03d}", r0, c0, min(per * k, grid.height - r0),
                                  min(per * k, grid.width - c0)))
    return tiles


def tile_features(cells: np.ndarray, tiles: list[Tile], grid: Grid, pad_m: float = 2 * config.PIXEL_SIZE_M,
                  cell_m: float = config.C4_DOMAIN_CELL_M) -> dict:
    """GeoJSON FeatureCollection (EPSG:4326): per tile the union of its domain cells,
    padded by `pad_m` so the UTM edges are covered after the lon/lat round trip."""
    k = int(round(cell_m / grid.pixel_size))
    to_wgs = Transformer.from_crs(f"EPSG:{grid.epsg}", "EPSG:4326", always_xy=True).transform
    left, top = grid.transform.c, grid.transform.f
    feats = []
    for t in tiles:
        r0, c0 = t.row0 // k, t.col0 // k
        sub = cells[r0:r0 + math.ceil(t.height / k), c0:c0 + math.ceil(t.width / k)]
        squares = [box(left + (c0 + c) * cell_m, top - (r0 + r + 1) * cell_m,
                       left + (c0 + c + 1) * cell_m, top - (r0 + r) * cell_m)
                   for r, c in zip(*np.nonzero(sub))]
        geom = unary_union(squares).buffer(pad_m, join_style="mitre").simplify(1.0)
        geom = shapely.transform(geom, to_wgs, interleaved=False)
        feats.append({"type": "Feature", "properties": {"tile_id": t.tile_id},
                      "geometry": round_coords(mapping(geom), 7)})
    return {"type": "FeatureCollection", "features": feats}
