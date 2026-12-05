r"""Effect of the stage-4 forest mask (union + forest-context filter), from WorldCover only.

    python -m validation.c4_mask_effect --district zaamin|bostanlyk|all
    python -m validation.c4_mask_effect --aoi ml/aois/uz_demo_namangan.geojson

For each area and each mask (pairs before 2021, pairs from 2021): tree cover before
the filter, forest after it, and what each condition removes. Also the tree cover of
WorldCover 2020 that WorldCover 2021 maps as cropland or built-up: the union rule
removes it (and 30 m around it) from the mask of pairs before 2021, so conversion of
forest to fields or buildings caught by WorldCover 2021 is not searched. For districts with
stage-3 results in data/results/challenge4/_stage3/<district>/, also the stage-3
2018->2025 polygons the filter removes: a polygon counts as removed when less than
half of its pixels are in the new baseline mask (pairs before 2021); the five largest
are listed. Writes mask_effect.json in data/results/challenge4/mask_effect/.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import shapely
from pyproj import Transformer
from rasterio import features
from shapely.geometry import shape

from pipeline import config
from pipeline.c4.forest import farm_cover, large_patches, near_farm, tree_cover
from pipeline.errors import PipelineError

REMOVED_IF_INSIDE_BELOW = 0.5


def _ha(mask: np.ndarray, px_ha: float) -> float:
    return round(float(mask.sum()) * px_ha, 1)


def effect(path: Path, kind: str, stage3: Path | None = None) -> dict:
    from pipeline.c4.prepare import prepare

    prep = prepare(path, kind)
    g = prep.area.grid
    px_ha = g.pixel_area_m2 / 1e4
    a = prep.area_mask
    out = {"area": prep.area.name, "kind": kind, "area_km2": round(prep.area.area_km2, 1), "masks": {},
           "rule": {"min_patch_ha": config.C4_FOREST_MIN_PATCH_HA, "connectivity": config.C4_FOREST_CONNECTIVITY,
                    "farm_dist_m": config.C4_FOREST_FARM_DIST_M,
                    "farm_classes": list(config.C4_FOREST_FARM_CLASSES)}}
    for key in (2020, 2021):
        years = config.baseline_mask_years(key)
        wcs = [prep.worldcover[y] for y in years]
        tree = tree_cover(wcs)
        min_px = int(np.ceil(config.C4_FOREST_MIN_PATCH_HA * 1e4 / g.pixel_area_m2 - 1e-9))
        big = large_patches(tree, min_px, config.C4_FOREST_CONNECTIVITY)
        far = ~near_farm(farm_cover(wcs), config.C4_FOREST_FARM_DIST_M, g.pixel_size)
        t, f = tree & a, prep.forest(key)
        out["masks"]["before_2021" if key == 2020 else "from_2021"] = {
            "worldcover_years": list(years), "wc2020_tree_ha": _ha((prep.worldcover[2020] == 10) & a, px_ha),
            "tree_cover_ha": _ha(t, px_ha), "forest_ha": _ha(f, px_ha),
            "kept_percent": round(100 * float(f.sum()) / max(int(t.sum()), 1), 1),
            "removed_small_patch_only_ha": _ha(t & ~big & far, px_ha),
            "removed_near_farm_only_ha": _ha(t & big & ~far, px_ha),
            "removed_both_ha": _ha(t & ~big & ~far, px_ha),
        }
    wc20, wc21 = prep.worldcover[2020], prep.worldcover[2021]
    out["tree2020_farm2021_ha"] = _ha((wc20 == config.WORLDCOVER_TREE_CLASS) & np.isin(wc21, config.C4_FOREST_FARM_CLASSES)
                                      & a, px_ha)
    if stage3 is not None and stage3.exists():
        gj = json.loads(stage3.read_text(encoding="utf-8"))
        to_utm = Transformer.from_crs("EPSG:4326", f"EPSG:{g.epsg}", always_xy=True).transform
        base = prep.forest(2020)
        rows = []
        for feat in gj["features"]:
            poly = shapely.transform(shape(feat["geometry"]), to_utm, interleaved=False)
            m = features.geometry_mask([poly], out_shape=g.shape, transform=g.transform, invert=True, all_touched=False)
            n = int(m.sum())
            inside = float((m & base).sum()) / n if n else 0.0
            pr = feat["properties"]
            rows.append({"id": pr["id"], "area_ha": pr["area_ha"], "presumed_cause": pr["presumed_cause"],
                         "share_in_new_mask": round(inside, 3), "removed": inside < REMOVED_IF_INSIDE_BELOW})
        rem = [r for r in rows if r["removed"]]
        out["stage3_polygons"] = {
            "file": str(stage3), "polygons": len(rows), "area_ha": round(sum(r["area_ha"] for r in rows), 2),
            "removed": len(rem), "removed_ha": round(sum(r["area_ha"] for r in rem), 2),
            "rule": f"removed if less than {REMOVED_IF_INSIDE_BELOW:.0%} of its pixels are in the new baseline mask",
            "largest_5": sorted(rows, key=lambda r: -r["area_ha"])[:5], "rows": rows}
    out["created_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    d = config.C4_RESULTS_DIR / "mask_effect"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{prep.area.name}.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def main(argv=None) -> int:
    from pipeline.c4.prepare import area_path

    ap = argparse.ArgumentParser(prog="python -m validation.c4_mask_effect", description=__doc__.split("\n\n")[0])
    w = ap.add_mutually_exclusive_group(required=True)
    w.add_argument("--district", choices=config.C4_DISTRICTS + ("all",))
    w.add_argument("--aoi", type=Path)
    a = ap.parse_args(argv)
    try:
        jobs = ([area_path(aoi=a.aoi) + (None,)] if a.aoi else
                [area_path(district=d) + (config.C4_RESULTS_DIR / "_stage3" / d / f"loss_{d}.geojson",)
                 for d in (config.C4_DISTRICTS if a.district == "all" else (a.district,))])
        for path, kind, s3 in jobs:
            r = effect(path, kind, s3)
            for k, m in r["masks"].items():
                print(f"{r['area']} {k}: tree cover {m['tree_cover_ha']} ha -> forest {m['forest_ha']} ha "
                      f"({m['kept_percent']}% kept; removed: small patch {m['removed_small_patch_only_ha']}, near "
                      f"farm {m['removed_near_farm_only_ha']}, both {m['removed_both_ha']} ha)")
            print(f"  WorldCover 2020 tree mapped as cropland/built-up in 2021: {r['tree2020_farm2021_ha']} ha")
            s = r.get("stage3_polygons")
            if s:
                print(f"  stage-3 polygons removed: {s['removed']} of {s['polygons']} ({s['removed_ha']} of "
                      f"{s['area_ha']} ha); 5 largest: " + ", ".join(
                          f"#{x['id']} {x['area_ha']} ha {x['presumed_cause']} in-mask {x['share_in_new_mask']}"
                          f" {'REMOVED' if x['removed'] else 'kept'}" for x in s["largest_5"]))
    except PipelineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
