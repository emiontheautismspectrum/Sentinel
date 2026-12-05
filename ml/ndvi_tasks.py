"""NDVI products for the territory screens: change zones between two dates and land-cover plots.

Everything is computed from the 8-bit NDVI maps that scenes.py already saved for every usable date
(`<date>_ndvi.png`, value = round((NDVI + 1) / 2 * 254), 255 = no data, EPSG:3857, longest side
<= 640 px). That keeps these tasks fast (seconds, no Copernicus access) at the price of the
maps' resolution: the area of a zone is accurate to the pixel size of the map (about 5-15 m for the
areas we accept), not to the 10 m Sentinel pixel.

Two products:
  * analysis(...): dNDVI between two scene dates -> decline / growth zones, a change image, NDVI
    series of the territory and of the decline zones;
  * plots(...): ESA WorldCover patches (cropland, grassland, trees, ...) of the area with their NDVI
    dynamics, trend and a priority for attention.

A "plot" is a connected patch of one land-cover class, NOT a cadastral parcel, and `kind` is the
WorldCover class, not a crop species.
"""
from __future__ import annotations

import logging
import math
from datetime import date
from pathlib import Path

import numpy as np
from affine import Affine
from PIL import Image
from pyproj import Transformer
from rasterio import features
from scipy import ndimage
from shapely.geometry import mapping, shape
from shapely.ops import transform as shp_transform

log = logging.getLogger("ndvi_tasks")

NODATA = 255
ZONE_DELTA = 0.15            # |dNDVI| that makes a pixel part of a zone
ZONE_MIN_HA = 0.5            # smaller zones are noise at this resolution
MAX_ZONES = 200
PLOT_MIN_HA = 1.0
MAX_PLOTS = 150
TREND_WINDOW_DAYS = 90
TREND_MIN_FALL = 0.02        # NDVI drop per 30 days below which a plot counts as stable (noise level)
PLOT_CLASSES = {10: "tree cover", 20: "shrubland", 30: "grassland", 40: "cropland", 60: "bare / sparse vegetation",
                90: "herbaceous wetland"}  # ESA WorldCover legend; built-up, water, snow are not plots

TO_3857 = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
FROM_3857 = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)


def decode(path: Path) -> np.ndarray:
    """uint8 (H, W) NDVI map as written by scenes.py."""
    return np.asarray(Image.open(path).convert("L"))


def to_ndvi(byte_map: np.ndarray) -> np.ndarray:
    out = byte_map.astype("float32") / 254.0 * 2.0 - 1.0
    out[byte_map == NODATA] = np.nan
    return out


def map_transform(bounds: list[list[float]], shape_hw: tuple[int, int]) -> Affine:
    """Affine of a map in EPSG:3857 from its [[south, west], [north, east]] bounds."""
    (s, w), (n, e) = bounds
    x0, y0 = TO_3857.transform(w, n)
    x1, y1 = TO_3857.transform(e, s)
    h, wd = shape_hw
    return Affine((x1 - x0) / wd, 0, x0, 0, (y1 - y0) / h, y0)


def pixel_area_ha(tr: Affine, lat: float) -> float:
    """Ground area of one map pixel: Web Mercator stretches lengths by 1/cos(lat), areas by 1/cos^2."""
    return abs(tr.a * tr.e) * math.cos(math.radians(lat)) ** 2 / 10_000.0


def _centre_lat(bounds) -> float:
    return (bounds[0][0] + bounds[1][0]) / 2.0


def _geom_to_wgs84(geom):
    return shp_transform(lambda x, y, z=None: FROM_3857.transform(x, y), geom)


def _round(g, nd=6):
    def r(c):
        return [r(x) for x in c] if isinstance(c[0], (list, tuple)) else [round(c[0], nd), round(c[1], nd)]

    m = mapping(g)
    return {"type": m["type"], "coordinates": r(m["coordinates"])}


def _zones(labels: np.ndarray, n: int, dndvi: np.ndarray, before: np.ndarray, after: np.ndarray, tr: Affine,
           px_ha: float, kind: str) -> list[dict]:
    out = []
    sizes = np.bincount(labels.ravel(), minlength=n + 1)
    order = [i for i in np.argsort(-sizes[1:]) + 1 if sizes[i] * px_ha >= ZONE_MIN_HA][:MAX_ZONES]
    keep = np.isin(labels, order)
    for geom, val in features.shapes(np.where(keep, labels, 0).astype("int32"), mask=keep, transform=tr, connectivity=4):
        i = int(val)
        sel = labels == i
        out.append({
            "type": "Feature", "geometry": _round(_geom_to_wgs84(shape(geom))),
            "properties": {"kind": kind, "area_ha": round(float(sizes[i] * px_ha), 2),
                           "mean_dndvi": round(float(np.nanmean(dndvi[sel])), 3),
                           "ndvi_before": round(float(np.nanmean(before[sel])), 3),
                           "ndvi_after": round(float(np.nanmean(after[sel])), 3)},
        })
    out.sort(key=lambda f: -f["properties"]["area_ha"])
    for k, f in enumerate(out, 1):
        f["properties"]["id"] = k
    return out


