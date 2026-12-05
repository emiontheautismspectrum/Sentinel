"""Loss mask -> polygons with areas; drop patches below the minimum mapping unit."""

from __future__ import annotations

from dataclasses import dataclass

import geopandas as gpd
import numpy as np
from rasterio import features
from shapely.geometry import Polygon, mapping, shape
from shapely.geometry.polygon import orient

from .. import config
from ..aoi import Grid, round_coords
from .area import area_ha


@dataclass
class Patches:
    polygons: list[Polygon]  # in the grid CRS, largest first
    areas_ha: list[float]
    mask: np.ndarray  # loss mask with the dropped patches removed
    dropped: int  # number of patches below the minimum area

    @property
    def total_area_ha(self) -> float:
        return float(sum(self.areas_ha))


def polygonize(
    mask: np.ndarray,
    grid: Grid,
    min_area_ha: float = config.MIN_PATCH_HA,
    connectivity: int = config.PATCH_CONNECTIVITY,
) -> Patches:
    mask = mask.astype(bool)
    kept: list[tuple[Polygon, float]] = []
    dropped = 0
    if mask.any():
        for geom, _ in features.shapes(
            mask.astype(np.uint8), mask=mask, transform=grid.transform, connectivity=connectivity
        ):
            poly = shape(geom)
            a = area_ha(poly, grid.epsg)
            if a >= min_area_ha:
                kept.append((poly, a))
            else:
                dropped += 1
    kept.sort(key=lambda pa: pa[1], reverse=True)

    filtered = np.zeros(grid.shape, dtype=bool)
    if kept:
        # Polygon edges lie on pixel edges, so the pixel-centre rule recovers the exact pixels.
        burned = features.rasterize(
            [(p, 1) for p, _ in kept], out_shape=grid.shape, transform=grid.transform, fill=0, dtype="uint8"
        )
        filtered = (burned == 1) & mask
    return Patches(polygons=[p for p, _ in kept], areas_ha=[a for _, a in kept], mask=filtered, dropped=dropped)


def to_feature_collection(patches: Patches, grid: Grid, decimals: int = config.GEOJSON_COORD_DECIMALS) -> dict:
    """GeoJSON FeatureCollection in EPSG:4326 (RFC 7946: lon/lat, counter-clockwise exteriors)."""
    wgs84 = gpd.GeoSeries(patches.polygons, crs=grid.crs).to_crs("EPSG:4326")
    features_out = []
    for i, (poly, a) in enumerate(zip(wgs84, patches.areas_ha), start=1):
        geom = orient(poly, sign=1.0)
        features_out.append(
            {
                "type": "Feature",
                "id": i,
                "geometry": round_coords(mapping(geom), decimals),
                "properties": {"area_ha": round(a, 4), "cause": None, "became": None, "confidence": None},
            }
        )
    return {"type": "FeatureCollection", "features": features_out}

