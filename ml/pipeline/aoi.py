"""Load and validate the area of interest (AOI) and build the pipeline grid.

All raster work and all area calculations happen in the UTM zone of the AOI
centroid, on a 10 m grid snapped to whole multiples of the pixel size (this matches
the native Sentinel-2 10 m grid when the AOI lies in the tile's own UTM zone).
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from affine import Affine
from pyproj import CRS, Transformer
from rasterio import features
import shapely
from shapely.geometry import MultiPolygon, Polygon, mapping, shape
from shapely.validation import explain_validity

from . import config
from .errors import PipelineError


@dataclass(frozen=True)
class Grid:
    """A north-up raster grid in a projected CRS."""

    epsg: int
    transform: Affine
    width: int
    height: int

    @property
    def crs(self) -> CRS:
        return CRS.from_epsg(self.epsg)

    @property
    def shape(self) -> tuple[int, int]:
        return (self.height, self.width)

    @property
    def pixel_size(self) -> float:
        return abs(self.transform.a)

    @property
    def pixel_area_m2(self) -> float:
        return abs(self.transform.a * self.transform.e)

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        """(left, bottom, right, top) in grid CRS units."""
        left, top = self.transform.c, self.transform.f
        return (left, top + self.height * self.transform.e, left + self.width * self.transform.a, top)

    def key(self) -> str:
        """Stable short hash, used in cache keys."""
        payload = json.dumps([self.epsg, list(self.transform)[:6], self.width, self.height])
        return hashlib.sha256(payload.encode()).hexdigest()[:12]


@dataclass(frozen=True)
class AOI:
    name: str
    geometry_wgs84: Polygon
    geometry_utm: Polygon
    epsg: int
    area_km2: float
    grid: Grid
    warnings: tuple[str, ...] = ()

    def hash(self) -> str:
        """Hash of the geometry (rounded to ~1 cm) and grid; used in cache keys."""
        geom = json.dumps(round_coords(mapping(self.geometry_wgs84), 7), sort_keys=True)
        return hashlib.sha256((geom + self.grid.key()).encode()).hexdigest()[:16]

    def mask(self) -> np.ndarray:
        """Boolean array on the grid: True for pixels whose centre is inside the AOI."""
        return features.geometry_mask(
            [self.geometry_utm], out_shape=self.grid.shape, transform=self.grid.transform, invert=True
        )


def utm_epsg(lon: float, lat: float) -> int:
    """EPSG code of the WGS 84 / UTM zone containing (lon, lat).

    Standard 6-degree zones; the Norway/Svalbard exceptions are ignored.
    """
    if not (-180.0 <= lon <= 180.0 and -80.0 <= lat <= 84.0):
        raise PipelineError(f"AOI centroid ({lon:.4f}, {lat:.4f}) is outside the UTM range.")
    zone = min(int((lon + 180.0) // 6) + 1, 60)
    return (32600 if lat >= 0 else 32700) + zone


def make_grid(geom_utm: Polygon, epsg: int, pixel: float = config.PIXEL_SIZE_M) -> Grid:
    """Smallest grid snapped to multiples of `pixel` that covers the geometry."""
    minx, miny, maxx, maxy = geom_utm.bounds
    left = math.floor(minx / pixel) * pixel
    bottom = math.floor(miny / pixel) * pixel
    right = math.ceil(maxx / pixel) * pixel
    top = math.ceil(maxy / pixel) * pixel
    width = int(round((right - left) / pixel))
    height = int(round((top - bottom) / pixel))
    return Grid(epsg=epsg, transform=Affine(pixel, 0.0, left, 0.0, -pixel, top), width=width, height=height)


def load_aoi(
    path: str | Path, max_area_km2: float = config.AOI_MAX_AREA_KM2, allow_outside_region: bool = False
) -> AOI:
    """Read a GeoJSON file with exactly one Polygon in EPSG:4326 and validate it."""
    path = Path(path)
    if not path.is_file():
        raise PipelineError(f"AOI file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))  # tolerate a UTF-8 BOM (Windows editors)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise PipelineError(f"AOI file is not valid JSON: {path} ({exc})") from None

    geometry, properties = _extract_single_geometry(data, path)
    _check_crs(data, path)
    try:
        geom = shape(geometry)
    except Exception as exc:  # shapely raises several types for malformed input
        raise PipelineError(f"AOI geometry cannot be parsed: {exc}") from None

    if isinstance(geom, MultiPolygon):
        if len(geom.geoms) != 1:
            raise PipelineError(f"AOI must be a single polygon, got a MultiPolygon with {len(geom.geoms)} parts.")
        geom = geom.geoms[0]
    if not isinstance(geom, Polygon):
        raise PipelineError(f"AOI must be a Polygon, got {geom.geom_type}.")
    if geom.is_empty:
        raise PipelineError("AOI polygon is empty.")
    if not geom.is_valid:
        raise PipelineError(f"AOI polygon is invalid: {explain_validity(geom)}")
    minx, miny, maxx, maxy = geom.bounds
    if not (-180 <= minx <= maxx <= 180 and -90 <= miny <= maxy <= 90):
        raise PipelineError("AOI coordinates are not longitude/latitude in EPSG:4326.")

    centroid = geom.centroid
    warnings: list[str] = []
    (lat_lo, lat_hi), (lon_lo, lon_hi) = config.AOI_EXPECTED_LAT, config.AOI_EXPECTED_LON
    if not (lat_lo <= centroid.y <= lat_hi and lon_lo <= centroid.x <= lon_hi):
        msg = (
            f"AOI centroid (lon {centroid.x:.4f}, lat {centroid.y:.4f}) is outside the expected region "
            f"(lat {lat_lo:g}..{lat_hi:g}, lon {lon_lo:g}..{lon_hi:g}); check for swapped coordinates "
            "(GeoJSON order is longitude, latitude)."
        )
        if not allow_outside_region:
            raise PipelineError(msg + " Pass --allow-outside-region if the AOI really is there.")
        warnings.append(msg)
    epsg = utm_epsg(centroid.x, centroid.y)
    to_utm = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True).transform
    geom_utm = shapely.transform(geom, to_utm, interleaved=False)
    area_km2 = geom_utm.area / 1e6
    if area_km2 > max_area_km2:
        raise PipelineError(
            f"AOI area is {area_km2:.1f} km2, above the limit of {max_area_km2:g} km2 "
            "(change AOI_MAX_AREA_KM2 in config.py if this is intended)."
        )
    if area_km2 * 1e6 < 100 * config.PIXEL_SIZE_M**2:
        raise PipelineError(f"AOI is too small ({area_km2 * 100:.2f} ha); it must cover at least 100 pixels.")

    name = str(properties.get("name") or path.stem)
    grid = make_grid(geom_utm, epsg)
    bbox_km2 = grid.width * grid.height * grid.pixel_area_m2 / 1e6
    if bbox_km2 > config.AOI_MAX_BBOX_KM2:
        raise PipelineError(
            f"AOI bounding box is {bbox_km2:.1f} km2, above the limit of {config.AOI_MAX_BBOX_KM2:g} km2; "
            "imagery is downloaded for the whole box, so split long or diagonal AOIs."
        )
    return AOI(
        name=name, geometry_wgs84=geom, geometry_utm=geom_utm, epsg=epsg, area_km2=area_km2, grid=grid,
        warnings=tuple(warnings),
    )


def _extract_single_geometry(data, path: Path) -> tuple[dict, dict]:
    """(geometry, properties) of the one polygon in a GeoJSON object; one-line errors only."""
    if not isinstance(data, dict):
        raise PipelineError(f"AOI file {path.name} must contain a GeoJSON object, not a {type(data).__name__}.")
    kind = data.get("type")
    if kind == "FeatureCollection":
        feats = data.get("features")
        if not isinstance(feats, list):
            raise PipelineError(f"AOI file {path.name}: 'features' of the FeatureCollection must be a list.")
        if len(feats) != 1:
            raise PipelineError(f"AOI FeatureCollection must contain exactly one feature, found {len(feats)} in {path}.")
        return _feature_parts(feats[0], path)
    if kind == "Feature":
        return _feature_parts(data, path)
    if kind in ("Polygon", "MultiPolygon"):
        return data, {}
    raise PipelineError(f"Unsupported GeoJSON type {kind!r} in {path}; expected a Polygon feature.")


def _feature_parts(feature, path: Path) -> tuple[dict, dict]:
    if not isinstance(feature, dict) or feature.get("type") != "Feature":
        raise PipelineError(f"AOI file {path.name}: the feature is not a GeoJSON Feature object.")
    geometry = feature.get("geometry")
    if not isinstance(geometry, dict):
        raise PipelineError(f"AOI file {path.name}: the feature has no geometry object.")
    properties = feature.get("properties")
    if properties is None:
        properties = {}
    if not isinstance(properties, dict):
        raise PipelineError(f"AOI file {path.name}: feature 'properties' must be an object or null.")
    return geometry, properties


def _check_crs(data: dict, path: Path) -> None:
    """RFC 7946 GeoJSON is always EPSG:4326; reject files that declare another CRS."""
    crs = data.get("crs")
    if crs is None:
        return
    props = crs.get("properties") if isinstance(crs, dict) else None
    if not isinstance(props, dict):
        raise PipelineError(f"AOI file {path.name}: malformed 'crs' member (expected {{\"properties\": {{\"name\": ...}}}}).")
    name = str(props.get("name", ""))
    if name and not any(tag in name for tag in ("4326", "CRS84")):
        raise PipelineError(f"AOI must be in EPSG:4326, but {path} declares CRS {name!r}.")


def round_coords(obj, ndigits: int):
    if isinstance(obj, float):
        return round(obj, ndigits)
    if isinstance(obj, (list, tuple)):
        return [round_coords(v, ndigits) for v in obj]
    if isinstance(obj, dict):
        return {k: round_coords(v, ndigits) for k, v in obj.items()}
    return obj
