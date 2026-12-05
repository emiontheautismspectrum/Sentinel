"""Challenge 4 deliverables of one study area, in data/results/challenge4/<name>/.

- tree_cover_<name>.tif   uint8, band 1 = forest mask of pairs starting before 2021
                           (WorldCover 2020 + 2021 union, forest-context filter), band 2
                           = forest mask of pairs from 2021 (WorldCover 2021, filter),
                           band 3 = the 2020 + 2021 tree cover before the filter;
                           1 forest / tree cover, 0 not, 255 outside the area. UTM 42N, 10 m.
- loss_year_<name>.tif    uint16: 2019..2025 = year of first detection, 1 = undated
                           (only in the long pair), 0 = no loss, 255 = no data.
- loss_<name>.geojson     one feature per connected region of one loss year (dated
                           layer, EPSG:4326, attributes in FEATURE_FIELDS).
- loss_<first>_<last>_<name>.geojson   the long (mandatory) pair alone.
- summary_<name>.csv      loss area and polygon count by year x presumed cause, totals,
                           the long pair, and per OSM protected area when available.
- layers/*.png            EPSG:3857 overlays: rgb_<year>.png, loss_<pair>.png,
                           loss_year.png; bounds [[S, W], [N, E]] in result.json.
- result.json             backend contract, schema 1.1 (pipeline/result.py).
"""

from __future__ import annotations

import csv
import json
import logging
import math
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import numpy as np
from affine import Affine
from PIL import Image
from rasterio import features
from scipy import ndimage
from shapely.geometry import mapping, shape
from shapely.geometry.polygon import orient

from .. import cause as cause_mod
from .. import config
from ..aoi import Grid, round_coords
from ..layers import mask_image, rgb_image, stretch_limits, web_grid
from ..postprocess.area import area_ha
from ..processing.composite import Composite
from ..raster_io import write_geotiff
from .ancillary import Hotspots, Roads, count_hotspots
from .composites import YearResult, read_tile, season_period
from .dating import Pair, bit
from .prepare import Prepared
from .series import Series, lookup

log = logging.getLogger(__name__)

FEATURE_FIELDS = {  # name -> allowed JSON types
    "id": (int,), "district": (str,), "year": (int, type(None)), "dating": (str,),
    "period_before": (str,), "period_after": (str,), "area_ha": (float, int),
    "presumed_cause": (str,), "cause_confidence": (str,), "cause_evidence": (str,),
    "mean_dndvi": (float, int, type(None)), "mean_dnbr": (float, int, type(None)),
    "firms_count": (int, type(None)), "firms_checked": (bool,), "roads_checked": (bool,),
    "mean_dndbi": (float, int, type(None)), "construction_signal": (bool, type(None)),
}
OPTIONAL_FIELDS = ("mean_dndbi", "construction_signal")  # added in stage 4; older files lack them
DATING_VALUES = ("annual", "undated", "majority_of_annual")
YEAR_COLOURS = [(255, 237, 160), (254, 217, 118), (254, 178, 76), (253, 141, 60), (252, 78, 42), (227, 26, 28),
                (177, 0, 38), (128, 0, 38), (90, 0, 50)]


def feature_errors(feat: dict) -> list[str]:
    """Schema check of one loss feature (all fields present except OPTIONAL_FIELDS, JSON types)."""
    errs = []
    props = feat.get("properties") or {}
    for k, types in FEATURE_FIELDS.items():
        if k not in props:
            if k not in OPTIONAL_FIELDS:
                errs.append(f"missing {k}")
        elif not isinstance(props[k], types) or (isinstance(props[k], bool) and bool not in types):
            errs.append(f"{k} has type {type(props[k]).__name__}")
    if props.get("dating") not in DATING_VALUES:
        errs.append("dating must be one of " + ", ".join(DATING_VALUES))
    if props.get("presumed_cause") not in cause_mod.CAUSES:
        errs.append("presumed_cause must be one of " + ", ".join(cause_mod.CAUSES))
    if props.get("cause_confidence") not in cause_mod.CONFIDENCES:
        errs.append("cause_confidence must be one of " + ", ".join(cause_mod.CONFIDENCES))
    if (feat.get("geometry") or {}).get("type") not in ("Polygon", "MultiPolygon"):
        errs.append("geometry must be a Polygon")
    return errs


