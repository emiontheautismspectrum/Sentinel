"""Guards against split leakage. Every check raises AssertionError on failure.

- a split's tiles carry that split in their id and paths, and come from its manifest;
- no tile id is shared between train/val and test;
- no train or val tile overlaps a test tile on the ground;
- no train or val tile overlaps an evaluation AOI listed in ml/aois/HOLDOUT.md.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from shapely.geometry import box, shape

from pipeline import config
from pipeline.errors import PipelineError

from . import ukraine

_HOLDOUT_ROW = re.compile(r"^\| `([^`]+\.geojson)` \|")


def holdout_aois(aois_dir: Path = config.AOIS_DIR) -> dict[str, object]:
    """Evaluation-only AOIs (name -> shapely geometry, EPSG:4326) from HOLDOUT.md."""
    out = {}
    for line in (aois_dir / "HOLDOUT.md").read_text(encoding="utf-8").splitlines():
        m = _HOLDOUT_ROW.match(line)
        if m:
            data = json.loads((aois_dir / m.group(1)).read_text(encoding="utf-8-sig"))
            feat = data["features"][0] if data.get("type") == "FeatureCollection" else data
            out[m.group(1)] = shape(feat["geometry"] if feat.get("type") == "Feature" else feat)
    return out


class LeakageError(PipelineError):
    """Training or evaluation data would mix splits or touch an evaluation AOI."""


def _require(ok: bool, message: str) -> None:
    # A real exception, not `assert`: these checks must survive `python -O`.
    if not ok:
        raise LeakageError(message)


def _footprints(refs: list[dict], root: Path) -> dict[str, object]:
    return {r["tile"]: box(*ukraine.tile_bounds_wgs84(ukraine.read_grid(root / r["before"]))) for r in refs}


def assert_split_clean(split: str, refs: list[dict], root: Path = config.UKR_DIR,
                       aois_dir: Path = config.AOIS_DIR) -> None:
    tag = f"_{split.upper()}_"
    for r in refs:
        _require(r["split"] == split, f"{r['tile']} is listed under {split} but belongs to {r['split']}")
        _require(tag in r["tile"], f"{r['tile']} is not a {split} tile")
        for k in ("before", "after", "label"):
            _require(r[k].startswith(f"{split}/"), f"{r['tile']}: {k} path {r[k]} is outside {split}/")
    if split == "test":
        return
    test_man = root / "manifest_test.json"
    _require(test_man.exists(), f"{test_man} is missing: fetch the test split first, so {split} tiles can be "
                                "checked against it")
    test_refs = json.loads(test_man.read_text(encoding="utf-8"))["tiles"]
    assert_disjoint(refs, test_refs, root)
    assert_outside_aois(refs, root, aois_dir)


def assert_disjoint(train_refs: list[dict], test_refs: list[dict], root: Path = config.UKR_DIR) -> None:
    shared = {r["tile"] for r in train_refs} & {r["tile"] for r in test_refs}
    _require(not shared, f"tiles in both training and test: {sorted(shared)[:5]}")
    a, b = _footprints(train_refs, root), _footprints(test_refs, root)
    for ta, ga in a.items():
        for tb, gb in b.items():
            # Touching edges are fine; any shared area is leakage.
            _require(ga.intersection(gb).area == 0, f"training tile {ta} overlaps test tile {tb}")


def assert_outside_aois(refs: list[dict], root: Path = config.UKR_DIR, aois_dir: Path = config.AOIS_DIR) -> None:
    aois = holdout_aois(aois_dir)
    for tile, geom in _footprints(refs, root).items():
        for name, aoi in aois.items():
            _require(not geom.intersects(aoi), f"training tile {tile} overlaps evaluation AOI {name}")
