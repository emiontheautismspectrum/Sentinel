"""Forest mask of a Challenge 4 pair: WorldCover tree cover + forest-context filter.

Rule (config.py, written before any run with it, values not tuned):
- Pairs starting before 2021 use the UNION of WorldCover 2020 (v100) and 2021 (v200)
  tree cover (class 10); later pairs WorldCover 2021 alone (config.baseline_mask_years).
- Forest-context filter (config.C4_FOREST_*): a tree pixel stays only if
  1. its 8-connected patch of (unfiltered) tree cover of those years, counted over the
     whole processing grid, is at least C4_FOREST_MIN_PATCH_HA, and
  2. no cropland (40) or built-up (50) pixel of the same years lies within
     C4_FOREST_FARM_DIST_M, measured between pixel centres (a disc of radius
     C4_FOREST_FARM_DIST_M / pixel size). A pixel that is tree in one map and
     cropland/built-up in the other is at 0 m and is removed.
The filter targets tree rows along fields, trees in villages and towns, and small
orchards, which WorldCover maps as tree cover but which are not forest stands.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage

from .. import config


def tree_cover(wcs: list[np.ndarray]) -> np.ndarray:
    out = np.zeros(wcs[0].shape, bool)
    for wc in wcs:
        out |= wc == config.WORLDCOVER_TREE_CLASS
    return out


def farm_cover(wcs: list[np.ndarray]) -> np.ndarray:
    out = np.zeros(wcs[0].shape, bool)
    for wc in wcs:
        out |= np.isin(wc, config.C4_FOREST_FARM_CLASSES)
    return out


def disc(radius_px: float) -> np.ndarray:
    r = int(np.floor(radius_px))
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    return (yy * yy + xx * xx) <= radius_px * radius_px + 1e-9


def large_patches(tree: np.ndarray, min_px: int, connectivity: int = 8) -> np.ndarray:
    """True for pixels of `tree` whose connected patch has at least `min_px` pixels."""
    structure = np.ones((3, 3), bool) if connectivity == 8 else ndimage.generate_binary_structure(2, 1)
    labels, n = ndimage.label(tree, structure=structure)
    if n == 0:
        return np.zeros(tree.shape, bool)
    big = np.bincount(labels.ravel()) >= min_px
    big[0] = False
    return big[labels]


def near_farm(farm: np.ndarray, dist_m: float, pixel_m: float) -> np.ndarray:
    """True within `dist_m` (centre to centre) of a farm pixel."""
    if not farm.any():
        return np.zeros(farm.shape, bool)
    return ndimage.binary_dilation(farm, structure=disc(dist_m / pixel_m))


def forest_context(wcs: list[np.ndarray], pixel_m: float = config.PIXEL_SIZE_M) -> tuple[np.ndarray, np.ndarray]:
    """(unfiltered tree cover, filtered forest) on the grid of `wcs`."""
    tree = tree_cover(wcs)
    if not config.C4_FOREST_FILTER:
        return tree, tree
    min_px = int(np.ceil(config.C4_FOREST_MIN_PATCH_HA * 1e4 / (pixel_m * pixel_m) - 1e-9))
    keep = large_patches(tree, min_px, config.C4_FOREST_CONNECTIVITY)
    keep &= ~near_farm(farm_cover(wcs), config.C4_FOREST_FARM_DIST_M, pixel_m)
    return tree, keep
