r"""Radiometric consistency of the yearly July-August composites (Challenge 4).

    python -m validation.c4_radiometry --district zaamin|bostanlyk|all
    python -m validation.c4_radiometry --aoi ml/aois/uz_control_ugam.geojson

For every cached year: the median B02, B04, B08 and NDVI over stable forest (tree in
WorldCover 2020 AND 2021, inside both filtered forest masks and the processing domain,
with a clear observation), from up to 5000 random pixels per tile (fixed seed). Plus
the Sentinel-2 L2A processing baselines of the scenes behind each year (CDSE STAC,
scenes with cloud cover <= the pipeline's limit over the area). Baseline 04.00 (25 Jan
2022) added the BOA offset of -1000 DN; every baseline from 04.00 on carries it, also
the 05.00 reprocessing of older years (Collection 1). A backend that did not remove it
would show about +0.1 in every band in those years: B02 over forest would be 0.1 or
more instead of about 0.04. Nothing is rescaled. Writes radiometry.json under data/results/challenge4/radiometry/.
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import requests

from pipeline import config
from pipeline.errors import PipelineError

STAC_URL = "https://stac.dataspace.copernicus.eu/v1/search"
PER_TILE = 5000


def _baselines(bbox_wgs, year: int, season) -> dict:
    """Count of L2A scenes per processing baseline (CDSE STAC); {"error": ...} if the catalogue cannot be read."""
    w, s, e, n = bbox_wgs
    body = {"collections": ["sentinel-2-l2a"], "bbox": [w, s, e, n],
            "datetime": f"{year}-{season[0]}T00:00:00Z/{year}-{season[1]}T23:59:59Z",
            "limit": 200, "query": {"eo:cloud_cover": {"lte": config.S2_MAX_SCENE_CLOUD_COVER}}}
    head = {"User-Agent": "sentinel-c4-validation"}
    counts: collections.Counter = collections.Counter()
    method, url, payload = "POST", STAC_URL, body
    try:
        for _ in range(20):
            r = (requests.post(url, json=payload, timeout=60, headers=head) if method == "POST"
                 else requests.get(url, timeout=60, headers=head))
            r.raise_for_status()
            d = r.json()
            for f in d.get("features", []):
                pr = f.get("properties", {})
                counts[str(pr.get("processing:version") or pr.get("s2:processing_baseline") or "unknown")] += 1
            nxt = next((lk for lk in d.get("links", []) if lk.get("rel") == "next"), None)
            if not nxt:
                break
            method = str(nxt.get("method", "GET")).upper()
            url, payload = nxt["href"], (nxt.get("body") or payload) if method == "POST" else None
    except (requests.RequestException, ValueError) as exc:
        return {"error": exc.__class__.__name__}
    return dict(sorted(counts.items()))


def radiometry(path: Path, kind: str, season=config.C4_SEASON) -> dict:
    from pipeline.c4.composites import load_year, read_tile, year_dir
    from pipeline.c4.prepare import prepare
    from pipeline.processing.indices import normalized_difference

    prep = prepare(path, kind)
    g = prep.area.grid
    tree = config.WORLDCOVER_TREE_CLASS
    stable = (prep.forest(2020) & prep.forest(2021) & (prep.worldcover[2020] == tree)
              & (prep.worldcover[2021] == tree) & prep.domain)
    rng = np.random.default_rng(config.RANDOM_SEED)
    rows = []
    for y in range(config.C4_YEARS[0], config.C4_YEARS[1] + 1):
        folder = year_dir(prep.area, y, season)
        res = load_year(folder, y)
        cached = {Path(f["file"]).stem for f in res.meta["files"]}
        tiles = [t for t in prep.tiles if t.tile_id in cached]
        if not tiles:
            rows.append({"year": y, "cached_tiles": 0})
            continue
        acc = {k: [] for k in ("B02", "B04", "B08", "NDVI")}
        n_obs = []
        for t in tiles:
            m = stable[t.window]
            if not m.any():
                continue
            bands, count = read_tile(res, t, g)
            ok = m & (count > 0) & np.isfinite(bands["B08"])
            idx = np.flatnonzero(ok)
            if idx.size > PER_TILE:
                idx = rng.choice(idx, PER_TILE, replace=False)
            for b in ("B02", "B04", "B08"):
                acc[b].append(bands[b].ravel()[idx])
            acc["NDVI"].append(normalized_difference(bands["B08"], bands["B04"]).ravel()[idx])
            n_obs.append(count.ravel()[idx])
        row = {"year": y, "cached_tiles": len(tiles), "tiles_of_area": len(prep.tiles),
               "pixels": int(sum(a.size for a in acc["B02"]))}
        for k, v in acc.items():
            vals = np.concatenate(v) if v else np.zeros(0)
            vals = vals[np.isfinite(vals)]
            row[k] = round(float(np.median(vals)), 4) if vals.size else None
        obs = np.concatenate(n_obs) if n_obs else np.zeros(0)
        row["median_clear_obs"] = float(np.median(obs)) if obs.size else None
        row["l2a_baselines"] = _baselines(prep.area.geometry_wgs84.bounds, y, season)
        rows.append(row)
    out = {"area": prep.area.name, "kind": kind, "season": list(season),
           "stable_forest": "forest mask of pairs before 2021 AND from 2021 (both filtered), in the domain",
           "stable_forest_ha": round(float(stable.sum()) * g.pixel_area_m2 / 1e4, 1), "rows": rows,
           "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    d = config.C4_RESULTS_DIR / "radiometry"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{prep.area.name}.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def main(argv=None) -> int:
    from pipeline.c4.prepare import area_path

    ap = argparse.ArgumentParser(prog="python -m validation.c4_radiometry", description=__doc__.split("\n\n")[0])
    w = ap.add_mutually_exclusive_group(required=True)
    w.add_argument("--district", choices=config.C4_DISTRICTS + ("all",))
    w.add_argument("--aoi", type=Path)
    a = ap.parse_args(argv)
    try:
        jobs = ([area_path(aoi=a.aoi)] if a.aoi else
                [area_path(district=d) for d in (config.C4_DISTRICTS if a.district == "all" else (a.district,))])
        for path, kind in jobs:
            r = radiometry(path, kind)
            print(f"{r['area']} (stable forest {r['stable_forest_ha']} ha)")
            for x in r["rows"]:
                if not x.get("cached_tiles"):
                    print(f"  {x['year']}: not cached")
                    continue
                print(f"  {x['year']}: B02 {x['B02']}  B04 {x['B04']}  B08 {x['B08']}  NDVI {x['NDVI']}  "
                      f"obs {x['median_clear_obs']}  tiles {x['cached_tiles']}/{x['tiles_of_area']}  "
                      f"baselines {x['l2a_baselines']}")
    except PipelineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