def change_image(dndvi: np.ndarray) -> np.ndarray:
    """RGBA: red = decline, green = growth, transparent = no data or |dNDVI| < ZONE_DELTA / 3."""
    rgba = np.zeros((*dndvi.shape, 4), dtype=np.uint8)
    d = np.nan_to_num(dndvi, nan=0.0)
    strength = np.clip(np.abs(d) / 0.5, 0, 1)
    dec, gro = d < 0, d > 0
    rgba[dec] = np.stack([np.full(dec.sum(), 215), np.full(dec.sum(), 48), np.full(dec.sum(), 39), np.zeros(dec.sum())], 1)
    rgba[gro] = np.stack([np.full(gro.sum(), 26), np.full(gro.sum(), 152), np.full(gro.sum(), 80), np.zeros(gro.sum())], 1)
    visible = np.isfinite(dndvi) & (np.abs(d) >= ZONE_DELTA / 3)
    rgba[..., 3] = np.where(visible, (60 + 195 * strength).astype(np.uint8), 0)
    return rgba


def analysis(scenes: list[dict], series: list[dict], d0: date, d1: date, out_dir: Path, url_prefix: str) -> dict:
    """Change between two scene dates.

    scenes: rows {date, cloud_pct, ndvi_mean, ndvi_file, preview, bounds}, ndvi_file = Path of the NDVI map.
    series: the territory NDVI series [{date, ndvi}] (all dates).
    """
    by_date = {s["date"]: s for s in scenes}
    a, b = by_date[d0], by_date[d1]
    nb, na = decode(a["ndvi_file"]), decode(b["ndvi_file"])
    if nb.shape != na.shape:
        raise ValueError("the two NDVI maps have different sizes (scenes of different runs)")
    before, after = to_ndvi(nb), to_ndvi(na)
    dndvi = after - before
    bounds = a["bounds"]
    tr = map_transform(bounds, nb.shape)
    px_ha = pixel_area_ha(tr, _centre_lat(bounds))
    valid = np.isfinite(dndvi)

    dec_lab, n_dec = ndimage.label(valid & (dndvi <= -ZONE_DELTA))
    gro_lab, n_gro = ndimage.label(valid & (dndvi >= ZONE_DELTA))
    zones = (_zones(dec_lab, n_dec, dndvi, before, after, tr, px_ha, "decline")
             + _zones(gro_lab, n_gro, dndvi, before, after, tr, px_ha, "growth"))

    out_dir.mkdir(parents=True, exist_ok=True)
    name = f"change_{d0.isoformat()}_{d1.isoformat()}.png"
    Image.fromarray(change_image(dndvi)).save(out_dir / name, optimize=True)

    decline_mask = dec_lab > 0
    zone_series = []
    if decline_mask.any():
        known = {d0: before, d1: after}
        for s in sorted(scenes, key=lambda r: r["date"]):
            arr = known[s["date"]] if s["date"] in known else to_ndvi(decode(s["ndvi_file"]))
            if arr.shape != decline_mask.shape:
                continue
            v = arr[decline_mask]
            v = v[np.isfinite(v)]
            if v.size:
                zone_series.append({"date": s["date"].isoformat(), "ndvi": round(float(v.mean()), 4)})

    return {
        "date_before": d0.isoformat(), "date_after": d1.isoformat(), "bounds": bounds,
        "bbox": [bounds[0][1], bounds[0][0], bounds[1][1], bounds[1][0]],
        "ndvi": {"before": _stat(before), "after": _stat(after), "mean_change": round(float(np.nanmean(dndvi)), 4) if valid.any() else None},
        "images": {"before": a["preview"], "after": b["preview"], "change": f"{url_prefix}/{name}",
                   "ndvi_before": a["ndvi_url"], "ndvi_after": b["ndvi_url"]},
        "zones": {"type": "FeatureCollection", "features": zones},
        "series": {"territory": [{"date": r["date"], "ndvi": r["ndvi"]} for r in series], "decline_zones": zone_series},
        "params": {"zone_delta_ndvi": ZONE_DELTA, "zone_min_ha": ZONE_MIN_HA, "map_resolution_note":
                   "Zones are computed on the saved NDVI maps (<= 640 px); areas are accurate to about one map pixel."},
    }


def _stat(a: np.ndarray) -> float | None:
    return round(float(np.nanmean(a)), 4) if np.isfinite(a).any() else None


