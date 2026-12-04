"""Whole CLI run on synthetic GeoTIFFs (--source local), no network.

WorldCover and Hansen are replaced by synthetic arrays; everything else is the real code.
"""

import json
from datetime import date, timedelta

import numpy as np
import rasterio
import pytest
from affine import Affine
from pyproj import Transformer
from shapely.geometry import shape

from pipeline import config, run
from pipeline.reference import hansen as hansen_mod
from pipeline.reference import worldcover as worldcover_mod
from pipeline.result import shape_errors


def _write_scene(path, transform, crs, shape, red, nir, scl):
    profile = dict(driver="GTiff", width=shape[1], height=shape[0], count=7, dtype="uint16", crs=crs, transform=transform)
    with rasterio.open(path, "w", **profile) as dst:
        values = {"B02": 500, "B03": 700, "B04": red, "B08": nir, "B11": 1500, "B12": 900}
        for i, b in enumerate(config.S2_SPECTRAL_BANDS, start=1):
            dst.write(np.broadcast_to(np.asarray(values[b], np.uint16), shape), i)
            dst.set_band_description(i, b)
        dst.write(scl.astype(np.uint16), 7)
        dst.set_band_description(7, "SCL")


def test_cli_end_to_end_local(tmp_path, monkeypatch):
    # AOI: ~1.2 x 1.2 km square near Tashkent
    lon, lat, d = 69.90, 41.60, 0.014
    aoi_path = tmp_path / "aoi.geojson"
    aoi_path.write_text(json.dumps({"type": "Feature", "properties": {"name": "synthetic"}, "geometry": {
        "type": "Polygon", "coordinates": [[[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]]}}))

    from pipeline.aoi import load_aoi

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
    inputs.mkdir()
    for k in range(4):
        for year, cleared in ((2023, False), (2024, True)):
            day = date(year, 6, 10) + timedelta(days=10 * k)
            scl = np.full(src_shape, 4)
            if k == 0:
                scl[:5, :] = 9  # some cloud in the first scene
            nir = np.where(cleared & cut, 2000, 3500)
            red = np.where(cleared & cut, 1500, 400)
            _write_scene(inputs / f"S2_{day:%Y%m%d}.tif", src_transform, f"EPSG:{grid.epsg}", src_shape, red, nir, scl)

    forest = np.zeros(grid.shape, np.uint8) + 30
    forest[: h * 3 // 4, :] = config.WORLDCOVER_TREE_CLASS
    monkeypatch.setattr(worldcover_mod, "landcover", lambda g, *a, **k: forest)
    lossyear = np.zeros(grid.shape, np.uint8)
    lossyear[: h // 2, : w // 2] = 24  # Hansen says loss in 2024 in the top-left quarter
    monkeypatch.setattr(
        hansen_mod, "load_hansen",
        lambda g, *a, **k: hansen_mod.HansenLayers(lossyear, np.full(grid.shape, 60, np.uint8), "test", "stub"),
    )
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path / "results")

    code = run.main([
        "--aoi", str(aoi_path), "--before", "2023-06-01/2023-08-31", "--after", "2024-06-01/2024-08-31",
        "--source", "local", "--inputs-dir", str(inputs), "--evaluate", "--run-id", "e2e",
    ])
    assert code == 0
    out = tmp_path / "results" / "e2e"
    result = json.loads((out / "result.json").read_text())
    assert shape_errors(result) == []
    for name in ("before_rgb.png", "after_rgb.png", "loss_mask.png", "metrics.json", "composite_before_count.tif"):
        assert (out / name).exists(), name
    # The 400 m x 400 m clear-cut sits at x = left+300..700 m, y = top-300..700 m,
    # i.e. rows/cols 30..69 of the 10 m grid: exactly 16 ha, fully inside AOI and forest.
    assert len(result["polygons"]["features"]) == 1
    assert result["stats"]["loss_area_ha"] == pytest.approx(16.0)
    feat = result["polygons"]["features"][0]
    assert feat["properties"]["area_ha"] == pytest.approx(16.0)
    to_wgs84 = Transformer.from_crs(grid.crs, "EPSG:4326", always_xy=True)
    exp_lon, exp_lat = to_wgs84.transform(left + 500, top - 500)
    c = shape(feat["geometry"]).centroid
    assert c.x == pytest.approx(exp_lon, abs=2e-5) and c.y == pytest.approx(exp_lat, abs=2e-5)  # ~2 m

    # Confusion matrix must match the synthetic layout pixel for pixel.
    aoi_mask = aoi.mask()
    cut10 = np.zeros(grid.shape, bool)
    cut10[30:70, 30:70] = True
    domain = (forest == config.WORLDCOVER_TREE_CLASS) & aoi_mask
    pred, label = cut10 & domain, lossyear > 0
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
    assert result["stats"]["forest_area_ha"] == pytest.approx(domain.sum() / 100, abs=0.01)

    # Same run id again: refused, the existing results stay.
    again = run.main([
        "--aoi", str(aoi_path), "--before", "2023-06-01/2023-08-31", "--after", "2024-06-01/2024-08-31",
        "--source", "local", "--inputs-dir", str(inputs), "--run-id", "e2e",
    ])
    assert again == 2 and (out / "metrics.json").exists()


def test_cli_reports_expected_errors_as_one_line(tmp_path, caplog):
    bad = tmp_path / "bad.geojson"
    bad.write_text("{not json")
    code = run.main(["--aoi", str(bad), "--before", "2023-06-01/2023-08-31", "--after", "2024-06-01/2024-08-31"])
    assert code == 2
    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert len(errors) == 1 and "not valid JSON" in errors[0].getMessage()
    assert errors[0].exc_info is None


@pytest.mark.parametrize("args", [["--run-id", "../escape"], ["--run-id", "a b"], ["--update-docs"]])
def test_cli_rejects_bad_arguments(args):
    with pytest.raises(SystemExit) as exc:
        run.parse_args(["--aoi", "x", "--before", "2023-06-01/2023-08-31", "--after", "2024-06-01/2024-08-31", *args])
    assert exc.value.code == 2
