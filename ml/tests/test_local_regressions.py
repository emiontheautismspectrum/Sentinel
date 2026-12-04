"""Regression tests from the adversarial review of local inputs (reviewer's
test_adversarial.py and test_reason.py, 2026-12-04).

Each reviewer repro asserted the faulty behaviour; here the same scenario asserts
the fixed behaviour. The repro number is in every test name.
"""

import json

import numpy as np
import pytest
import rasterio

from pipeline import config
from pipeline.aoi import load_aoi
from pipeline.errors import PipelineError
from pipeline.period import parse_period
from pipeline.processing.cloud_mask import valid_observations
from pipeline.processing.composite import median_composite
from pipeline.processing.indices import ndvi
from pipeline.sources import local_files

from helpers import SUMMER_23, SUMMER_24, write_scene

S23, S24 = parse_period(SUMMER_23), parse_period(SUMMER_24)


@pytest.fixture
def rng():
    return np.random.default_rng(7)


@pytest.fixture
def aoi(tmp_path):
    p = tmp_path / "aoi.geojson"
    lon, lat, d = 69.90, 41.60, 0.02
    p.write_text(json.dumps({"type": "Polygon", "coordinates": [[[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]]}))
    return load_aoi(p)


def W(aoi, path, values, scl, **kw):
    g = aoi.grid
    write_scene(path, g.transform, f"EPSG:{g.epsg}", g.shape, values, scl, **kw)
    return (local_files.date_from_name(path.name), path)


def veg(rng, shape, shift=0):
    base = {"B02": 300, "B03": 400, "B04": 300, "B08": 3000, "B11": 1300, "B12": 700}
    return {b: rng.integers(v, v + 300, shape) + shift for b, v in base.items()}


def bright(rng, shape):
    return {"B02": rng.integers(1100, 1600, shape), "B03": rng.integers(1400, 2000, shape),
            "B04": rng.integers(1800, 2600, shape), "B08": rng.integers(2500, 3300, shape),
            "B11": rng.integers(3500, 4200, shape), "B12": rng.integers(3000, 3600, shape)}


def with_pond(values, scl, shift=0):
    """Add 30 x 30 px of clear water in the bottom-left corner (the dark target)."""
    pond = (slice(-30, None), slice(0, 30))
    for b, v in {"B02": 400, "B03": 450, "B04": 300, "B08": 150, "B11": 90, "B12": 60}.items():
        values[b][pond] = v + shift
    scl = np.array(scl, copy=True)
    scl[pond] = 6
    return values, scl


def ndvi_of(stack):
    comp = median_composite(stack, valid_observations(stack))
    return ndvi(comp.bands)


# ---------------------------------------------------------------- 1. inherited offset
@pytest.mark.parametrize("a_kind", ["int16_cdse", "float"])
def test_repro1_undecided_raw_file_is_dropped_not_given_offset_0(aoi, tmp_path, rng, a_kind):
    h, w = aoi.grid.shape
    region = np.zeros((h, w), bool)
    region[10:70, w - 70: w - 10] = True  # 60x60 px = 36 ha, clear only in file B
    before = W(aoi, tmp_path / "S2_20230610.tif", *with_pond(veg(rng, (h, w)), np.full((h, w), 4)))
    va, scl_a = with_pond(veg(rng, (h, w)), np.where(region, 9, 4))
    if a_kind == "float":
        a = W(aoi, tmp_path / "S2_20240610.tif", {b: v / 1e4 for b, v in va.items()}, scl_a, dtype="float32")
    else:
        a = W(aoi, tmp_path / "S2_20240610.tif", va, scl_a, dtype="int16", nodata=-32768)
    # raw ESA L2A (+1000), tags lost, clear only over `region`: too few values to decide
    b = W(aoi, tmp_path / "S2_20240620.tif", veg(rng, (h, w), shift=1000), np.where(region, 4, 9))
    sb = local_files.stack_from_files([before], aoi, S23)
    sa = local_files.stack_from_files([a, b], aoi, S24)
    assert sb.input_offset == sa.input_offset == 0
    assert len(sa.dates) == 1 and any("S2_20240620.tif" in w and "dropped" in w for w in sa.warnings)
    d = ndvi_of(sa) - ndvi_of(sb)
    assert not np.any(d[region] <= config.DNDVI_THRESHOLD)  # no false loss over the unchanged forest


# ---------------------------------------------------------------- 2. bright bare, untagged
def test_repro2_bright_bare_untagged_scene_needs_explicit_offset(aoi, tmp_path, rng):
    h, w = aoi.grid.shape
    scl = np.full((h, w), 5)
    scl[:20, :20] = 4  # sparse vegetation on bright soil
    vb, va = bright(rng, (h, w)), bright(rng, (h, w))
    for v, nir, red in ((vb, 3000, 1200), (va, 2250, 1300)):  # true dNDVI -0.16: degradation, not loss
        v["B02"][:20, :20], v["B03"][:20, :20] = 1000, 1100
        v["B04"][:20, :20], v["B08"][:20, :20] = red, nir
    fb = W(aoi, tmp_path / "S2_20230610.tif", vb, scl)
    fa = W(aoi, tmp_path / "S2_20240610.tif", va, scl)
    with pytest.raises(PipelineError, match="no clear water.*--local-offset"):
        local_files.stack_from_files([fb], aoi, S23)  # never decided -1000 from "nothing below 1000"
    sb = local_files.stack_from_files([fb], aoi, S23, local_offset=0)
    sa = local_files.stack_from_files([fa], aoi, S24, local_offset=0)
    d = ndvi_of(sa) - ndvi_of(sb)
    true_d = (2250 - 1300) / (2250 + 1300) - (3000 - 1200) / (3000 + 1200)
    assert np.nanmedian(d[:20, :20]) == pytest.approx(true_d, abs=0.005)
    assert np.nanmedian(d[:20, :20]) > config.DNDVI_THRESHOLD


# ---------------------------------------------------------------- 3. double offset with ambiguous values
def test_repro3_minus_1000_tag_needs_positive_agreement(aoi, tmp_path, rng):
    h, w = aoi.grid.shape
    v = bright(rng, (h, w))  # harmonized (no offset) semi-arid scene ...
    dark = rng.random((h, w)) < 0.012  # ... with ~0.4 % of pooled visible values below 1000
    v["B02"][dark] = 900
    f = W(aoi, tmp_path / "S2_20230610.tif", v, np.full((h, w), 5), tags={"BOA_ADD_OFFSET": "-1000"})
    info = local_files.inspect_file(f[1])
    assert config.OFFSET_MAX_SHARE_BELOW < info.share_below < 0.01
    with pytest.raises(PipelineError, match="contradicts the values"):
        local_files.stack_from_files([f], aoi, S23)
    forced = local_files.stack_from_files([f], aoi, S23, local_offset=-1000)  # explicit: applied, warned
    assert forced.input_offset == -1000 and "below DN 1000" in forced.warnings[0]


# ---------------------------------------------------------------- 4. cloudy file kills the period
@pytest.mark.parametrize("dtype", ["float32", "uint16"])
def test_repro4_fully_cloudy_file_is_dropped(aoi, tmp_path, rng, dtype):
    h, w = aoi.grid.shape
    scale = 1e4 if dtype == "float32" else 1

    def vals(values):
        return {b: v / scale for b, v in values.items()}

    gv, gscl = with_pond(veg(rng, (h, w)), np.full((h, w), 4))
    good = W(aoi, tmp_path / "S2_20230610.tif", vals(gv), gscl, dtype=dtype)
    cloudy = W(aoi, tmp_path / "S2_20230620.tif", vals(veg(rng, (h, w))), np.full((h, w), 9), dtype=dtype)
    stack = local_files.stack_from_files([good, cloudy], aoi, S23)
    assert stack.input_offset == 0 and len(stack.dates) == 1
    assert any("S2_20230620.tif" in w and "fully cloudy" in w for w in stack.warnings)
    with pytest.raises(PipelineError, match="no usable file"):
        local_files.stack_from_files([cloudy], aoi, S23)


# ---------------------------------------------------------------- 5. float with +0.1 bias, few clear px
def test_repro5_float_with_uncorrected_offset_and_few_clear_pixels(aoi, tmp_path, rng):
    h, w = aoi.grid.shape
    scl = np.full((h, w), 9)
    scl[:60, :60] = 4  # 675 clear B02-B04 values in the decimated read: too few to decide
    raw = veg(rng, (h, w), shift=1000)
    f = W(aoi, tmp_path / "S2_20230610.tif", {b: v / 1e4 for b, v in raw.items()}, scl, dtype="float32")
    with pytest.raises(PipelineError, match="no usable file.*--local-offset"):
        local_files.stack_from_files([f], aoi, S23)  # no longer accepted with the +0.1 bias
    s = local_files.stack_from_files([f], aoi, S23, local_offset=-1000)
    assert s.input_offset == -1000 and np.median(s.bands["B04"][0][:60, :60]) < 1000


# ---------------------------------------------------------------- 6. plausibility window vs offset errors
@pytest.mark.parametrize("shift", [-1000, +1000])
def test_repro6a_b08_window_cannot_see_offset_errors_documented(shift):
    """Documented limitation (README, config): the B08 window catches gross scaling
    errors only; a +-1000 offset error stays inside it. Offset errors are handled by
    the tag/dark-target rules and --local-offset instead."""
    lo, hi = config.PLAUSIBLE_B08_MEDIAN_DN
    for b08 in (1600, 2500, 3500, 4500, 6000):
        assert lo <= b08 + shift <= hi


def test_repro6b_one_bad_file_is_not_hidden_by_pooling(aoi, tmp_path, rng):
    h, w = aoi.grid.shape
    files = [W(aoi, tmp_path / f"S2_202306{10 + k}.tif", veg(rng, (h, w)), np.full((h, w), 4)) for k in range(3)]
    pct = {b: np.maximum(v // 100, 1) for b, v in veg(rng, (h, w)).items()}  # reflectance in percent
    files.append(W(aoi, tmp_path / "S2_20230620.tif", pct, np.full((h, w), 4)))
    with pytest.raises(PipelineError, match="S2_20230620.tif: median B08"):
        local_files.stack_from_files(files, aoi, S23, local_offset=0)


# ---------------------------------------------------------------- 7. float detection range
def test_repro7_tiny_float_values_are_refused_at_inspection(aoi, tmp_path, rng):
    h, w = aoi.grid.shape
    tiny = {b: v / 1e8 for b, v in veg(rng, (h, w)).items()}  # reflectance divided by 10000 twice
    f = W(aoi, tmp_path / "S2_20230610.tif", tiny, np.full((h, w), 4), dtype="float32")
    with pytest.raises(PipelineError, match="not reflectance 0..1"):
        local_files.inspect_file(f[1])


# ---------------------------------------------------------------- 8. before/after offsets differ (+ test_reason)
def test_repro8_correctly_tagged_cross_baseline_pair_is_refused_on_purpose(scenario, caplog):
    """Kept as a deliberate refusal (owner's review M3: before/after must not disagree).

    Each period alone is consistent and harmonized; only the pair is refused, with a
    message that names the two scalings. See README "Known limits".
    """
    sc = scenario()
    for path in sc.inputs.glob("S2_2023*.tif"):
        with rasterio.open(path, "r+") as dst:
            dst.update_tags(PROCESSING_BASELINE="03.01")
    for path in sc.inputs.glob("S2_2024*.tif"):
        with rasterio.open(path, "r+") as dst:
            for i in range(1, 7):
                dst.write(dst.read(i) + 1000, i)
            dst.update_tags(PROCESSING_BASELINE="05.10")
    before = local_files.fetch_scenes(sc.aoi, S23, sc.inputs)
    after = local_files.fetch_scenes(sc.aoi, S24, sc.inputs)
    assert (before.input_offset, after.input_offset) == (0, -1000)  # each period resolved correctly
    assert sc.cli(SUMMER_23, SUMMER_24, "--run-id", "x") == 2
    errors = [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]
    assert len(errors) == 1 and "different reflectance scaling" in errors[0] and "0 vs -1000" in errors[0]
