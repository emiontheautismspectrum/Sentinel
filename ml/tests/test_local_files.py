"""Local GeoTIFF inputs: BOA_ADD_OFFSET detection, mixed scaling, no-data values."""

import json
from datetime import date

import numpy as np
import pytest
import rasterio

from pipeline import config
from pipeline.aoi import load_aoi
from pipeline.errors import PipelineError
from pipeline.period import parse_period
from pipeline.sources import local_files

from helpers import SUMMER_23, SUMMER_24, write_scene

SUMMER = parse_period(SUMMER_23)


@pytest.fixture
def aoi(tmp_path):
    p = tmp_path / "aoi.geojson"
    lon, lat, d = 69.90, 41.60, 0.01
    p.write_text(json.dumps({"type": "Polygon", "coordinates": [[[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]]}))
    return load_aoi(p)


def _values(rng, shape, base_lo, base_hi):
    """Random DN per band in [base_lo, base_hi)."""
    return {b: rng.integers(base_lo, base_hi, shape) for b in config.S2_SPECTRAL_BANDS}


def _write(aoi, path, values, scl=None, **kw):
    g = aoi.grid
    scl = np.full(g.shape, 4) if scl is None else scl
    write_scene(path, g.transform, f"EPSG:{g.epsg}", g.shape, values, scl, **kw)
    return (local_files.date_from_name(path.name), path)


VEG = (300, 900)        # vegetation-like visible DN without offset: many below 1000
SHIFTED = (1300, 1900)  # the same reflectances with +1000 (baseline >= 04.00 raw DN)


@pytest.mark.parametrize("tags,expected", [
    ({"BOA_ADD_OFFSET": "-1000"}, -1000),
    ({"BOA_ADD_OFFSET_B02": "-1000"}, -1000),
    ({"PROCESSING_BASELINE": "05.10"}, -1000),
    ({"PROCESSING_BASELINE": "03.01"}, 0),
    ({"BOA_ADD_OFFSET": "0"}, 0),
])
def test_offset_from_tags(aoi, tmp_path, rng, tags, expected):
    vals = _values(rng, aoi.grid.shape, *SHIFTED)
    f = _write(aoi, tmp_path / "S2_20230610.tif", vals, tags=tags)
    stack = local_files.stack_from_files([f], aoi, SUMMER)
    assert stack.input_offset == expected
    np.testing.assert_array_equal(stack.bands["B04"][0], vals["B04"] + expected)  # harmonized on read


def test_offset_from_gdal_scale_offset(aoi, tmp_path, rng):
    vals = _values(rng, aoi.grid.shape, *SHIFTED)
    _, path = f = _write(aoi, tmp_path / "S2_20230610.tif", vals)
    with rasterio.open(path, "r+") as dst:
        dst.scales = [1e-4] * 6 + [1.0]
        dst.offsets = [-0.1] * 6 + [0.0]  # reflectance = DN * 1e-4 - 0.1  ->  DN offset -1000
    assert local_files.stack_from_files([f], aoi, SUMMER).input_offset == -1000


@pytest.mark.parametrize("lo_hi,expected", [(SHIFTED, -1000), (VEG, 0)])
def test_offset_from_value_distribution(aoi, tmp_path, rng, lo_hi, expected):
    files = [_write(aoi, tmp_path / f"S2_202306{10 + k}.tif", _values(rng, aoi.grid.shape, *lo_hi)) for k in range(2)]
    stack = local_files.stack_from_files(files, aoi, SUMMER)
    assert stack.input_offset == expected


def test_cloudy_pixels_do_not_drive_detection(aoi, tmp_path, rng):
    vals = _values(rng, aoi.grid.shape, *SHIFTED)
    vals["B02"][:, :5] = 50  # dark values, but only under cloud (SCL 9)
    scl = np.full(aoi.grid.shape, 4)
    scl[:, :5] = 9
    f = _write(aoi, tmp_path / "S2_20230610.tif", vals, scl=scl)
    assert local_files.stack_from_files([f], aoi, SUMMER).input_offset == -1000


def test_ambiguous_distribution_is_refused(aoi, tmp_path, rng):
    vals = _values(rng, aoi.grid.shape, *SHIFTED)
    vals["B03"][rng.random(vals["B03"].shape) < 0.005] = 500  # ~0.17 % of pooled B02-B04 values below 1000
    f = _write(aoi, tmp_path / "S2_20230610.tif", vals)
    with pytest.raises(PipelineError, match="cannot tell"):
        local_files.stack_from_files([f], aoi, SUMMER)


def test_mixed_scaling_within_a_period_is_refused(aoi, tmp_path, rng):
    a = _write(aoi, tmp_path / "S2_20230610.tif", _values(rng, aoi.grid.shape, *SHIFTED), tags={"BOA_ADD_OFFSET": "-1000"})
    b = _write(aoi, tmp_path / "S2_20230620.tif", _values(rng, aoi.grid.shape, *VEG), tags={"PROCESSING_BASELINE": "03.00"})
    with pytest.raises(PipelineError, match="mixes reflectance scalings"):
        local_files.stack_from_files([a, b], aoi, SUMMER)


def test_known_offset_skips_detection(aoi, tmp_path, rng):
    vals = _values(rng, aoi.grid.shape, *SHIFTED)
    f = _write(aoi, tmp_path / "S2_20230610.tif", vals)
    stack = local_files.stack_from_files([f], aoi, SUMMER, known_offset=0)
    assert stack.input_offset == 0
    np.testing.assert_array_equal(stack.bands["B08"][0], vals["B08"])


def test_nodata_minus_32768_and_zero(aoi, tmp_path, rng):
    g = aoi.grid
    vals = _values(rng, g.shape, *VEG)
    vals["B04"][0, 0] = -32768
    vals["B04"][0, 1] = 0
    # declared nodata -32768 (CDSE style): -32768 is no data, 0 is a valid value
    f1 = _write(aoi, tmp_path / "S2_20230610.tif", vals, nodata=-32768, dtype="int16")
    s1 = local_files.stack_from_files([f1], aoi, SUMMER)
    assert s1.bands["B04"][0, 0, 0] == config.S2_DN_NODATA and s1.bands["B04"][0, 0, 1] == 0
    # no declared nodata (raw ESA style): both -32768 and 0 are no data
    f2 = _write(aoi, tmp_path / "S2_20230620.tif", vals, dtype="int16")
    s2 = local_files.stack_from_files([f2], aoi, SUMMER, known_offset=0)
    assert s2.bands["B04"][0, 0, 0] == config.S2_DN_NODATA and s2.bands["B04"][0, 0, 1] == config.S2_DN_NODATA


def test_offset_files_treat_raw_zero_as_nodata(aoi, tmp_path, rng):
    vals = _values(rng, aoi.grid.shape, *SHIFTED)
    vals["B08"][0, 0] = 0
    f = _write(aoi, tmp_path / "S2_20230610.tif", vals, nodata=-32768, dtype="int16", tags={"BOA_ADD_OFFSET": "-1000"})
    stack = local_files.stack_from_files([f], aoi, SUMMER)
    assert stack.bands["B08"][0, 0, 0] == config.S2_DN_NODATA  # not -1000


def test_cli_refuses_different_scaling_before_and_after(scenario, caplog):
    sc = scenario()
    for path in sc.inputs.glob("S2_2024*.tif"):  # after-period files declare the offset
        with rasterio.open(path, "r+") as dst:
            dst.update_tags(BOA_ADD_OFFSET="-1000")
    assert sc.cli(SUMMER_23, SUMMER_24, "--run-id", "mixed") == 2
    assert "different reflectance scaling" in caplog.text
    assert not (sc.results / "mixed").exists()
