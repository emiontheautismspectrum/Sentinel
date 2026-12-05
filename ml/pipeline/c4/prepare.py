"""Load a study area and build its forest domain and tiles (WorldCover 2020 + 2021).

The domain (where imagery is requested) uses the unfiltered union of both maps' tree
cover; the forest mask of a pair (Prepared.forest) is the stage-4 rule in forest.py.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .. import config
from ..reference.worldcover import landcover
from .area import StudyArea, Tile, cells_to_pixels, domain_cells, load_area, make_tiles, tile_features, tree_union

log = logging.getLogger(__name__)


@dataclass
class Prepared:
    area: StudyArea
    area_mask: np.ndarray  # (H, W) bool: pixel centre inside the area
    worldcover: dict[int, np.ndarray]  # year -> class codes (uint8) on the area grid
    cells: np.ndarray  # domain cells (bool)
    domain: np.ndarray  # (H, W) bool: area & domain cells
    tiles: list[Tile]
    features: dict  # GeoJSON of the tiles' domain cells (EPSG:4326), for openEO
    bbox: tuple[float, float, float, float]  # UTM bounds of the domain cells
    _masks: dict = field(default_factory=dict, repr=False)

    def _mask(self, mask_key: int) -> tuple[np.ndarray, np.ndarray]:
        from .forest import forest_context

        years = config.baseline_mask_years(mask_key)
        k = (years, config.C4_FOREST_FILTER, config.C4_FOREST_MIN_PATCH_HA, config.C4_FOREST_CONNECTIVITY,
             config.C4_FOREST_FARM_DIST_M, tuple(config.C4_FOREST_FARM_CLASSES))
        if k not in self._masks:
            tree, forest = forest_context([self.worldcover[y] for y in years], self.area.grid.pixel_size)
            self._masks[k] = (tree & self.area_mask, forest & self.area_mask)
        return self._masks[k]

    def forest(self, mask_key: int) -> np.ndarray:
        """Forest mask of pairs whose baseline_mask_year is `mask_key` (2020: union + filter, 2021: 2021 + filter)."""
        return self._mask(mask_key)[1]

    def tree_cover(self, mask_key: int) -> np.ndarray:
        """The same WorldCover tree cover before the forest-context filter."""
        return self._mask(mask_key)[0]

    @property
    def domain_km2(self) -> float:
        return float(self.domain.sum()) * self.area.grid.pixel_area_m2 / 1e6


def area_path(district: str | None = None, aoi: Path | None = None) -> tuple[Path, str]:
    if aoi is not None:
        return Path(aoi), "aoi"
    return config.DISTRICTS_DIR / f"{district}.geojson", "district"


def prepare(path: Path, kind: str) -> Prepared:
    area = load_area(path, kind)
    g = area.grid
    log.info("%s %s: %.0f km2, EPSG:%d, grid %d x %d px", kind, area.name, area.area_km2, area.epsg, g.width, g.height)
    amask = area.mask()
    wc = {y: landcover(g, year=y) for y in sorted(config.WORLDCOVER_URLS)}
    cells = domain_cells(tree_union(wc[2020], wc[2021]), amask)
    k = int(round(config.C4_DOMAIN_CELL_M / g.pixel_size))
    domain = cells_to_pixels(cells, k)[: g.height, : g.width] & amask
    tiles = make_tiles(cells, g)
    rows, cols = np.nonzero(cells)
    left, top = g.transform.c, g.transform.f
    cm = config.C4_DOMAIN_CELL_M
    bbox = (left + cols.min() * cm, top - (rows.max() + 1) * cm, left + (cols.max() + 1) * cm, top - rows.min() * cm)
    prep = Prepared(area, amask, wc, cells, domain, tiles, tile_features(cells, tiles, g), bbox)
    km2 = g.pixel_area_m2 / 1e6
    log.info("domain: %.0f km2 in %d cells of %g km, %d tiles of %g km; tree cover 2020 %.0f km2, 2021 %.0f km2",
             prep.domain_km2, int(cells.sum()), cm / 1000, len(tiles), config.C4_TILE_M / 1000,
             ((wc[2020] == config.WORLDCOVER_TREE_CLASS) & amask).sum() * km2,
             ((wc[2021] == config.WORLDCOVER_TREE_CLASS) & amask).sum() * km2)
    return prep
