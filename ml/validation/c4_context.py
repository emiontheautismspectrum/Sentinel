r"""Land-cover context of Challenge 4 loss polygons (descriptive, changes nothing).

    python -m validation.c4_context --run zaamin [--district zaamin | --aoi file]

WorldCover "tree cover" also holds orchards, shelterbelts and poplar rows in
irrigated farmland. For every polygon of loss_<name>.geojson this counts the
WorldCover 2020 classes in a ring 0-100 m around it. A polygon whose ring is half or
more cropland (40) or built-up (50) is reported as "farmland context": probably not
natural forest. The cut (0.5, 100 m) was fixed before looking at the result; it does
not filter or relabel anything. Writes data/results/challenge4/<run>/context_check.json.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from affine import Affine
import shapely
from pyproj import Transformer
from rasterio import features
from rasterio.windows import from_bounds
from shapely.geometry import shape

from pipeline import config
from pipeline.errors import PipelineError

RING_M = 100.0
FARMLAND_SHARE = 0.5
FARMLAND_CLASSES = (40, 50)  # WorldCover cropland, built-up


def ring_shares(poly_utm, wc: np.ndarray, grid) -> dict:
    ring = poly_utm.buffer(RING_M).difference(poly_utm)
    minx, miny, maxx, maxy = ring.bounds
    win = from_bounds(minx, miny, maxx, maxy, grid.transform).round_offsets().round_lengths()
    r0, c0 = max(int(win.row_off), 0), max(int(win.col_off), 0)
    r1, c1 = min(r0 + int(win.height) + 1, grid.height), min(c0 + int(win.width) + 1, grid.width)
    sub = wc[r0:r1, c0:c1]
    t = grid.transform @ Affine.translation(c0, r0)
    m = features.geometry_mask([ring], out_shape=sub.shape, transform=t, invert=True)
    vals = sub[m]
    n = int(vals.size)
    if not n:
        return {"pixels": 0}
    share = lambda cls: float(np.isin(vals, cls).sum()) / n  # noqa: E731
    return {"pixels": n, "tree": round(share((10,)), 3), "cropland": round(share((40,)), 3),
            "built": round(share((50,)), 3), "grass_shrub": round(share((20, 30)), 3),
            "farmland": round(share(FARMLAND_CLASSES), 3)}


def context(run: str, path: Path, kind: str) -> dict:
    from pipeline.c4.prepare import prepare

    out = config.C4_RESULTS_DIR / run
    prep = prepare(path, kind)
    g = prep.area.grid
    name = prep.area.name if kind == "aoi" else run
    gj = json.loads((out / f"loss_{name}.geojson").read_text(encoding="utf-8"))
    to_utm = Transformer.from_crs("EPSG:4326", f"EPSG:{g.epsg}", always_xy=True).transform
    rows = []
    for f in gj["features"]:
        poly = shapely.transform(shape(f["geometry"]), to_utm, interleaved=False)
        s = ring_shares(poly, prep.worldcover[2020], g)
        p = f["properties"]
        rows.append({"id": p["id"], "year": p["year"], "area_ha": p["area_ha"], "presumed_cause": p["presumed_cause"],
                     **s, "farmland_context": s.get("farmland", 0) >= FARMLAND_SHARE})
    far = [r for r in rows if r["farmland_context"]]
    by_cause = {}
    for r in far:
        c = by_cause.setdefault(r["presumed_cause"], {"polygons": 0, "area_ha": 0.0})
        c["polygons"] += 1
        c["area_ha"] = round(c["area_ha"] + r["area_ha"], 2)
    res = {"run": run, "polygons": len(rows), "area_ha": round(sum(r["area_ha"] for r in rows), 2),
           "farmland_context_polygons": len(far), "farmland_context_ha": round(sum(r["area_ha"] for r in far), 2),
           "farmland_context_by_cause": by_cause, "ring_m": RING_M, "farmland_share": FARMLAND_SHARE,
           "worldcover": "2020 v100", "rows": rows,
           "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    (out / "context_check.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    return res


def main(argv=None) -> int:
    from pipeline.c4.prepare import area_path

    ap = argparse.ArgumentParser(prog="python -m validation.c4_context", description=__doc__.split("\n\n")[0])
    ap.add_argument("--run", required=True, help="results subfolder (district name or an --aoi run)")
    ap.add_argument("--district", choices=config.C4_DISTRICTS)
    ap.add_argument("--aoi", type=Path)
    a = ap.parse_args(argv)
    try:
        path, kind = area_path(aoi=a.aoi) if a.aoi else area_path(district=a.district or a.run)
        r = context(a.run, path, kind)
    except (PipelineError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"{r['run']}: {r['farmland_context_polygons']} of {r['polygons']} polygons "
          f"({r['farmland_context_ha']} of {r['area_ha']} ha) have >= {FARMLAND_SHARE:.0%} cropland/built-up within "
          f"{RING_M:g} m (WorldCover 2020); by cause {r['farmland_context_by_cause']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
