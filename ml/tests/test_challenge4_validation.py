"""Challenge 4 validation helpers: tiled tolerant metrics, threshold-only label sheets."""

import numpy as np
import pytest

from pipeline.c4.area import Tile
from pipeline.metrics import tolerant
from validation.challenge4 import tolerant_tiled
from validation.reference_points import estimate


def test_tolerant_tiled_equals_whole_area(rng):
    pred = rng.random((60, 80)) > 0.97
    ref = np.roll(pred, 2, axis=1) | (rng.random((60, 80)) > 0.99)
    domain = rng.random((60, 80)) > 0.1
    tiles = [Tile(f"T{r}_{c}", r * 20, c * 20, 20, 20) for r in range(3) for c in range(4)]
    whole = tolerant(pred, ref, domain, 10.0)
    tiled = tolerant_tiled(pred, ref, domain, tiles, 10.0)
    for k in ("pred_pixels", "pred_matched", "ref_pixels", "ref_matched", "precision", "recall", "f1"):
        assert tiled[k] == whole[k], k


def test_reference_points_threshold_only_sheet():
    pts = [{"id": f"P{i:03d}", "stratum": "predicted_loss" if i < 10 else "predicted_no_loss",
            "pred_threshold": i < 10} for i in range(20)]
    labels = {p["id"]: ("loss" if int(p["id"][1:]) < 8 else "no_loss") for p in pts}
    res = estimate(pts, labels, {"predicted_loss": 100, "predicted_no_loss": 10000}, bootstrap=50)
    assert set(res["models"]) == {"threshold"}
    assert res["models"]["threshold"]["precision"] == 0.8
    assert "delta_f1_rf_minus_threshold" not in res


def test_context_ring_shares():
    from affine import Affine
    from shapely.geometry import box

    from pipeline.aoi import Grid
    from validation.c4_context import ring_shares

    g = Grid(32642, Affine(10, 0, 500000, 0, -10, 4600000), 100, 100)
    wc = np.full((100, 100), 10, np.uint8)
    wc[:, :50] = 40  # cropland west of x = 500500
    poly = box(500400, 4599400, 500600, 4599600)  # 2 x 2 ha square across the boundary
    s = ring_shares(poly, wc, g)
    assert s["pixels"] > 0
    assert s["cropland"] == pytest.approx(0.5, abs=0.05) and s["tree"] == pytest.approx(0.5, abs=0.05)
    assert s["farmland"] == s["cropland"]


def test_is_429_uses_status_code_first():
    from pipeline.c4.composites import _is_429

    class E(Exception):
        def __init__(self, msg, code=None):
            super().__init__(msg)
            self.http_status_code = code

    assert _is_429(E("whatever", 429))
    assert not _is_429(E("[404] JobNotFound: job j-26120504291 not found", 404))
    assert _is_429(E("[429] Too Many Requests"))
    assert not _is_429(E("j-2612050429 failed"))
