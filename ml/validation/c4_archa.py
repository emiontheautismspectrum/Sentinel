r"""Archa (open juniper woodland) under-detection check: Dynamic World vs WorldCover 2020.

    python -m validation.c4_archa --district zaamin|bostanlyk|all

Inside each district (Google Earth Engine, server-side sums at 10 m in UTM 42N):
- WorldCover 2020 v100 tree cover (the baseline mask of the 2018 pairs);
- Dynamic World V1 "trees" as the most frequent label of July-August 2018 images;
- the area that Dynamic World calls trees and WorldCover does not, and the reverse.
Only a report: the forest mask is NOT switched (a switch would change every result
and needs its own validation). Writes data/results/challenge4/<district>/archa_check.json.
Earth Engine project: EE_PROJECT or config.EE_PROJECT_DEFAULT.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone

from pipeline import config


def check(district: str) -> dict:
    import ee

    ee.Initialize(project=os.environ.get("EE_PROJECT") or config.EE_PROJECT_DEFAULT)
    gj = json.loads((config.DISTRICTS_DIR / f"{district}.geojson").read_text(encoding="utf-8"))
    region = ee.Geometry(gj["geometry"])
    dw_col = (ee.ImageCollection("GOOGLE/DYNAMICWORLD/V1").filterBounds(region)
              .filterDate("2018-07-01", "2018-09-01").select("label"))
    n_images = dw_col.size().getInfo()
    dw = dw_col.reduce(ee.Reducer.mode()).eq(1)
    wc = ee.ImageCollection("ESA/WorldCover/v100").first().select("Map").eq(config.WORLDCOVER_TREE_CLASS)
    area = ee.Image.pixelArea().divide(1e4)
    img = ee.Image.cat([area.updateMask(wc).rename("wc"), area.updateMask(dw).rename("dw"),
                        area.updateMask(dw.And(wc.Not())).rename("dw_only"),
                        area.updateMask(wc.And(dw.Not())).rename("wc_only"),
                        area.updateMask(dw.mask()).rename("dw_observed")])
    sums = img.reduceRegion(reducer=ee.Reducer.sum(), geometry=region, crs="EPSG:32642", scale=10,
                            maxPixels=1e10, tileScale=4).getInfo()
    res = {k: round(float(v or 0), 1) for k, v in sums.items()}
    out = {
        "district": district, "dynamic_world_images_jul_aug_2018": n_images,
        "worldcover_2020_tree_ha": res["wc"], "dynamic_world_2018_trees_ha": res["dw"],
        "dw_trees_not_worldcover_ha": res["dw_only"], "worldcover_tree_not_dw_ha": res["wc_only"],
        "dw_observed_ha": res["dw_observed"],
        "dw_adds_percent_of_worldcover": round(100 * res["dw_only"] / res["wc"], 1) if res["wc"] else None,
        "method": "Dynamic World V1 label mode of July-August 2018 images == trees (1); ESA WorldCover v100 "
                  "class 10; pixel areas summed at 10 m in EPSG:32642 inside the geoBoundaries district.",
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mask_switched": False,
    }
    d = config.C4_RESULTS_DIR / district
    d.mkdir(parents=True, exist_ok=True)
    (d / "archa_check.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--district", choices=config.C4_DISTRICTS + ("all",), default="all")
    a = ap.parse_args(argv)
    for d in config.C4_DISTRICTS if a.district == "all" else (a.district,):
        r = check(d)
        print(f"{d}: WorldCover 2020 tree {r['worldcover_2020_tree_ha']:.0f} ha, Dynamic World 2018 trees "
              f"{r['dynamic_world_2018_trees_ha']:.0f} ha, DW trees outside WorldCover {r['dw_trees_not_worldcover_ha']:.0f} ha "
              f"(+{r['dw_adds_percent_of_worldcover']}%), WorldCover tree not DW {r['worldcover_tree_not_dw_ha']:.0f} ha")
    return 0


if __name__ == "__main__":
    sys.exit(main())
