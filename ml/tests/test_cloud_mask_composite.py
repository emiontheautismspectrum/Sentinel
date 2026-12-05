from datetime import date

import numpy as np
import pytest

from pipeline import config
from pipeline.errors import PipelineError
from pipeline.processing.cloud_mask import scl_valid, valid_observations
from pipeline.processing.composite import check_coverage, median_composite
from pipeline.sources import SceneStack


def test_scl_classes():
    scl = np.arange(12, dtype=np.uint8).reshape(3, 4)
    valid = scl_valid(scl)
    # usable: cast shadows, vegetation, not vegetated, water, unclassified
    assert set(np.flatnonzero(valid.ravel())) == {2, 4, 5, 6, 7}
    # masked: no data, defective, cloud shadow, cloud medium/high, cirrus, snow
    assert set(np.flatnonzero(~valid.ravel())) == {0, 1, 3, 8, 9, 10, 11}


def _stack(grid, period, dn_values, scl_values):
    """dn_values/scl_values: per-date scalars broadcast over the grid."""
    t = len(dn_values)
    bands = {b: np.empty((t, *grid.shape), np.int16) for b in config.S2_SPECTRAL_BANDS}
    for b in bands:
        for k, v in enumerate(dn_values):
            bands[b][k] = v
    scl = np.empty((t, *grid.shape), np.uint8)
    for k, v in enumerate(scl_values):
        scl[k] = v
    dates = [date(2023, 6, 1 + k) for k in range(t)]
    return SceneStack(period=period, grid=grid, dates=dates, bands=bands, scl=scl)


def test_valid_observations_drop_nodata_dn_but_keep_zero(utm_grid, summer_2023):
    stack = _stack(utm_grid, summer_2023, [1000, config.S2_DN_NODATA, 2000, 0], [4, 4, 9, 4])
    valid = valid_observations(stack)
    assert valid[0].all() and not valid[1].any() and not valid[2].any()
    assert valid[3].all()  # harmonized DN 0 (reflectance 0) is a value, not no data


def test_median_ignores_cloudy_observations(utm_grid, summer_2023):
    # clear: 1000, 3000, 2000 -> median 2000; cloud (9) at 9000 and shadow (3) at 50 are ignored
    stack = _stack(utm_grid, summer_2023, [1000, 9000, 3000, 50, 2000], [4, 9, 5, 3, 4])
    comp = median_composite(stack, valid_observations(stack))
    assert (comp.count == 3).all()
    np.testing.assert_allclose(comp.bands["B04"], 2000 * config.S2_DN_SCALE + config.S2_DN_OFFSET * config.S2_DN_SCALE)


def test_pixels_without_clear_obs_are_nan_and_coverage_fails(utm_grid, summer_2023):
    stack = _stack(utm_grid, summer_2023, [1000, 2000], [4, 4])
    stack.scl[:, :50, :] = 8  # top half always cloudy
    comp = median_composite(stack, valid_observations(stack))
    assert np.isnan(comp.bands["B08"][:50]).all() and np.isfinite(comp.bands["B08"][50:]).all()
    assert (comp.count[:50] == 0).all()
    aoi = np.ones(utm_grid.shape, bool)
    with pytest.raises(PipelineError, match="2023-06-01/2023-08-31"):
        check_coverage(comp, aoi, max_share=0.30)
    assert check_coverage(comp, aoi, max_share=0.6) == pytest.approx(0.5)
