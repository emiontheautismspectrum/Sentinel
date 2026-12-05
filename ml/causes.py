"""Presumed cause per loss polygon, using the pipeline's own rules (pipeline.cause).

For every polygon of a finished single-AOI run we compute what pipeline.cause.classify needs:
mean dNDVI and mean dNBR over its pixels (from the run's indices_*.tif), compactness
(Polsby-Popper in UTM), NASA FIRMS hotspots within 1 km during the change window and the
distance to the nearest OSM road/track. The result is fire / logging / degradation plus a
confidence (high|medium|low) and a one-line evidence string. It is a presumption from
spectral and contextual evidence, not a verified cause.

FIRMS or OSM being unavailable never fails the job: classify() treats the missing input as
"not checked" (lower confidence) and a warning is returned for the API.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio import features
from shapely.geometry import shape
from shapely.ops import transform as shp_transform

from pipeline import cause as cause_mod
from pipeline.c4.ancillary import count_hotspots, firms_hotspots, osm_roads

log = logging.getLogger("causes")
NDVI_BAND, NBR_BAND = 1, 2  # 1-based band order written by pipeline.run: NDVI, NBR, NDMI


def _parse(period: str) -> tuple[date, date]:
    a, b = period.split("/")
    return date.fromisoformat(a), date.fromisoformat(b)


def _means(out_dir: Path, polys_utm: list, epsg_expected: int | None = None):
    """(mean dNDVI, mean dNBR, epsg) per polygon over the run's index rasters."""
    with rasterio.open(out_dir / "indices_before.tif") as b, rasterio.open(out_dir / "indices_after.tif") as a:
        epsg = b.crs.to_epsg()
        dndvi = a.read(NDVI_BAND).astype("float64") - b.read(NDVI_BAND).astype("float64")
        dnbr = b.read(NBR_BAND).astype("float64") - a.read(NBR_BAND).astype("float64")  # Key & Benson sign
        transform, shape_ = b.transform, (b.height, b.width)
    # polygons come in WGS84; project to the raster's UTM CRS
    out = []
    for poly in polys_utm(epsg):
        inside = features.geometry_mask([poly], out_shape=shape_, transform=transform, invert=True, all_touched=True)
        dv, nb = dndvi[inside], dnbr[inside]
        dv, nb = dv[np.isfinite(dv)], nb[np.isfinite(nb)]
        out.append((float(dv.mean()) if dv.size else float("nan"), float(nb.mean()) if nb.size else None))
    return out, epsg


def causes_for_result(feats: list[dict], out_dir: Path, before: str, after: str) -> tuple[list, list[str]]:
    """([Cause | None per feature], warnings). `before`/`after` are 'YYYY-MM-DD/YYYY-MM-DD'."""
    if not feats:
        return [], []
    warnings: list[str] = []
    try:
        geoms = [shape(f["geometry"]) for f in feats]
        holder: dict = {}

        def to_utm(epsg: int):
            t = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True).transform
            holder["utm"] = [shp_transform(t, g) for g in geoms]
            return holder["utm"]

        means, epsg = _means(out_dir, to_utm)
        utm = holder["utm"]
        minx = min(g.bounds[0] for g in geoms) - 0.02
        miny = min(g.bounds[1] for g in geoms) - 0.02
        maxx = max(g.bounds[2] for g in geoms) + 0.02
        maxy = max(g.bounds[3] for g in geoms) + 0.02
        bbox = (minx, miny, maxx, maxy)
        start, end = _parse(before)[0], _parse(after)[1]
        hs = firms_hotspots(bbox, start, min(end, date.today() - timedelta(days=0)), epsg)
        roads = osm_roads(bbox, epsg)
        if not hs.checked:
            warnings.append(f"Fire hotspots (NASA FIRMS) not checked: {hs.note}. Causes rely on dNBR only.")
        if not roads.checked:
            warnings.append(f"Roads (OpenStreetMap) not checked: {roads.note}. Logging evidence is weaker.")
        result = []
        for poly, (mdv, mnb) in zip(utm, means):
            result.append(cause_mod.classify(
                mdv, mnb, cause_mod.polsby_popper(poly),
                count_hotspots(poly, hs, start, end, cause_mod.FIRE_HOTSPOT_RADIUS_M), roads.distance(poly)))
        return result, warnings
    except Exception as exc:  # noqa: BLE001 - causes are optional; the loss result must still be saved
        log.exception("cause classification failed")
        return [None] * len(feats), [f"Loss cause was not determined ({exc.__class__.__name__}: {exc})."]