def _slope_per_30d(points: list[tuple[date, float]]) -> float | None:
    if len(points) < 3:
        return None
    t = np.array([(d - points[0][0]).days for d, _ in points], dtype=float)
    if t.max() - t.min() < 10:
        return None
    y = np.array([v for _, v in points])
    return float(np.polyfit(t, y, 1)[0] * 30.0)


def plots(classes: np.ndarray, grid_transform: Affine, grid_epsg: int, scenes: list[dict]) -> dict:
    """Land-cover plots of the area with NDVI dynamics.

    classes: WorldCover uint8 raster on the pipeline UTM grid (0 = outside the area / no data).
    scenes: rows as in analysis(), newest last is not required (sorted here).
    """
    scenes = sorted(scenes, key=lambda s: s["date"])
    to_wgs = Transformer.from_crs(f"EPSG:{grid_epsg}", "EPSG:4326", always_xy=True)
    to_web = Transformer.from_crs(f"EPSG:{grid_epsg}", "EPSG:3857", always_xy=True)
    pix_ha = abs(grid_transform.a * grid_transform.e) / 10_000.0

    cache = {}
    for s in scenes:
        arr = to_ndvi(decode(s["ndvi_file"]))
        cache[s["date"]] = (arr, map_transform(s["bounds"], arr.shape))

    found = []
    for code, kind in PLOT_CLASSES.items():
        lab, n = ndimage.label(classes == code)  # 4-connectivity
        if not n:
            continue
        sizes = np.bincount(lab.ravel(), minlength=n + 1)
        big = {i for i in range(1, n + 1) if sizes[i] * pix_ha >= PLOT_MIN_HA}
        if not big:
            continue
        keep = np.isin(lab, list(big))
        for geom, val in features.shapes(lab.astype("int32"), mask=keep, transform=grid_transform, connectivity=4):
            found.append((code, kind, shape(geom), float(sizes[int(val)] * pix_ha)))
    found.sort(key=lambda r: -r[3])
    found = found[:MAX_PLOTS]

    out = []
    for k, (code, kind, geom, area) in enumerate(found, 1):
        web = shp_transform(lambda x, y, z=None: to_web.transform(x, y), geom)
        dyn = []
        for s in scenes:
            arr, tr = cache[s["date"]]
            mask = features.geometry_mask([mapping(web)], out_shape=arr.shape, transform=tr, invert=True)
            v = arr[mask]
            v = v[np.isfinite(v)]
            if v.size >= 3:
                dyn.append((s["date"], float(v.mean())))
        last = dyn[-1] if dyn else None
        recent = [(d, v) for d, v in dyn if last and (last[0] - d).days <= TREND_WINDOW_DAYS]
        trend = _slope_per_30d(recent)
        out.append({
            "type": "Feature",
            "geometry": _round(shp_transform(lambda x, y, z=None: to_wgs.transform(x, y), geom)),
            "properties": {
                "id": k, "kind": kind, "worldcover_class": code, "area_ha": round(area, 2),
                "ndvi": None if last is None else round(last[1], 3),
                "ndvi_date": None if last is None else last[0].isoformat(),
                "trend_per_30d": None if trend is None else round(trend, 4),
                "dynamics": [{"date": d.isoformat(), "ndvi": round(v, 3)} for d, v in dyn],
            },
        })
    _prioritize(out)
    return {"type": "FeatureCollection", "features": out,
            "notes": ["A plot is a connected ESA WorldCover patch of one land-cover class, not a cadastral parcel.",
                      "kind is the land-cover class, not a crop species.",
                      f"trend_per_30d = NDVI change per 30 days over the last {TREND_WINDOW_DAYS} days of clear scenes.",
                      f"priority ranks plots whose NDVI falls by at least {TREND_MIN_FALL} per 30 days: score = -trend * sqrt(area_ha); the top fifth is high, the rest medium, stable plots low."]}


def _prioritize(feats: list[dict]) -> None:
    scored = []
    for f in feats:
        p = f["properties"]
        t = p["trend_per_30d"]
        p["score"] = round(-t * math.sqrt(p["area_ha"]), 4) if t is not None and t <= -TREND_MIN_FALL else 0.0
        scored.append(p)
    falling = sorted((p for p in scored if p["score"] > 0), key=lambda p: -p["score"])
    cut = max(1, math.ceil(len(falling) / 5)) if falling else 0
    for p in scored:
        p["priority"] = "low"
    for i, p in enumerate(falling):
        p["priority"] = "high" if i < cut else "medium"
    for rank, p in enumerate(sorted(scored, key=lambda p: -p["score"]), 1):
        p["priority_rank"] = rank
    feats.sort(key=lambda f: f["properties"]["priority_rank"])