def label_regions(raster: np.ndarray, values) -> tuple[np.ndarray, np.ndarray]:
    """int32 ids of 4-connected regions of equal value (0 = none) and the value of each id (index = id)."""
    st = ndimage.generate_binary_structure(2, 1)
    ids = np.zeros(raster.shape, dtype=np.int32)
    vals = [0]
    nxt = 0
    for v in values:
        lab, n = ndimage.label(raster == v, structure=st)
        if n:
            sel = lab > 0
            ids[sel] = lab[sel] + nxt
            vals += [v] * n
            nxt += n
        del lab
    return ids, np.asarray(vals)


def polygons_of(ids: np.ndarray, grid: Grid) -> dict[int, object]:
    out = {}
    if ids.any():
        for geom, val in features.shapes(ids, mask=ids > 0, transform=grid.transform, connectivity=4):
            out[int(val)] = shape(geom)
    return out


def _means(ids: np.ndarray, n: int, pair_of_id: np.ndarray, series: Series) -> tuple[np.ndarray, ...]:
    """Per region: mean dNDVI, mean dNBR and mean dNDBI (NaN where not stored); NaN pixels are skipped."""
    flat = np.flatnonzero(ids)
    id_all = ids.ravel()[flat]
    p_all = pair_of_id[id_all]
    sums = [np.zeros(n + 1) for _ in range(3)]
    cnts = [np.zeros(n + 1) for _ in range(3)]
    for p in series.pairs:
        sel = p_all == p.idx
        if sel.any():
            vals = lookup(series.values[p.idx], flat[sel])
            for k, v in enumerate(vals[:3]):
                ok = np.isfinite(v)
                sums[k] += np.bincount(id_all[sel][ok], weights=v[ok], minlength=n + 1)
                cnts[k] += np.bincount(id_all[sel][ok], minlength=n + 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        return tuple(s / c for s, c in zip(sums, cnts))


@dataclass
class Context:
    prep: Prepared
    series: Series
    season: tuple[str, str]
    hotspots: Hotspots
    roads: Roads

    def periods(self, p: Pair) -> tuple[str, str]:
        return season_period(p.before, self.season).label, season_period(p.after, self.season).label

    def window(self, p: Pair):
        return season_period(p.before, self.season).start, season_period(p.after, self.season).end


def _feature(ctx: Context, fid: int, poly, year, dating: str, p: Pair, mdv: float, mnv: float,
             mnb: float = float("nan")) -> dict:
    g = ctx.prep.area.grid
    a = area_ha(poly, g.epsg)
    pp = cause_mod.polsby_popper(poly)
    w0, w1 = ctx.window(p)
    fc = count_hotspots(poly, ctx.hotspots, w0, w1, cause_mod.FIRE_HOTSPOT_RADIUS_M)
    rd = ctx.roads.distance(poly)
    c = cause_mod.classify(float(mdv), None if math.isnan(mnv) else float(mnv), pp, fc, rd,
                           None if math.isnan(mnb) else float(mnb))
    pb, pa = ctx.periods(p)
    return {
        "type": "Feature", "id": fid, "geometry": poly,
        "properties": {
            "id": fid, "district": ctx.prep.area.name, "year": None if year is None else int(year), "dating": dating,
            "period_before": pb, "period_after": pa, "area_ha": round(a, 4),
            "presumed_cause": c.presumed_cause, "cause_confidence": c.cause_confidence,
            "cause_evidence": c.cause_evidence,
            "mean_dndvi": None if math.isnan(mdv) else round(float(mdv), 4),
            "mean_dnbr": None if math.isnan(mnv) else round(float(mnv), 4),
            "firms_count": fc, "firms_checked": ctx.hotspots.checked, "roads_checked": ctx.roads.checked,
            "mean_dndbi": None if math.isnan(mnb) else round(float(mnb), 4),
            "construction_signal": c.construction_signal,
        },
    }


def _to_wgs84(feats: list[dict], grid: Grid) -> dict:
    if feats:
        geoms = gpd.GeoSeries([f["geometry"] for f in feats], crs=grid.crs).to_crs("EPSG:4326")
        for f, gm in zip(feats, geoms):
            f["geometry"] = round_coords(mapping(orient(gm, sign=1.0)), config.GEOJSON_COORD_DECIMALS)
    return {"type": "FeatureCollection", "features": feats}


def dated_layer(ctx: Context, lossyear: np.ndarray) -> dict:
    """loss_<name>.geojson: one feature per connected region of one loss-year value."""
    pairs = ctx.series.pairs
    annual = {p.after: p for p in pairs if p.kind == "annual"}
    long_pair = next((p for p in pairs if p.kind == "period"), None)
    values = sorted(annual) + ([config.C4_LOSSYEAR_UNDATED] if long_pair else [])
    ids, vals = label_regions(lossyear, values)
    n = len(vals) - 1
    pair_of = np.array([-1] + [annual[v].idx if v in annual else long_pair.idx for v in vals[1:]], dtype=np.int16)
    mdv, mnv, mnb = _means(ids, n, pair_of, ctx.series)
    polys = polygons_of(ids, ctx.prep.area.grid)
    del ids
    feats = []
    for i in range(1, n + 1):
        v = int(vals[i])
        p = annual.get(v, long_pair)
        feats.append(_feature(ctx, 0, polys[i], v if v in annual else None,
                              "annual" if v in annual else "undated", p, mdv[i], mnv[i], mnb[i]))
    feats.sort(key=lambda f: (-(f["properties"]["year"] or 0), -f["properties"]["area_ha"]))
    for k, f in enumerate(feats, 1):
        f["id"] = f["properties"]["id"] = k
    return _to_wgs84(feats, ctx.prep.area.grid)


def period_layer(ctx: Context, lossyear: np.ndarray, p: Pair) -> dict:
    """Polygons of one pair's mask; `year` = most common dated year of its pixels."""
    m = bit(ctx.series.loss, p.idx)
    ids, vals = label_regions(m, [True])
    n = len(vals) - 1
    pair_of = np.full(n + 1, p.idx, dtype=np.int16)
    mdv, mnv, mnb = _means(ids, n, pair_of, ctx.series)
    flat = np.flatnonzero(ids)
    id_all = ids.ravel()[flat]
    yrs = lossyear.ravel()[flat].astype(np.int64)
    dated = yrs >= 2000
    years = sorted(set(yrs[dated].tolist()))
    best = np.zeros(n + 1, dtype=np.int64)
    if years:
        counts = np.stack([np.bincount(id_all[dated & (yrs == y)], minlength=n + 1) for y in years])
        best = np.where(counts.max(axis=0) > 0, np.asarray(years)[counts.argmax(axis=0)], 0)
    polys = polygons_of(ids, ctx.prep.area.grid)
    del ids
    feats = []
    for i in range(1, n + 1):
        y = int(best[i]) or None
        feats.append(_feature(ctx, 0, polys[i], y, "majority_of_annual" if y else "undated", p, mdv[i], mnv[i], mnb[i]))
    feats.sort(key=lambda f: -f["properties"]["area_ha"])
    for k, f in enumerate(feats, 1):
        f["id"] = f["properties"]["id"] = k
    return _to_wgs84(feats, ctx.prep.area.grid)


def write_rasters(out: Path, prep: Prepared, lossyear: np.ndarray, name: str) -> dict[str, Path]:
    g = prep.area.grid
    outside = ~prep.area_mask
    tc = []
    for arr in (prep.forest(2020), prep.forest(2021), prep.tree_cover(2020)):
        b = arr.astype(np.uint8)
        b[outside] = 255
        tc.append(b)
    tags = {"crs": f"EPSG:{g.epsg} (WGS 84 / UTM zone {g.epsg - 32600}N)", "resolution_m": f"{g.pixel_size:g}",
            "source": "ESA WorldCover 10 m 2020 v100 and 2021 v200, class 10 Tree cover",
            "bands": f"1 = forest mask of pairs starting before 2021 ({config.baseline_mask_label(2020)}); "
                     f"2 = forest mask of pairs from 2021 ({config.baseline_mask_label(2021)}); "
                     "3 = WorldCover 2020 + 2021 tree cover before the forest-context filter",
            "values": "1 forest / tree cover, 0 not, 255 outside the study area"}
    p1 = write_geotiff(out / f"tree_cover_{name}.tif", tc, g,
                       names=["forest_mask_before_2021", "forest_mask_from_2021", "tree_cover_2020_2021_unfiltered"],
                       nodata=255, tags=tags)
    p2 = write_geotiff(out / f"loss_year_{name}.tif", [lossyear], g, names=["loss_year"], nodata=config.C4_LOSSYEAR_NODATA,
                       tags={"crs": tags["crs"], "resolution_m": tags["resolution_m"],
                             "values": "2019..2025 year of first detection (after year of the first annual July-August "
                                       "pair with loss); 1 undated (only in the long pair); 0 no loss, also tree "
                                       "cover removed by the forest-context filter; 255 no data (outside the area, "
                                       "or a pixel of either forest mask that no pair assessed: no clear observation "
                                       "in both years, or in the from-2021 mask only when no pair starting in 2021 "
                                       "or later ran)"})
    return {"tree_cover": p1, "loss_year": p2}


# --------------------------------------------------------------------------- summary
def summary_rows(dated: dict, long_fc: dict, long_pair: Pair | None, units: list, unit_note: str,
                 grid: Grid) -> list[dict]:
    rows = []

    def add(group, unit, year, cause, area, count):
        rows.append({"group": group, "unit": unit, "year": year, "presumed_cause": cause,
                     "area_ha": round(float(area), 2), "polygons": int(count)})

    props = [f["properties"] for f in dated["features"]]
    years = sorted({p["year"] for p in props if p["year"] is not None}) + (["undated"] if any(
        p["year"] is None for p in props) else [])

    def ykey(p):
        return p["year"] if p["year"] is not None else "undated"

    for y in years:
        for c in cause_mod.CAUSES:
            sel = [p for p in props if ykey(p) == y and p["presumed_cause"] == c]
            add("district", "all", y, c, sum(p["area_ha"] for p in sel), len(sel))
        sel = [p for p in props if ykey(p) == y]
        add("district", "all", y, "all", sum(p["area_ha"] for p in sel), len(sel))
    for c in cause_mod.CAUSES:
        sel = [p for p in props if p["presumed_cause"] == c]
        add("district", "all", "all", c, sum(p["area_ha"] for p in sel), len(sel))
    add("district", "all", "all", "all", sum(p["area_ha"] for p in props), len(props))
    if long_pair is not None:
        lp = [f["properties"] for f in long_fc["features"]]
        label = f"{long_pair.before}-{long_pair.after}"
        for c in cause_mod.CAUSES:
            sel = [p for p in lp if p["presumed_cause"] == c]
            add(f"pair_{label}", "all", label, c, sum(p["area_ha"] for p in sel), len(sel))
        add(f"pair_{label}", "all", label, "all", sum(p["area_ha"] for p in lp), len(lp))
    if units:
        geoms = gpd.GeoSeries.from_xy([], []) if not dated["features"] else gpd.GeoDataFrame.from_features(
            dated["features"], crs="EPSG:4326").to_crs(grid.crs)
        for u in units:
            for y in years:
                for c in cause_mod.CAUSES + ("all",):
                    area, cnt = 0.0, 0
                    for p, gm in zip(props, getattr(geoms, "geometry", [])):
                        if ykey(p) == y and (c == "all" or p["presumed_cause"] == c) and gm.intersects(u.geometry_utm):
                            area += gm.intersection(u.geometry_utm).area / 1e4
                            cnt += 1
                    add("forest_unit", u.name, y, c, area, cnt)
    else:
        rows.append({"group": "forest_unit", "unit": f"not available: {unit_note}", "year": "", "presumed_cause": "",
                     "area_ha": "", "polygons": ""})
    return rows


def write_summary(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["group", "unit", "year", "presumed_cause", "area_ha", "polygons"])
        w.writeheader()
        w.writerows(rows)


# --------------------------------------------------------------------------- layers
LAYER_FACTORS = (1, 2, 4, 5, 8, 10, 20, 25, 40, 50)


def layer_factor(grid: Grid, tile_px: int, max_px: int = config.C4_LAYER_MAX_PX) -> int:
    for f in LAYER_FACTORS:
        if tile_px % f == 0 and max(grid.width, grid.height) / f <= max_px:
            return f
    return LAYER_FACTORS[-1]


def coarse_grid(grid: Grid, f: int) -> Grid:
    t = grid.transform @ Affine.scale(f, f)
    return Grid(epsg=grid.epsg, transform=t, width=math.ceil(grid.width / f), height=math.ceil(grid.height / f))


def _block(arr: np.ndarray, f: int, how: str) -> np.ndarray:
    h, w = arr.shape
    hh, ww = math.ceil(h / f) * f, math.ceil(w / f) * f
    fill = np.nan if how == "mean" else 0
    pad = np.full((hh, ww), fill, dtype=np.float32 if how == "mean" else arr.dtype)
    pad[:h, :w] = arr
    blocks = pad.reshape(hh // f, f, ww // f, f)
    if how == "max":
        return blocks.max(axis=(1, 3))
    with np.errstate(invalid="ignore"):
        cnt = np.isfinite(blocks).sum(axis=(1, 3))
        s = np.nansum(blocks, axis=(1, 3))
        return np.where(cnt > 0, s / np.maximum(cnt, 1), np.nan).astype(np.float32)


def write_layers(out: Path, ctx: Context, comps: dict[int, YearResult], lossyear: np.ndarray,
                 url_prefix: str) -> tuple[dict, list[list[float]]]:
    prep, g = ctx.prep, ctx.prep.area.grid
    tile_px = int(round(config.C4_TILE_M / g.pixel_size))
    f = layer_factor(g, tile_px)
    cg = coarse_grid(g, f)
    web = web_grid(cg)
    layer_dir = out / "layers"
    layer_dir.mkdir(parents=True, exist_ok=True)
    years = sorted(comps)
    rgb = {y: {b: np.full(cg.shape, np.nan, np.float32) for b in ("B04", "B03", "B02")} for y in years}
    for t in prep.tiles:
        r0, c0 = t.row0 // f, t.col0 // f
        dom = prep.domain[t.window]
        for y in years:
            bands, _ = read_tile(comps[y], t, g)
            for b in ("B04", "B03", "B02"):
                arr = np.where(dom, bands[b], np.nan)
                blk = _block(arr, f, "mean")
                rgb[y][b][r0:r0 + blk.shape[0], c0:c0 + blk.shape[1]] = blk
    comps_c = {y: Composite(str(y), cg, rgb[y], np.ones(cg.shape, np.uint16)) for y in years}
    limits = stretch_limits(list(comps_c.values()))
    files = {}
    for y in years:
        files[f"rgb_{y}"] = _save(layer_dir / f"rgb_{y}.png", rgb_image(comps_c[y], limits, web))
    for p in ctx.series.pairs:  # annual: loss first detected in that pair (dated); long pair: its own mask
        full = (lossyear == p.after) if p.kind == "annual" else bit(ctx.series.loss, p.idx)
        m = _block(full.astype(np.uint8), f, "max")
        files[f"loss_{p.pair_id}"] = _save(layer_dir / f"loss_{p.pair_id}.png", mask_image(m, cg, web))
    ly = lossyear.copy()
    ly[ly == config.C4_LOSSYEAR_NODATA] = 0
    ly_c = _block(ly, f, "max")  # latest year wins inside a block
    rgba = np.zeros((web.height, web.width, 4), np.uint8)
    codes = sorted({p.after for p in ctx.series.pairs if p.kind == "annual"})
    from ..layers import _to_web  # same warp as the other layers
    warped = _to_web(ly_c.astype(np.uint16), cg, web, nodata=0)
    for k, y in enumerate(codes):
        rgba[warped == y] = (*YEAR_COLOURS[k % len(YEAR_COLOURS)], 255)
    rgba[warped == config.C4_LOSSYEAR_UNDATED] = (120, 120, 120, 255)
    files["loss_year"] = _save(layer_dir / "loss_year.png", rgba)
    urls = {k: f"{config.LAYERS_URL_PREFIX}/{url_prefix}/layers/{v.name}" for k, v in files.items()}
    meta = {"factor": f, "pixel_m": g.pixel_size * f, "legend_loss_year": {
        str(y): "#%02x%02x%02x" % YEAR_COLOURS[k % len(YEAR_COLOURS)] for k, y in enumerate(codes)}}
    meta["legend_loss_year"]["undated"] = "#787878"
    return {"urls": urls, "meta": meta}, web.bounds_latlon


def _save(path: Path, rgba: np.ndarray) -> Path:
    Image.fromarray(rgba).save(path, optimize=True)
    return path
