"""Local GeoTIFF inputs: value types, BOA_ADD_OFFSET evidence, mixed scaling, plausibility, no data."""

import json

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


VEG = 0       # vegetation-like DN without offset: visible 300..900, NIR 2300..2900
SHIFTED = 1000  # the same reflectances with +1000 (processing baseline >= 04.00 raw DN)


def _values(rng, shape, shift):
    """Realistic DN: visible B02-B04 300..900, B08 2300..2900, SWIR 1300..1900, plus `shift`."""
    base = {"B02": 300, "B03": 300, "B04": 300, "B08": 2300, "B11": 1300, "B12": 1300}
    return {b: rng.integers(v, v + 600, shape) + shift for b, v in base.items()}


def _write(aoi, path, values, scl=None, **kw):
    g = aoi.grid
    scl = np.full(g.shape, 4) if scl is None else scl
    write_scene(path, g.transform, f"EPSG:{g.epsg}", g.shape, values, scl, **kw)
    return (local_files.date_from_name(path.name), path)


# --------------------------------------------------------------------------- metadata + values agree
@pytest.mark.parametrize("tags,shift,expected", [
    ({"BOA_ADD_OFFSET": "-1000"}, SHIFTED, -1000),
    ({"BOA_ADD_OFFSET_B02": "-1000"}, SHIFTED, -1000),
    ({"PROCESSING_BASELINE": "05.10"}, SHIFTED, -1000),
    ({"PROCESSING_BASELINE": "03.01"}, VEG, 0),
    ({"BOA_ADD_OFFSET": "0"}, VEG, 0),
])
def test_offset_from_tags(aoi, tmp_path, rng, tags, shift, expected):
    vals = _values(rng, aoi.grid.shape, shift)
    f = _write(aoi, tmp_path / "S2_20230610.tif", vals, tags=tags)
    stack = local_files.stack_from_files([f], aoi, SUMMER)
    assert stack.input_offset == expected
    np.testing.assert_array_equal(stack.bands["B04"][0], vals["B04"] + expected)  # harmonized on read


def test_offset_from_gdal_scale_offset(aoi, tmp_path, rng):
    _, path = f = _write(aoi, tmp_path / "S2_20230610.tif", _values(rng, aoi.grid.shape, SHIFTED))
    with rasterio.open(path, "r+") as dst:
        dst.scales = [1e-4] * 6 + [1.0]
        dst.offsets = [-0.1] * 6 + [0.0]  # reflectance = DN * 1e-4 - 0.1  ->  DN offset -1000
    assert local_files.stack_from_files([f], aoi, SUMMER).input_offset == -1000


@pytest.mark.parametrize("shift,expected", [(SHIFTED, -1000), (VEG, 0)])
def test_offset_from_value_distribution(aoi, tmp_path, rng, shift, expected):
    files = [_write(aoi, tmp_path / f"S2_202306{10 + k}.tif", _values(rng, aoi.grid.shape, shift)) for k in range(2)]
    assert local_files.stack_from_files(files, aoi, SUMMER).input_offset == expected


def test_cloudy_pixels_do_not_drive_detection(aoi, tmp_path, rng):
    vals = _values(rng, aoi.grid.shape, SHIFTED)
    vals["B02"][:, :5] = 50  # dark values, but only under cloud (SCL 9)
    scl = np.full(aoi.grid.shape, 4)
    scl[:, :5] = 9
    f = _write(aoi, tmp_path / "S2_20230610.tif", vals, scl=scl)
    assert local_files.stack_from_files([f], aoi, SUMMER).input_offset == -1000


def test_ambiguous_distribution_is_refused(aoi, tmp_path, rng):
    vals = _values(rng, aoi.grid.shape, SHIFTED)
    vals["B03"][rng.random(vals["B03"].shape) < 0.005] = 500  # ~0.17 % of pooled B02-B04 values below 1000
    f = _write(aoi, tmp_path / "S2_20230610.tif", vals)
    with pytest.raises(PipelineError, match="cannot tell"):
        local_files.stack_from_files([f], aoi, SUMMER)


# --------------------------------------------------------------------------- M4: metadata vs values
@pytest.mark.parametrize("tags,shift", [
    ({"BOA_ADD_OFFSET": "-1000"}, VEG),          # double offset: harmonized data still tagged -1000
    ({"PROCESSING_BASELINE": "03.01"}, SHIFTED),  # tag says no offset, values carry it
])
def test_metadata_contradicting_values_is_refused(aoi, tmp_path, rng, tags, shift):
    f = _write(aoi, tmp_path / "S2_20230610.tif", _values(rng, aoi.grid.shape, shift), tags=tags)
    with pytest.raises(PipelineError, match="contradicts the values"):
        local_files.stack_from_files([f], aoi, SUMMER)


def test_known_offset_is_checked_against_values(aoi, tmp_path, rng):
    ok = _write(aoi, tmp_path / "S2_20230610.tif", _values(rng, aoi.grid.shape, VEG))
    assert local_files.stack_from_files([ok], aoi, SUMMER, known_offset=0).input_offset == 0
    bad = _write(aoi, tmp_path / "S2_20230620.tif", _values(rng, aoi.grid.shape, SHIFTED))
    with pytest.raises(PipelineError, match="contradicts the values"):
        local_files.stack_from_files([bad], aoi, parse_period("2023-06-15/2023-08-31"), known_offset=0)


@pytest.mark.parametrize("value", ["abc", "n/a", "-1000 DN"])
def test_non_numeric_offset_tag_is_a_one_line_error(aoi, tmp_path, rng, value):
    f = _write(aoi, tmp_path / "S2_20230610.tif", _values(rng, aoi.grid.shape, SHIFTED), tags={"BOA_ADD_OFFSET": value})
    with pytest.raises(PipelineError, match="is not a number"):
        local_files.stack_from_files([f], aoi, SUMMER)


