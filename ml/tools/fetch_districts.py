r"""Download the Challenge 4 district boundaries from geoBoundaries (UZB, ADM2).

    python ml/tools/fetch_districts.py

Writes ml/aois/districts/<name>.geojson (one Feature, EPSG:4326) and
ml/aois/districts/SOURCE.md (source, licence, download date, checks). The
geoBoundaries names are matched exactly and each district must contain a known
point (the Zaamin test AOI, the Charvak reservoir shore), so a renamed or moved
unit stops the script instead of saving the wrong polygon.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests
from pyproj import Geod
from shapely.geometry import Point, mapping, shape

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import config  # noqa: E402

API = "https://www.geoboundaries.org/api/current/gbOpen/UZB/ADM2/"
# name -> (geoBoundaries shapeName, a point (lon, lat) that must lie inside, what it is)
DISTRICTS = {
    # the published name has a Cyrillic U+0430 in place of the second Latin "a"
    "zaamin": ("Za" + chr(0x430) + "min", (68.51, 39.63), "uz_test_zaamin AOI (Zaamin National Park area)"),
    "bostanlyk": ("Bostanlik", (70.05, 41.62), "Charvak reservoir shore"),
}


def main() -> int:
    meta = requests.get(API, timeout=60).json()
    gj = requests.get(meta["gjDownloadURL"], timeout=300).json()
    out_dir = config.DISTRICTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    geod = Geod(ellps="WGS84")
    rows = []
    for name, (shape_name, (lon, lat), what) in DISTRICTS.items():
        feats = [f for f in gj["features"] if f["properties"].get("shapeName") == shape_name]
        if len(feats) != 1:
            print(f"error: {len(feats)} features named {shape_name!r}", file=sys.stderr)
            return 2
        geom = shape(feats[0]["geometry"])
        if not geom.contains(Point(lon, lat)):
            print(f"error: {shape_name!r} does not contain the check point {lon}, {lat} ({what})", file=sys.stderr)
            return 2
        area = abs(geod.geometry_area_perimeter(geom)[0]) / 1e6
        props = {"name": name, "shapeName": shape_name, "shapeID": feats[0]["properties"].get("shapeID"),
                 "source": f"geoBoundaries gbOpen UZB ADM2 {meta['boundaryID']}", "area_km2": round(area, 1)}
        feature = {"type": "Feature", "properties": props, "geometry": mapping(geom)}
        (out_dir / f"{name}.geojson").write_text(json.dumps(feature), encoding="utf-8")
        rows.append(f"| `{name}.geojson` | {shape_name} | {props['shapeID']} | {area:.0f} | {what} |")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    md = f"""# District boundaries (Challenge 4)

| Item | Value |
|---|---|
| Source | geoBoundaries, gbOpen, Uzbekistan ADM2 (`{meta['boundaryID']}`), {API} |
| Upstream source | {meta.get('boundarySource')} ({meta.get('boundarySourceURL')}) |
| Licence | {meta.get('boundaryLicense')} |
| Year represented | {meta.get('boundaryYearRepresented')} |
| geoBoundaries build date | {meta.get('buildDate')} |
| Downloaded | {today} by `python ml/tools/fetch_districts.py` |
| CRS | EPSG:4326 (as published) |

| File | shapeName | shapeID | Area, km2 (geodesic) | Check point inside |
|---|---|---|---|---|
{chr(10).join(rows)}

Names: the brief's "Zaamin" is geoBoundaries' `Zaаmin` (Zomin; its third letter is the Cyrillic а, U+0430, in the published file), "Bostanlyk" is `Bostanlik`
(Bo'stonliq). Attribution required by the licence: "geoBoundaries (Runfola et al. 2020,
PLoS ONE 15(4): e0231866), data from {meta.get('boundarySource')}". Administrative
boundaries are for analysis only and imply no position on any border.
"""
    (out_dir / "SOURCE.md").write_text(md, encoding="utf-8")
    print("\n".join(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
