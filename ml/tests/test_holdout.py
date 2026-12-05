"""The frozen evaluation AOIs listed in ml/aois/HOLDOUT.md must not change."""

import hashlib
import json
import re

from pipeline import config
from pipeline.aoi import load_aoi, round_coords

HOLDOUT = config.AOIS_DIR / "HOLDOUT.md"
ROW = re.compile(r"^\| `([^`]+\.geojson)` \| [^|]+ \| `([0-9a-f]{16})` \|$")


def _geometry_hash(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    feature = data["features"][0] if data["type"] == "FeatureCollection" else data
    geometry = feature["geometry"] if feature.get("type") == "Feature" else feature
    return hashlib.sha256(json.dumps(round_coords(geometry, 7), sort_keys=True).encode()).hexdigest()[:16]


def test_holdout_geometries_are_unchanged():
    rows = [ROW.match(line).groups() for line in HOLDOUT.read_text(encoding="utf-8").splitlines() if ROW.match(line)]
    names = {name for name, _ in rows}
    assert {f"{n}.geojson" for n in ("uz_demo_namangan", "uz_test_zaamin", "uz_demo_bostanliq",
                                    "uz_control_ugam", "uz_negative_syrdarya")} <= names
    assert re.search(r"Frozen on \*\*\d{4}-\d{2}-\d{2}\*\*", HOLDOUT.read_text(encoding="utf-8"))
    for name, expected in rows:
        path = config.AOIS_DIR / name
        assert _geometry_hash(path) == expected, f"{name} geometry changed after freezing"
        assert load_aoi(path).name == path.stem  # every frozen AOI has a matching name property
