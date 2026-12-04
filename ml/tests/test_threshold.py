import numpy as np

from pipeline import config
from pipeline.models.threshold import detect_loss


def test_threshold_inside_forest_only():
    # values chosen to be exact in float32, so the boundary case is really "equal"
    before = np.array([[0.75, 0.75, 0.75, 0.75, 0.75]], np.float32)
    after = np.array([[0.25, 0.5, 0.6875, 0.25, np.nan]], np.float32)
    forest = np.array([[1, 1, 1, 0, 1]], bool)
    res = detect_loss(before, after, forest, threshold=-0.25)
    # -0.5 -> loss; exactly -0.25 -> loss (<=); -0.0625 -> no; outside forest -> no; NaN -> no
    np.testing.assert_array_equal(res.loss, [[True, True, False, False, False]])
    np.testing.assert_array_equal(res.decidable, [[True, True, True, False, False]])
    np.testing.assert_array_equal(res.dndvi[0, :4], [-0.5, -0.25, -0.0625, -0.5])
    assert np.isnan(res.dndvi[0, 4])
    assert res.params == {"dndvi_threshold": -0.25}


def test_aoi_mask_and_default_threshold(rng):
    before = rng.uniform(0.6, 0.9, (20, 20)).astype(np.float32)
    after = before.copy()
    after[5:10, 5:10] -= 0.5  # a clear-cut
    forest = np.ones_like(before, bool)
    aoi = np.ones_like(before, bool)
    aoi[:, 8:] = False
    res = detect_loss(before, after, forest, aoi)
    assert res.loss.sum() == 5 * 3  # columns 5..7 inside the AOI
    assert res.params["dndvi_threshold"] == config.DNDVI_THRESHOLD
