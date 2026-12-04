import warnings

import numpy as np
import pytest

from pipeline.processing.indices import compute_indices, normalized_difference, ndvi


def test_ndvi_known_values():
    bands = {"B08": np.array([0.5, 0.3], dtype=np.float32), "B04": np.array([0.1, 0.3], dtype=np.float32)}
    np.testing.assert_allclose(ndvi(bands), [0.4 / 0.6, 0.0], rtol=1e-6)


def test_zero_denominator_and_nodata_give_nan_without_warnings():
    a = np.array([0.0, np.nan, 0.2, 0.4, 0.1], dtype=np.float32)
    b = np.array([0.0, 0.1, np.nan, -0.4, 0.1], dtype=np.float32)
    with warnings.catch_warnings(), np.errstate(all="raise"):
        warnings.simplefilter("error")
        out = normalized_difference(a, b)
    assert out.dtype == np.float32
    assert np.isnan(out[:4]).all()  # 0/0, NaN in a, NaN in b, a + b == 0
    assert out[4] == 0.0


def test_values_stay_in_range_with_negative_reflectance():
    out = normalized_difference(np.array([0.3], np.float32), np.array([-0.2], np.float32))
    assert -1.0 <= out[0] <= 1.0


def test_compute_indices_names_and_formulas():
    rng = np.random.default_rng(42)
    bands = {b: rng.uniform(0.01, 0.5, (4, 4)).astype(np.float32) for b in ("B04", "B08", "B11", "B12")}
    idx = compute_indices(bands)
    assert set(idx) == {"NDVI", "NBR", "NDMI"}
    b8 = bands["B08"]
    np.testing.assert_allclose(idx["NBR"], (b8 - bands["B12"]) / (b8 + bands["B12"]), rtol=1e-5)
    np.testing.assert_allclose(idx["NDMI"], (b8 - bands["B11"]) / (b8 + bands["B11"]), rtol=1e-5)


@pytest.mark.parametrize("shape", [(3,), (2, 3), (2, 2, 2)])
def test_shapes_preserved(shape):
    assert normalized_difference(np.ones(shape), np.zeros(shape)).shape == shape