# --------------------------------------------------------------------------- M3: per-file agreement
def test_files_disagreeing_by_values_are_refused(aoi, tmp_path, rng):
    a = _write(aoi, tmp_path / "S2_20230610.tif", _values(rng, aoi.grid.shape, SHIFTED))
    b = _write(aoi, tmp_path / "S2_20230620.tif", _values(rng, aoi.grid.shape, VEG))
    with pytest.raises(PipelineError, match="mixes reflectance scalings"):
        local_files.stack_from_files([a, b], aoi, SUMMER)


def test_files_disagreeing_by_metadata_are_refused(aoi, tmp_path, rng):
    a = _write(aoi, tmp_path / "S2_20230610.tif", _values(rng, aoi.grid.shape, SHIFTED), tags={"BOA_ADD_OFFSET": "-1000"})
    b = _write(aoi, tmp_path / "S2_20230620.tif", _values(rng, aoi.grid.shape, VEG), tags={"PROCESSING_BASELINE": "03.00"})
    with pytest.raises(PipelineError, match="mixes reflectance scalings"):
        local_files.stack_from_files([a, b], aoi, SUMMER)


def test_mostly_cloudy_file_takes_the_period_offset(aoi, tmp_path, rng):
    clear = _write(aoi, tmp_path / "S2_20230610.tif", _values(rng, aoi.grid.shape, SHIFTED))
    scl = np.full(aoi.grid.shape, 9)
    scl[:3, :3] = 4  # a handful of clear pixels: too few to decide alone
    cloudy = _write(aoi, tmp_path / "S2_20230620.tif", _values(rng, aoi.grid.shape, SHIFTED), scl=scl)
    assert local_files.inspect_file(cloudy[1]).decided is None
    assert local_files.stack_from_files([clear, cloudy], aoi, SUMMER).input_offset == -1000


def test_cli_refuses_different_scaling_before_and_after(scenario, caplog):
    sc = scenario()
    for path in sc.inputs.glob("S2_2024*.tif"):  # after-period files: raw DN with the +1000 offset, tagged
        with rasterio.open(path, "r+") as dst:
            for i in range(1, 7):
                dst.write(dst.read(i) + 1000, i)
            dst.update_tags(BOA_ADD_OFFSET="-1000")
    assert sc.cli(SUMMER_23, SUMMER_24, "--run-id", "mixed") == 2
    assert "different reflectance scaling" in caplog.text
    assert not (sc.results / "mixed").exists()


# --------------------------------------------------------------------------- M2: dtypes, plausibility
def test_float_reflectance_is_converted_to_dn(aoi, tmp_path, rng):
    dn = _values(rng, aoi.grid.shape, VEG)
    refl = {b: (v / 10000.0).astype("float32") for b, v in dn.items()}
    refl["B04"][0, 0] = np.nan  # NaN is no data
    f = _write(aoi, tmp_path / "S2_20230610.tif", refl, dtype="float32")
    stack = local_files.stack_from_files([f], aoi, SUMMER)
    assert stack.input_offset == 0
    np.testing.assert_array_equal(stack.bands["B08"][0], dn["B08"])
    assert stack.bands["B04"][0, 0, 0] == config.S2_DN_NODATA


def test_float_dn_values_are_refused(aoi, tmp_path, rng):
    as_float = {b: v.astype("float32") for b, v in _values(rng, aoi.grid.shape, VEG).items()}
    f = _write(aoi, tmp_path / "S2_20230610.tif", as_float, dtype="float32")
    with pytest.raises(PipelineError, match="not reflectance 0..1"):
        local_files.stack_from_files([f], aoi, SUMMER)


def test_float_reflectance_with_offset_tag_is_refused(aoi, tmp_path, rng):
    refl = {b: (v / 10000.0).astype("float32") for b, v in _values(rng, aoi.grid.shape, VEG).items()}
    f = _write(aoi, tmp_path / "S2_20230610.tif", refl, dtype="float32", tags={"BOA_ADD_OFFSET": "-1000"})
    with pytest.raises(PipelineError, match="float reflectance cannot carry"):
        local_files.stack_from_files([f], aoi, SUMMER)


@pytest.mark.parametrize("case", ["all_x0.01", "nir_x10"])
def test_implausible_scaling_is_refused(aoi, tmp_path, rng, case):
    vals = _values(rng, aoi.grid.shape, VEG)
    if case == "all_x0.01":  # e.g. reflectance in percent stored as integers
        vals = {b: np.maximum(v // 100, 1) for b, v in vals.items()}
    else:  # NIR far too bright while the visible bands look normal
        vals["B08"] = vals["B08"] * 10
    f = _write(aoi, tmp_path / "S2_20230610.tif", vals, dtype="int16")
    with pytest.raises(PipelineError, match="median B08 of clear vegetation and bare land"):
        local_files.stack_from_files([f], aoi, SUMMER)


# --------------------------------------------------------------------------- no data
def test_nodata_minus_32768_and_zero(aoi, tmp_path, rng):
    vals = _values(rng, aoi.grid.shape, VEG)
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
    vals = _values(rng, aoi.grid.shape, SHIFTED)
    vals["B08"][0, 0] = 0
    f = _write(aoi, tmp_path / "S2_20230610.tif", vals, nodata=-32768, dtype="int16", tags={"BOA_ADD_OFFSET": "-1000"})
    stack = local_files.stack_from_files([f], aoi, SUMMER)
    assert stack.bands["B08"][0, 0, 0] == config.S2_DN_NODATA  # not -1000
