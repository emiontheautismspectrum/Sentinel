"""Local GeoTIFF inputs: value types, offset evidence (tags, clear water), --local-offset,
dropped files, plausibility, no data."""

import json

import numpy as np
import pytest
import rasterio

from pipeline import config, run
from pipeline.aoi import load_aoi
from pipeline.errors import PipelineError
from pipeline.period import parse_period
from pipeline.sources import local_files

from helpers import SUMMER_23, SUMMER_24, write_scene

SUMMER = parse_period(SUMMER_23)
VEG, SHIFTED = 0, 1000  # harmonized DN / raw DN of processing baseline >= 04.00 (+1000)


@pytest.fixture
def aoi(tmp_path):
    p = tmp_path / "aoi.geojson"
    lon, lat, d = 69.90, 41.60, 0.01
    p.write_text(json.dumps({"type": "Polygon", "coordinates": [[[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]]}))
    return load_aoi(p)


POND = (slice(0, 24), slice(0, 24))  # 24 x 24 px of clear water (SCL 6): the dark target


def _values(rng, shape, shift, water=True):
    """Realistic DN (+shift): visible 300..900, NIR 2300..2900, SWIR 1300..1900; a dark pond."""
    base = {"B02": 300, "B03": 300, "B04": 300, "B08": 2300, "B11": 1300, "B12": 1300}
    vals = {b: rng.integers(v, v + 600, shape) for b, v in base.items()}
    if water:
        for b, v in {"B02": 400, "B03": 450, "B04": 300, "B08": 150, "B11": 90, "B12": 60}.items():
            vals[b][POND] = v
    return {b: v + shift for b, v in vals.items()}


def _scl(shape, water=True):
    scl = np.full(shape, 4)
    if water:
        scl[POND] = 6
    return scl


def _write(aoi, path, values, scl=None, water=True, **kw):
    g = aoi.grid
    scl = _scl(g.shape, water) if scl is None else scl
    write_scene(path, g.transform, f"EPSG:{g.epsg}", g.shape, values, scl, **kw)
    return (local_files.date_from_name(path.name), path)


def _file(aoi, tmp_path, rng, name, shift, water=True, **kw):
    return _write(aoi, tmp_path / name, _values(rng, aoi.grid.shape, shift, water), water=water, **kw)


# --------------------------------------------------------------------------- auto: tags confirmed by values
@pytest.mark.parametrize("tags,shift,expected", [
    ({"BOA_ADD_OFFSET": "-1000"}, SHIFTED, -1000),
    ({"BOA_ADD_OFFSET_B02": "-1000"}, SHIFTED, -1000),
    ({"PROCESSING_BASELINE": "05.10"}, SHIFTED, -1000),
    ({"PROCESSING_BASELINE": "03.01"}, VEG, 0),
    ({"BOA_ADD_OFFSET": "0"}, VEG, 0),
])
def test_offset_from_tags(aoi, tmp_path, rng, tags, shift, expected):
    vals = _values(rng, aoi.grid.shape, shift, water=False)
    f = _write(aoi, tmp_path / "S2_20230610.tif", vals, water=False, tags=tags)
    stack = local_files.stack_from_files([f], aoi, SUMMER)
    assert stack.input_offset == expected
    np.testing.assert_array_equal(stack.bands["B04"][0], vals["B04"] + expected)  # harmonized on read


def test_offset_from_gdal_scale_offset(aoi, tmp_path, rng):
    _, path = f = _file(aoi, tmp_path, rng, "S2_20230610.tif", SHIFTED, water=False)
    with rasterio.open(path, "r+") as dst:
        dst.scales = [1e-4] * 6 + [1.0]
        dst.offsets = [-0.1] * 6 + [0.0]  # reflectance = DN * 1e-4 - 0.1  ->  DN offset -1000
    assert local_files.stack_from_files([f], aoi, SUMMER).input_offset == -1000


# --------------------------------------------------------------------------- auto: untagged files need a dark target
@pytest.mark.parametrize("shift,expected", [(SHIFTED, -1000), (VEG, 0)])
def test_untagged_files_are_decided_by_clear_water(aoi, tmp_path, rng, shift, expected):
    files = [_file(aoi, tmp_path, rng, f"S2_202306{10 + k}.tif", shift) for k in range(2)]
    assert local_files.stack_from_files(files, aoi, SUMMER).input_offset == expected


@pytest.mark.parametrize("shift", [SHIFTED, VEG])
def test_untagged_file_without_water_is_refused(aoi, tmp_path, rng, shift):
    f = _file(aoi, tmp_path, rng, "S2_20230610.tif", shift, water=False)
    with pytest.raises(PipelineError, match="no clear water.*--local-offset"):
        local_files.stack_from_files([f], aoi, SUMMER)


def test_cloudy_water_is_no_dark_target(aoi, tmp_path, rng):
    scl = _scl(aoi.grid.shape)
    scl[POND] = 9  # the pond is under cloud
    f = _write(aoi, tmp_path / "S2_20230610.tif", _values(rng, aoi.grid.shape, VEG), scl=scl)
    with pytest.raises(PipelineError, match="no clear water"):
        local_files.stack_from_files([f], aoi, SUMMER)


# --------------------------------------------------------------------------- auto: contradictions
@pytest.mark.parametrize("tags,shift,water,match", [
    ({"BOA_ADD_OFFSET": "-1000"}, VEG, False, "below DN 1000"),          # double offset, visible values
    ({"BOA_ADD_OFFSET": "-1000"}, VEG, True, "clear water is dark"),      # double offset, dark target
    ({"PROCESSING_BASELINE": "03.01"}, SHIFTED, True, "clear water is bright"),  # tag 0, values offset
])
def test_tag_contradicting_values_is_refused(aoi, tmp_path, rng, tags, shift, water, match):
    f = _file(aoi, tmp_path, rng, "S2_20230610.tif", shift, water=water, tags=tags)
    with pytest.raises(PipelineError, match=match):
        local_files.stack_from_files([f], aoi, SUMMER)


@pytest.mark.parametrize("value", ["abc", "n/a", "-1000 DN"])
def test_non_numeric_offset_tag_is_a_one_line_error(aoi, tmp_path, rng, value):
    f = _file(aoi, tmp_path, rng, "S2_20230610.tif", SHIFTED, tags={"BOA_ADD_OFFSET": value})
    with pytest.raises(PipelineError, match="is not a number"):
        local_files.stack_from_files([f], aoi, SUMMER)


def test_files_disagreeing_within_a_period_are_refused(aoi, tmp_path, rng):
    a = _file(aoi, tmp_path, rng, "S2_20230610.tif", SHIFTED)
    b = _file(aoi, tmp_path, rng, "S2_20230620.tif", VEG)
    with pytest.raises(PipelineError, match="mixes reflectance scalings"):
        local_files.stack_from_files([a, b], aoi, SUMMER)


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


# --------------------------------------------------------------------------- dropped files
def test_untagged_file_with_too_few_clear_values_is_dropped_not_inherited(aoi, tmp_path, rng):
    clear = _file(aoi, tmp_path, rng, "S2_20230610.tif", SHIFTED)
    scl = np.full(aoi.grid.shape, 9)
    scl[30:40, 30:40] = 4  # a few clear pixels, no water
    few = _write(aoi, tmp_path / "S2_20230620.tif", _values(rng, aoi.grid.shape, VEG, water=False), scl=scl)
    stack = local_files.stack_from_files([clear, few], aoi, SUMMER)
    assert stack.input_offset == -1000 and len(stack.dates) == 1
    assert any("S2_20230620.tif" in w and "dropped" in w for w in stack.warnings)


def test_unconfirmed_minus_1000_tag_with_few_values_is_dropped(aoi, tmp_path, rng):
    clear = _file(aoi, tmp_path, rng, "S2_20230610.tif", SHIFTED)
    scl = np.full(aoi.grid.shape, 9)
    scl[30:40, 30:40] = 4
    few = _write(aoi, tmp_path / "S2_20230620.tif", _values(rng, aoi.grid.shape, SHIFTED, water=False), scl=scl,
                 tags={"BOA_ADD_OFFSET": "-1000"})
    stack = local_files.stack_from_files([clear, few], aoi, SUMMER)
    assert len(stack.dates) == 1 and any("S2_20230620.tif" in w for w in stack.warnings)


@pytest.mark.parametrize("dtype", ["uint16", "float32"])
def test_fully_cloudy_file_is_dropped_unless_it_is_the_only_one(aoi, tmp_path, rng, dtype):
    def vals(shift):
        v = _values(rng, aoi.grid.shape, shift)
        return {b: (x / 1e4).astype("float32") for b, x in v.items()} if dtype == "float32" else v

    good = _write(aoi, tmp_path / "S2_20230610.tif", vals(VEG), dtype=dtype)
    cloudy = _write(aoi, tmp_path / "S2_20230620.tif", vals(VEG), scl=np.full(aoi.grid.shape, 9), dtype=dtype)
    stack = local_files.stack_from_files([good, cloudy], aoi, SUMMER)
    assert len(stack.dates) == 1 and any("fully cloudy" in w for w in stack.warnings)
    with pytest.raises(PipelineError, match="no usable file.*--local-offset"):
        local_files.stack_from_files([cloudy], aoi, SUMMER)


def test_dropped_files_reach_result_json(scenario):
    sc = scenario()
    cloudy = sc.inputs / "S2_20240705.tif"  # one more after-period scene, fully cloudy
    with rasterio.open(next(sc.inputs.glob("S2_2024*.tif"))) as src:
        profile, data = src.profile, src.read()
        descriptions = src.descriptions
    data[6] = 9
    with rasterio.open(cloudy, "w", **profile) as dst:
        dst.write(data)
        for i, d in enumerate(descriptions, start=1):
            dst.set_band_description(i, d)
    assert sc.cli(SUMMER_23, SUMMER_24, "--run-id", "drop") == 0
    warnings = json.loads((sc.results / "drop" / "result.json").read_text())["warnings"]
    assert any("S2_20240705.tif" in w and "fully cloudy" in w for w in warnings)


# --------------------------------------------------------------------------- --local-offset 0 / -1000
@pytest.mark.parametrize("value", [0, -1000])
def test_explicit_offset_is_applied_to_every_file(aoi, tmp_path, rng, value):
    shift = -value
    files = [_file(aoi, tmp_path, rng, f"S2_202306{10 + k}.tif", shift, water=False) for k in range(2)]
    vals = _values(np.random.default_rng(0), aoi.grid.shape, shift, water=False)
    f3 = _write(aoi, tmp_path / "S2_20230630.tif", vals, water=False)
    stack = local_files.stack_from_files(files + [f3], aoi, SUMMER, local_offset=value)
    assert stack.input_offset == value and stack.warnings == []
    np.testing.assert_array_equal(stack.bands["B08"][2], vals["B08"] + value)


@pytest.mark.parametrize("value,shift,water,tags,needle", [
    (0, SHIFTED, True, None, "clear water in B12 says -1000"),
    (-1000, VEG, False, None, "below DN 1000"),
    (-1000, VEG, True, None, "clear water in B12 says 0"),
    (0, SHIFTED, True, {"BOA_ADD_OFFSET": "-1000"}, "metadata says -1000"),
])
def test_explicit_offset_only_warns_on_disagreement(aoi, tmp_path, rng, value, shift, water, tags, needle):
    f = _file(aoi, tmp_path, rng, "S2_20230610.tif", shift, water=water, tags=tags)
    stack = local_files.stack_from_files([f], aoi, SUMMER, local_offset=value)
    assert stack.input_offset == value
    assert len(stack.warnings) == 1 and needle in stack.warnings[0] and "1 of 1" in stack.warnings[0]


def test_explicit_offset_keeps_partly_cloudy_int_files(aoi, tmp_path, rng):
    scl = np.full(aoi.grid.shape, 9)
    scl[30:40, 30:40] = 4
    few = _write(aoi, tmp_path / "S2_20230620.tif", _values(rng, aoi.grid.shape, VEG, water=False), scl=scl)
    stack = local_files.stack_from_files([few], aoi, SUMMER, local_offset=0)
    assert len(stack.dates) == 1 and stack.warnings == []


def test_cli_local_offset_option(scenario):
    args = run.parse_args(["--aoi", "x", "--before", SUMMER_23, "--after", SUMMER_24, "--local-offset", "-1000"])
    assert args.local_offset == "-1000" and local_files.parse_local_offset(args.local_offset) == -1000
    assert run.parse_args(["--aoi", "x", "--before", SUMMER_23, "--after", SUMMER_24]).local_offset == "auto"
    with pytest.raises(SystemExit):
        run.parse_args(["--aoi", "x", "--before", SUMMER_23, "--after", SUMMER_24, "--local-offset", "-999"])
    sc = scenario()
    assert sc.cli(SUMMER_23, SUMMER_24, "--run-id", "explicit", "--local-offset", "0", "--evaluate") == 0


# --------------------------------------------------------------------------- CDSE (known offset 0)
def test_known_offset_is_checked_against_clear_water(aoi, tmp_path, rng):
    ok = _file(aoi, tmp_path, rng, "S2_20230610.tif", VEG)
    assert local_files.stack_from_files([ok], aoi, SUMMER, known_offset=0).input_offset == 0
    bad = _file(aoi, tmp_path, rng, "S2_20230620.tif", SHIFTED)
    with pytest.raises(PipelineError, match="contradicts the backend's offset"):
        local_files.stack_from_files([bad], aoi, parse_period("2023-06-15/2023-08-31"), known_offset=0)


# --------------------------------------------------------------------------- value types, plausibility
def test_float_reflectance_is_converted_to_dn(aoi, tmp_path, rng):
    dn = _values(rng, aoi.grid.shape, VEG)
    refl = {b: (v / 10000.0).astype("float32") for b, v in dn.items()}
    refl["B04"][-1, -1] = np.nan  # NaN is no data
    f = _write(aoi, tmp_path / "S2_20230610.tif", refl, dtype="float32")
    stack = local_files.stack_from_files([f], aoi, SUMMER)
    assert stack.input_offset == 0
    np.testing.assert_array_equal(stack.bands["B08"][0], dn["B08"])
    assert stack.bands["B04"][0, -1, -1] == config.S2_DN_NODATA


def test_float_raw_dn_over_10000_with_tag_is_harmonized(aoi, tmp_path, rng):
    raw = _values(rng, aoi.grid.shape, SHIFTED)
    refl = {b: (v / 10000.0).astype("float32") for b, v in raw.items()}  # raw DN / 10000, offset still in
    f = _write(aoi, tmp_path / "S2_20230610.tif", refl, dtype="float32", tags={"BOA_ADD_OFFSET": "-1000"})
    stack = local_files.stack_from_files([f], aoi, SUMMER)
    assert stack.input_offset == -1000
    np.testing.assert_array_equal(stack.bands["B08"][0], raw["B08"] - 1000)


@pytest.mark.parametrize("divide", [1.0, 1e8])  # DN stored as float / reflectance divided twice
def test_float_values_that_are_not_reflectance_are_refused(aoi, tmp_path, rng, divide):
    vals = {b: (v / divide).astype("float32") for b, v in _values(rng, aoi.grid.shape, VEG).items()}
    f = _write(aoi, tmp_path / "S2_20230610.tif", vals, dtype="float32")
    with pytest.raises(PipelineError, match="not reflectance 0..1"):
        local_files.stack_from_files([f], aoi, SUMMER)


@pytest.mark.parametrize("case", ["all_x0.01", "nir_x10"])
def test_implausible_scaling_is_refused(aoi, tmp_path, rng, case):
    vals = _values(rng, aoi.grid.shape, VEG)
    if case == "all_x0.01":  # e.g. reflectance in percent stored as integers
        vals = {b: np.maximum(v // 100, 1) for b, v in vals.items()}
    else:  # NIR far too bright while the visible bands look normal
        vals["B08"] = vals["B08"] * 10
    f = _write(aoi, tmp_path / "S2_20230610.tif", vals, dtype="int16")
    with pytest.raises(PipelineError, match="S2_20230610.tif: median B08"):
        local_files.stack_from_files([f], aoi, SUMMER, local_offset=0)


# --------------------------------------------------------------------------- no data
def test_nodata_minus_32768_and_zero(aoi, tmp_path, rng):
    vals = _values(rng, aoi.grid.shape, VEG)
    vals["B04"][-1, 0] = -32768
    vals["B04"][-1, 1] = 0
    # declared nodata -32768 (CDSE style): -32768 is no data, 0 is a valid value
    f1 = _write(aoi, tmp_path / "S2_20230610.tif", vals, nodata=-32768, dtype="int16")
    s1 = local_files.stack_from_files([f1], aoi, SUMMER)
    assert s1.bands["B04"][0, -1, 0] == config.S2_DN_NODATA and s1.bands["B04"][0, -1, 1] == 0
    # no declared nodata (raw ESA style): both -32768 and 0 are no data
    f2 = _write(aoi, tmp_path / "S2_20230620.tif", vals, dtype="int16")
    s2 = local_files.stack_from_files([f2], aoi, SUMMER, local_offset=0)
    assert s2.bands["B04"][0, -1, 0] == config.S2_DN_NODATA and s2.bands["B04"][0, -1, 1] == config.S2_DN_NODATA


def test_offset_files_treat_raw_zero_as_nodata(aoi, tmp_path, rng):
    vals = _values(rng, aoi.grid.shape, SHIFTED)
    vals["B08"][-1, 0] = 0
    f = _write(aoi, tmp_path / "S2_20230610.tif", vals, nodata=-32768, dtype="int16", tags={"BOA_ADD_OFFSET": "-1000"})
    stack = local_files.stack_from_files([f], aoi, SUMMER)
    assert stack.bands["B08"][0, -1, 0] == config.S2_DN_NODATA  # not -1000


def test_mostly_cloudy_scene_is_not_judged_for_plausibility(aoi, tmp_path, rng):
    """Real case (Zaamin, 2021-07-05): ~0.3 % "not vegetated" pixels that are cloud
    edges, median B08 8532. Such scenes are skipped, clear ones are still judged."""
    h, w = aoi.grid.shape
    vals = _values(rng, aoi.grid.shape, VEG)
    scl = np.full((h, w), 9)
    scl[POND] = 6
    scl[-3:, -3:] = 5  # 9 cloud-edge pixels labelled "not vegetated"
    for b in vals:
        vals[b][-3:, -3:] = 9000
    scl[40:48, 40:52] = 5  # plus ~100 more bright cloud-edge pixels, still < 10 % of the file
    for b in vals:
        vals[b][40:48, 40:52] = 9500
    f = _write(aoi, tmp_path / "S2_20230610.tif", vals, scl=scl)
    stack = local_files.stack_from_files([f], aoi, SUMMER, local_offset=0)  # not refused
    assert len(stack.dates) == 1
    assert local_files.check_plausible({b: stack.bands[b][0] for b in stack.bands}, stack.scl[0], "x") is None
