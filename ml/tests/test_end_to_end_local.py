"""Whole CLI runs on synthetic GeoTIFFs (--source local), no network.

WorldCover and Hansen are replaced by synthetic arrays; everything else is the real code.
"""

import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest
import rasterio
from affine import Affine
from pyproj import Transformer
from shapely.geometry import shape

from pipeline import config, run
from pipeline.aoi import AOI, load_aoi
from pipeline.errors import PipelineError
from pipeline.reference import hansen as hansen_mod
from pipeline.reference import worldcover as worldcover_mod
from pipeline.result import shape_errors


def write_scene(path, transform, crs, shape_, values, scl, nodata=None, tags=None, dtype="uint16"):
    """One synthetic acquisition: 6 spectral bands (scalars or arrays) + SCL."""
    profile = dict(driver="GTiff", width=shape_[1], height=shape_[0], count=7, dtype=dtype, crs=crs, transform=transform)
    if nodata is not None:
        profile["nodata"] = nodata
    with rasterio.open(path, "w", **profile) as dst:
        for i, b in enumerate(config.S2_SPECTRAL_BANDS, start=1):
            dst.write(np.broadcast_to(np.asarray(values[b]), shape_).astype(dtype), i)
            dst.set_band_description(i, b)
        dst.write(scl.astype(dtype), 7)
        dst.set_band_description(7, "SCL")
        if tags:
            dst.update_tags(**tags)


