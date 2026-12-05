"""Strict vs boundary-tolerant vs object metrics on synthetic masks."""

import numpy as np
import pytest

from pipeline.metrics import all_metrics, objects, strict, sum_counts, tolerant


def _square(shape, r0, c0, size):
    m = np.zeros(shape, bool)
    m[r0:r0 + size, c0:c0 + size] = True
    return m


def test_one_pixel_shift_is_strict_wrong_tolerant_right():
    dom = np.ones((40, 40), bool)
    ref = np.zeros_like(dom)
    ref[10:30, 20] = True  # a 1-pixel wide line of reference loss
    pred = np.roll(ref, 1, axis=1)  # same line shifted by one pixel (10 m)
    s = strict(pred, ref, dom)
    assert s["confusion_matrix"]["tp"] == 0 and s["f1"] == 0.0
    t = tolerant(pred, ref, dom, pixel_m=10.0, tol_m=30.0)
    assert t["precision"] == 1.0 and t["recall"] == 1.0 and t["f1"] == 1.0


def test_shift_beyond_tolerance_is_wrong_for_both():
    dom = np.ones((40, 40), bool)
    ref = _square(dom.shape, 5, 5, 3)
    pred = _square(dom.shape, 5, 12, 3)  # 4 empty columns between: 40 m from the nearest reference pixel
    t = tolerant(pred, ref, dom, pixel_m=10.0, tol_m=30.0)
    assert t["precision"] == 0.0 and t["recall"] == 0.0
    o = objects(pred, ref, dom, pixel_m=10.0, tol_m=30.0)
    assert o == {"ref_patches": 1, "ref_patches_hit": 0, "hit_rate": 0.0, "pred_patches": 1,
                 "pred_patches_without_ref": 1}


def test_tolerance_scales_with_ground_pixel_size():
    dom = np.ones((40, 40), bool)
    ref = _square(dom.shape, 10, 10, 4)
    pred = np.roll(ref, 4, axis=1)  # 4 pixels: 40 m at 10 m pixels, 26 m at 6.5 m pixels
    assert tolerant(pred, ref, dom, 10.0, 30.0)["recall"] < 1.0
    assert tolerant(pred, ref, dom, 6.5, 30.0)["recall"] == 1.0


def test_object_hits_and_orphans():
    dom = np.ones((50, 50), bool)
    ref = _square(dom.shape, 5, 5, 4) | _square(dom.shape, 30, 30, 4)
    pred = _square(dom.shape, 6, 6, 2) | _square(dom.shape, 40, 5, 3)  # hits patch 1, one orphan, misses patch 2
    o = objects(pred, ref, dom, 10.0, 30.0)
    assert (o["ref_patches"], o["ref_patches_hit"], o["hit_rate"]) == (2, 1, 0.5)
    assert (o["pred_patches"], o["pred_patches_without_ref"]) == (2, 1)


def test_domain_restricts_both_masks():
    dom = np.zeros((20, 20), bool)
    dom[:, :10] = True
    ref = _square(dom.shape, 5, 12, 3)  # outside the domain: ignored
    pred = _square(dom.shape, 5, 2, 3)
    m = all_metrics(pred, ref, dom, 10.0)
    assert m["strict"]["confusion_matrix"]["fn"] == 0 and m["tolerant"]["ref_pixels"] == 0


def test_pooling_sums_counts():
    dom = np.ones((30, 30), bool)
    ref = _square(dom.shape, 5, 5, 4)
    a = all_metrics(ref, ref, dom, 10.0)
    b = all_metrics(np.zeros_like(ref), ref, dom, 10.0)
    pooled = sum_counts([a, b])
    assert pooled["strict"]["recall"] == 0.5
    assert pooled["tolerant"]["recall"] == 0.5 and pooled["tolerant"]["precision"] == 1.0
    assert pooled["objects"]["ref_patches"] == 2 and pooled["objects"]["hit_rate"] == 0.5


def test_tolerant_f1_is_zero_when_nothing_is_predicted():
    from pipeline.metrics import strict, tolerant

    ref = np.zeros((20, 20), bool)
    ref[5:10, 5:10] = True
    pred = np.zeros_like(ref)
    dom = np.ones_like(ref)
    assert strict(pred, ref, dom)["f1"] == 0.0
    t = tolerant(pred, ref, dom, 10.0)
    assert t["precision"] is None and t["recall"] == 0.0 and t["f1"] == 0.0
    assert tolerant(pred, pred, dom, 10.0)["f1"] is None  # nothing predicted, nothing to find


def test_patch_confidence_is_the_mean_probability_per_polygon(utm_grid):
    from pipeline.models.rf import patch_confidence
    from pipeline.postprocess.vectorize import polygonize

    mask = np.zeros(utm_grid.shape, bool)
    mask[10:20, 10:20] = True
    mask[50:55, 60:70] = True
    prob = np.full(utm_grid.shape, 0.1, np.float32)
    prob[10:20, 10:20] = 0.9
    prob[50:55, 60:65] = 0.6
    prob[50:55, 65:70] = 0.8
    patches = polygonize(mask, utm_grid, min_area_ha=0.0)
    got = sorted(patch_confidence(prob, patches.mask, patches.polygons, utm_grid))
    assert got == pytest.approx([0.7, 0.9], abs=1e-4)
