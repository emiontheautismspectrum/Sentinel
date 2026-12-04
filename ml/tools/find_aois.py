r"""Find candidate AOIs with recent Hansen tree cover loss inside forest in one country.

Uses Hansen Global Forest Change (version from pipeline/config.py) and the US
Department of State LSIB country borders in Google Earth Engine:
  - loss cells: 1 km cells with Hansen loss in --from-year..--to-year where
    treecover2000 >= --min-cover, summed in hectares;
  - nearby cells are merged; a candidate is a square box around the best cell;
  - a candidate is kept only if the whole box lies inside the country and its
    centre lies inside the pipeline's expected region (config.AOI_EXPECTED_*).

With --pick N the N candidates with the most loss are written to
ml/aois/<prefix>_<n>.geojson, with the dominant loss year and the before/after
periods for an evaluation run in the properties:
    before = June-August of (Y - 1), after = June-August of (Y + 1),
so the Hansen label window (midpoint years, inclusive) is Y-1..Y+1 and loss at any
time of year Y is visible in the "after" image. Y + 1 <= the last Hansen year
keeps the labels complete; Y - 1 >= the WorldCover year keeps the forest mask
older than the "before" period.

Usage (repository root, Earth Engine authenticated once with `earthengine authenticate`):
    python ml/tools/find_aois.py --country Kyrgyzstan --pick 2 --prefix ca_kyrgyzstan
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import date
from pathlib import Path

import ee

from pipeline import config

BORDERS = "USDOS/LSIB_SIMPLE/2017"
CELL_M = 1000


def box(lat: float, lon: float, half_km: float) -> list:
    dlat = half_km / 111.32
    dlon = half_km / (111.32 * math.cos(math.radians(lat)))
    return [[
        [lon - dlon, lat - dlat], [lon + dlon, lat - dlat], [lon + dlon, lat + dlat],
        [lon - dlon, lat + dlat], [lon - dlon, lat - dlat],
    ]]


def dist_km(a: tuple, b: tuple) -> float:
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def merge_nearby(cells: list[dict], radius_km: float) -> list[dict]:
    """Greedy merge, best cell first: a cell within radius of a kept centre joins it."""
    groups: list[dict] = []
    for c in sorted(cells, key=lambda c: -c["loss_ha"]):
        for g in groups:
            if dist_km((c["lat"], c["lon"]), (g["lat"], g["lon"])) <= radius_km:
                g["cells_loss_ha"] += c["loss_ha"]
                g["cells"] += 1
                break
        else:
            groups.append({**c, "cells_loss_ha": c["loss_ha"], "cells": 1})
    return groups


def loss_by_year(geom: ee.Geometry, hansen: ee.Image, y0: int, y1: int, min_cover: int) -> dict[int, float]:
    """Hectares of Hansen loss per year inside geom, only where treecover2000 >= min_cover."""
    ly = hansen.select("lossyear")
    forest = hansen.select("treecover2000").gte(min_cover)
    area = ee.Image.pixelArea().divide(1e4)
    bands = [area.updateMask(ly.eq(y - 2000).And(forest)).rename(str(y)) for y in range(y0, y1 + 1)]
    sums = ee.Image.cat(bands).reduceRegion(ee.Reducer.sum(), geom, scale=30, maxPixels=1e9).getInfo()
    return {y: round(float(sums.get(str(y)) or 0.0), 2) for y in range(y0, y1 + 1)}


def summer(year: int) -> str:
    return f"{year}-06-01/{year}-08-31"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--project", default="sentinel-uzspace", help="Earth Engine Cloud project ID")
    ap.add_argument("--country", required=True, help="LSIB country_na value, e.g. Kyrgyzstan")
    ap.add_argument("--from-year", type=int, default=config.WORLDCOVER_YEAR + 1, help="first loss year to count")
    ap.add_argument("--to-year", type=int, default=config.HANSEN_LAST_YEAR - 1, help="last loss year to count")
    ap.add_argument("--min-cover", type=int, default=config.HANSEN_TREECOVER_MIN, help="treecover2000 percent")
    ap.add_argument("--half-km", type=float, default=2.0, help="half side of the AOI box in km (2.0 = 4 x 4 km)")
    ap.add_argument("--top", type=int, default=10, help="candidates to list")
    ap.add_argument("--pick", type=int, default=0, help="write this many AOIs to --aois-dir")
    ap.add_argument("--prefix", default=None, help="AOI file prefix, e.g. ca_kyrgyzstan")
    ap.add_argument("--aois-dir", type=Path, default=config.AOIS_DIR)
    ap.add_argument("--out", type=Path, default=config.DATA_DIR / "aoi_candidates", help="candidate list folder")
    args = ap.parse_args(argv)
    if args.pick and not args.prefix:
        ap.error("--pick needs --prefix")
    if args.from_year - 1 < config.WORLDCOVER_YEAR or args.to_year + 1 > config.HANSEN_LAST_YEAR:
        ap.error(f"loss years must lie in {config.WORLDCOVER_YEAR + 1}..{config.HANSEN_LAST_YEAR - 1} "
                 "(before = Y-1 must not precede the forest mask, after = Y+1 must have Hansen labels)")

    ee.Initialize(project=args.project)
    country = ee.FeatureCollection(BORDERS).filter(ee.Filter.eq("country_na", args.country))
    if country.size().getInfo() == 0:
        print(f"error: no LSIB country_na == {args.country!r}", file=sys.stderr)
        return 2
    lat0, lat1 = config.AOI_EXPECTED_LAT
    lon0, lon1 = config.AOI_EXPECTED_LON
    region_box = ee.Geometry.Rectangle([lon0, lat0, lon1, lat1])
    cgeom = country.geometry()
    search = cgeom.intersection(region_box, ee.ErrorMargin(100))

    h = ee.Image(config.HANSEN_EE_ASSET)
    coarse = h.projection().atScale(CELL_M)
    ly = h.select("lossyear")
    recent = ly.gte(args.from_year - 2000).And(ly.lte(args.to_year - 2000)).And(h.select("treecover2000").gte(args.min_cover))
    loss_ha = recent.multiply(ee.Image.pixelArea()).divide(1e4).rename("loss_ha")
    cells = loss_ha.reduceResolution(ee.Reducer.sum().unweighted(), maxPixels=4096).reproject(coarse)
    cells = cells.updateMask(cells.gt(0))
    fc = cells.sample(region=search, scale=CELL_M, projection=coarse, geometries=True, tileScale=8)
    fc = fc.sort("loss_ha", False).limit(300).getInfo()
    pts = [{"lon": f["geometry"]["coordinates"][0], "lat": f["geometry"]["coordinates"][1],
            "loss_ha": float(f["properties"]["loss_ha"])} for f in fc["features"]]
    print(f"{args.country}: {len(pts)} loss cells ({args.from_year}-{args.to_year}, treecover2000 >= {args.min_cover}%)")

    groups = merge_nearby(pts, 2 * args.half_km)
    found = []
    for g in groups:
        if len(found) >= max(args.top, args.pick):
            break
        geom = ee.Geometry.Polygon(box(g["lat"], g["lon"], args.half_km))
        if not cgeom.contains(geom, ee.ErrorMargin(10)).getInfo():
            continue  # box crosses a border: the AOI must lie entirely in the country
        years = loss_by_year(geom, h, args.from_year, args.to_year, args.min_cover)
        g.update(geometry=geom.getInfo()["coordinates"], loss_by_year=years,
                 loss_ha=round(sum(years.values()), 2), dominant_year=max(years, key=lambda y: (years[y], y)))
        found.append(g)
    found.sort(key=lambda g: -g["loss_ha"])

    args.out.mkdir(parents=True, exist_ok=True)
    feats = []
    for i, g in enumerate(found, 1):
        y = g["dominant_year"]
        props = {
            "country": args.country,
            "center_lat": round(g["lat"], 5),
            "center_lon": round(g["lon"], 5),
            "hansen_version": config.HANSEN_VERSION,
            "loss_years_searched": [args.from_year, args.to_year],
            "treecover2000_min": args.min_cover,
            "loss_ha_by_year": {str(k): v for k, v in g["loss_by_year"].items()},
            "dominant_loss_year": y,
            "period_before": summer(y - 1),
            "period_after": summer(y + 1),
        }
        feats.append({"type": "Feature", "properties": props, "geometry": {"type": "Polygon", "coordinates": g["geometry"]}})
        link = f"https://browser.dataspace.copernicus.eu/?zoom=14&lat={g['lat']:.5f}&lng={g['lon']:.5f}"
        print(f"{i:2d} {g['lat']:.4f}N {g['lon']:.4f}E  loss {g['loss_ha']:7.1f} ha  by year {g['loss_by_year']}  {link}")
    slug = args.country.lower().replace(" ", "_")
    (args.out / f"{slug}_candidates.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": feats}, indent=1), encoding="utf-8")

    for n, feat in enumerate(feats[: args.pick], 1):
        p = feat["properties"]
        p.update({
            "name": f"{args.prefix}_{n}",
            "role": "evaluation only (Level 2, Central Asia)",
            "description": (
                f"{args.country}; {2 * args.half_km:g} x {2 * args.half_km:g} km box with the most Hansen loss "
                f"{args.from_year}-{args.to_year} inside treecover2000 >= {args.min_cover}% found by "
                f"ml/tools/find_aois.py on {date.today().isoformat()}; dominant loss year {p['dominant_loss_year']}."
            ),
        })
        path = args.aois_dir / f"{args.prefix}_{n}.geojson"
        if path.exists():
            print(f"exists, not overwritten: {path}")
            continue
        path.write_text(json.dumps(feat, indent=1), encoding="utf-8")
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