@dataclass
class Scenario:
    aoi_path: Path
    inputs: Path
    aoi: AOI
    forest: np.ndarray
    lossyear: np.ndarray
    results: Path

    def cli(self, before, after, *extra):
        return run.main([
            "--aoi", str(self.aoi_path), "--before", before, "--after", after,
            "--source", "local", "--inputs-dir", str(self.inputs), *extra,
        ])


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    """Factory: synthetic AOI + one 400 m clear-cut between year_before and year_after."""

    def make(year_before=2023, year_after=2024, hansen_year=2024):
        lon, lat, d = 69.90, 41.60, 0.014  # ~1.2 x 1.6 km near Tashkent
        aoi_path = tmp_path / "aoi.geojson"
        aoi_path.write_text(json.dumps({"type": "Feature", "properties": {"name": "synthetic"}, "geometry": {
            "type": "Polygon", "coordinates": [[[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]]}}))
        aoi = load_aoi(aoi_path)
        grid = aoi.grid
        h, w = grid.shape
        # Inputs at 20 m on a slightly larger extent, to exercise reprojection onto the 10 m grid.
        left, bottom, right, top = grid.bounds
        src_transform = Affine(20.0, 0.0, left - 100, 0.0, -20.0, top + 100)
        src_shape = (int((top - bottom + 200) / 20), int((right - left + 200) / 20))
        cut = np.zeros(src_shape, bool)
        cut[20:40, 20:40] = True  # 400 m x 400 m clear-cut = 16 ha
        inputs = tmp_path / "inputs"
        inputs.mkdir(exist_ok=True)
        for k in range(4):
            for year, cleared in ((year_before, False), (year_after, True)):
                day = date(year, 6, 10) + timedelta(days=10 * k)
                scl = np.full(src_shape, 4)
                if k == 0:
                    scl[:5, :] = 9  # some cloud in the first scene
                values = {"B02": 500, "B03": 700, "B04": np.where(cleared & cut, 1500, 400),
                          "B08": np.where(cleared & cut, 2000, 3500), "B11": 1500, "B12": 900}
                write_scene(inputs / f"S2_{day:%Y%m%d}.tif", src_transform, f"EPSG:{grid.epsg}", src_shape, values, scl)

        forest = np.zeros(grid.shape, np.uint8) + 30
        forest[: h * 3 // 4, :] = config.WORLDCOVER_TREE_CLASS
        monkeypatch.setattr(worldcover_mod, "landcover", lambda g, *a, **k: forest)
        lossyear = np.zeros(grid.shape, np.uint8)
        lossyear[: h // 2, : w // 2] = hansen_year - 2000  # Hansen loss in the top-left quarter
        monkeypatch.setattr(
            hansen_mod, "load_hansen",
            lambda g, *a, **k: hansen_mod.HansenLayers(lossyear, np.full(grid.shape, 60, np.uint8), "test", "stub"),
        )
        monkeypatch.setattr(config, "RESULTS_DIR", tmp_path / "results")
        return Scenario(aoi_path, inputs, aoi, forest, lossyear, tmp_path / "results")

    return make


SUMMER_23, SUMMER_24 = "2023-06-01/2023-08-31", "2024-06-01/2024-08-31"


def test_cli_end_to_end_local(scenario):
    sc = scenario()
    assert sc.cli(SUMMER_23, SUMMER_24, "--evaluate", "--run-id", "e2e") == 0
    out = sc.results / "e2e"
    result = json.loads((out / "result.json").read_text())
    assert shape_errors(result) == []
    for name in ("before_rgb.png", "after_rgb.png", "loss_mask.png", "metrics.json", "composite_before_count.tif"):
        assert (out / name).exists(), name
    assert not [p for p in sc.results.iterdir() if p.name.startswith(".")]  # no staging folders left

    # The 400 m x 400 m clear-cut sits at x = left+300..700 m, y = top-300..700 m,
    # i.e. rows/cols 30..69 of the 10 m grid: exactly 16 ha, fully inside AOI and forest.
    grid = sc.aoi.grid
    left, _, _, top = grid.bounds
    assert len(result["polygons"]["features"]) == 1
    assert result["stats"]["loss_area_ha"] == pytest.approx(16.0)
    feat = result["polygons"]["features"][0]
    assert feat["properties"]["area_ha"] == pytest.approx(16.0)
    to_wgs84 = Transformer.from_crs(grid.crs, "EPSG:4326", always_xy=True)
    exp_lon, exp_lat = to_wgs84.transform(left + 500, top - 500)
    c = shape(feat["geometry"]).centroid
    assert c.x == pytest.approx(exp_lon, abs=2e-5) and c.y == pytest.approx(exp_lat, abs=2e-5)  # ~2 m

    # Confusion matrix must match the synthetic layout pixel for pixel.
    cut10 = np.zeros(grid.shape, bool)
    cut10[30:70, 30:70] = True
    domain = (sc.forest == config.WORLDCOVER_TREE_CLASS) & sc.aoi.mask()
    pred, label = cut10 & domain, sc.lossyear > 0
    expected = {
        "tp": int((pred & label & domain).sum()),
        "fp": int((pred & ~label & domain).sum()),
        "fn": int((~pred & label & domain).sum()),
        "tn": int((~pred & ~label & domain).sum()),
    }
    metrics = json.loads((out / "metrics.json").read_text())
    assert metrics["confusion_matrix"] == expected
    assert expected["tp"] > 0 and expected["fp"] > 0 and expected["fn"] > 0
    assert metrics["reference"]["loss_years"] == [2023, 2024]
    assert metrics["reference"]["label_coverage"] == "complete" and metrics["reference"]["warnings"] == []
    assert result["stats"]["forest_area_ha"] == pytest.approx(domain.sum() / 100, abs=0.01)


def test_partly_uncovered_label_window_is_flagged(scenario):
    sc = scenario(year_before=2025, year_after=2026, hansen_year=2025)
    assert sc.cli("2025-06-01/2025-08-31", "2026-06-01/2026-08-31", "--evaluate", "--run-id", "partial") == 0
    m = json.loads((sc.results / "partial" / "metrics.json").read_text())
    assert m["reference"]["loss_years"] == [2025, 2026] and m["reference"]["label_coverage"] == "partial"
    assert m["precision"] is not None and m["confusion_matrix"]["tp"] > 0
    (warning,) = m["reference"]["warnings"]
    assert "labels for 2026 are missing" in warning and "lower bound" in warning and ".." not in warning


def test_label_window_beyond_coverage_computes_no_scores(scenario):
    sc = scenario(year_before=2026, year_after=2027, hansen_year=2025)
    assert sc.cli("2026-06-01/2026-08-31", "2027-06-01/2027-08-31", "--evaluate", "--run-id", "none") == 0
    m = json.loads((sc.results / "none" / "metrics.json").read_text())
    assert m["reference"]["label_coverage"] == "none"
    assert m["confusion_matrix"] is None and m["before_min_area_filter"] is None
    assert all(m[k] is None for k in ("precision", "recall", "f1", "iou"))
    assert m["loss_area_ha"]["pipeline"] == pytest.approx(16.0) and m["loss_area_ha"]["hansen_in_domain"] is None
    assert "not computed" in m["reference"]["warnings"][0]


def test_existing_run_folder_is_refused_and_kept(scenario):
    sc = scenario()
    assert sc.cli(SUMMER_23, SUMMER_24, "--run-id", "keep") == 0
    before = (sc.results / "keep" / "result.json").read_text()
    assert sc.cli(SUMMER_23, SUMMER_24, "--run-id", "keep", "--threshold", "-0.5") == 2
    assert (sc.results / "keep" / "result.json").read_text() == before


def test_failed_overwrite_keeps_previous_results(scenario, monkeypatch):
    sc = scenario()
    assert sc.cli(SUMMER_23, SUMMER_24, "--run-id", "safe") == 0
    previous = (sc.results / "safe" / "result.json").read_text()

    def broken(*a, **k):
        raise PipelineError("simulated failure in the middle of the run")

    monkeypatch.setattr(worldcover_mod, "landcover", broken)
    assert sc.cli(SUMMER_23, SUMMER_24, "--run-id", "safe", "--overwrite") == 2
    assert (sc.results / "safe" / "result.json").read_text() == previous
    assert sorted(p.name for p in sc.results.iterdir()) == ["safe"]  # staging folder cleaned up


def test_successful_overwrite_replaces_results(scenario):
    sc = scenario()
    assert sc.cli(SUMMER_23, SUMMER_24, "--run-id", "redo", "--evaluate") == 0
    assert sc.cli(SUMMER_23, SUMMER_24, "--run-id", "redo", "--overwrite", "--threshold", "-0.3") == 0
    out = sc.results / "redo"
    assert json.loads((out / "result.json").read_text())["model"]["params"]["dndvi_threshold"] == -0.3
    assert not (out / "metrics.json").exists()  # stale metrics from the first run did not survive
    assert sorted(p.name for p in sc.results.iterdir()) == ["redo"]


def test_cli_reports_expected_errors_as_one_line(tmp_path, caplog):
    bad = tmp_path / "bad.geojson"
    bad.write_text("{not json")
    code = run.main(["--aoi", str(bad), "--before", SUMMER_23, "--after", SUMMER_24])
    assert code == 2
    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert len(errors) == 1 and "not valid JSON" in errors[0].getMessage()
    assert errors[0].exc_info is None


@pytest.mark.parametrize("args", [["--run-id", "../escape"], ["--run-id", "a b"], ["--update-docs"]])
def test_cli_rejects_bad_arguments(args):
    with pytest.raises(SystemExit) as exc:
        run.parse_args(["--aoi", "x", "--before", SUMMER_23, "--after", SUMMER_24, *args])
    assert exc.value.code == 2


def test_old_before_period_needs_allow_old_mask_for_evaluation(scenario, caplog):
    sc = scenario(year_before=2019, year_after=2020, hansen_year=2020)
    b, a = "2019-06-01/2019-08-31", "2020-06-01/2020-08-31"
    assert sc.cli(b, a, "--evaluate", "--run-id", "refused") == 2
    assert "--allow-old-mask" in caplog.text and not (sc.results / "refused").exists()

    assert sc.cli(b, a, "--evaluate", "--allow-old-mask", "--run-id", "allowed") == 0
    out = sc.results / "allowed"
    for name in ("result.json", "metrics.json"):
        warnings = json.loads((out / name).read_text())["warnings"]
        assert any("WorldCover 2021" in w and "2019" in w for w in warnings), name

    assert sc.cli(b, a, "--run-id", "no_eval") == 0  # without --evaluate: warning only
    assert any("WorldCover 2021" in w for w in json.loads((sc.results / "no_eval" / "result.json").read_text())["warnings"])
