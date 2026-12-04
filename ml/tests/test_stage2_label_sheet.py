"""The label sheet: stratified points, self-contained HTML with every point and a CSV export."""

import json
import re

import numpy as np

from pipeline.raster_io import write_geotiff

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "make_label_sheet", Path(__file__).resolve().parents[1] / "tools" / "make_label_sheet.py")
mls = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mls)


def _run_dir(path, grid, loss, model, extra=None):
    path.mkdir(parents=True)
    h, w = grid.shape
    forest = np.zeros((h, w), bool)
    forest[10:90, 10:90] = True
    write_geotiff(path / "forest_before.tif", [forest], grid, names=["forest_before"])
    write_geotiff(path / "loss_mask.tif", [loss], grid, names=["loss"])
    dndvi = np.where(forest, -0.05, np.nan).astype(np.float32)
    dndvi[loss] = -0.4
    write_geotiff(path / "dndvi.tif", [dndvi], grid, names=["dNDVI"], nodata=float("nan"))
    names = ["B02", "B03", "B04", "B08", "B11", "B12"]
    comp = [np.full((h, w), v, np.float32) for v in (0.02, 0.04, 0.03, 0.3, 0.15, 0.07)]
    for name in ("composite_before", "composite_after"):
        write_geotiff(path / f"{name}.tif", comp, grid, names=names, nodata=float("nan"))
    for k, arr in (extra or {}).items():
        write_geotiff(path / f"{k}.tif", [arr], grid, names=[k], nodata=float("nan"))
    (path / "result.json").write_text(json.dumps({"model": {"version": model}}), encoding="utf-8")


def test_label_sheet(tmp_path, utm_grid):
    thr = np.zeros(utm_grid.shape, bool)
    thr[20:30, 20:30] = True
    rf = np.zeros(utm_grid.shape, bool)
    rf[25:35, 25:35] = True
    prob = np.where(rf, 0.8, 0.1).astype(np.float32)
    _run_dir(tmp_path / "thr", utm_grid, thr, "threshold_v1")
    _run_dir(tmp_path / "rf", utm_grid, rf, "rf_v1", extra={"loss_probability": prob})
    aoi = tmp_path / "uz_fake.geojson"
    res = mls.make_sheet(aoi, "2023-06-01/2023-08-31", "2024-06-01/2024-08-31", n=40, out_root=tmp_path / "out",
                         runs={"threshold": tmp_path / "thr", "rf": tmp_path / "rf"})
    sheet = res["sheet"]
    assert sheet.exists() and sheet.name == "label_sheet_uz_fake.html"
    html = sheet.read_text(encoding="utf-8")
    meta = json.loads(res["points"].read_text(encoding="utf-8"))
    assert len(meta["points"]) == 40
    union = 175  # 100 + 100 - 25 overlapping pixels, all inside the forest
    assert meta["stratum_pixels"] == {"predicted_loss": union, "predicted_no_loss": 80 * 80 - union}
    assert meta["allocation"] == {"predicted_loss": 20, "predicted_no_loss": 20}
    for p in meta["points"]:
        assert f'id="row-{p["id"]}"' in html
        assert (p["stratum"] == "predicted_loss") == (p["pred_threshold"] or p["pred_rf"])
    assert "function exportCsv" in html and '"labels_" + AOI + ".csv"' in html
    assert "point_id,lon,lat,label" in html
    assert html.count('data-v="loss"') == 40 and html.count('data-v="unsure"') == 40
    assert not re.search(r'src="(?!data:)', html), "the sheet must not load external files"
    assert "predicted_loss" not in html  # blind: strata are not shown
    # No dNDVI chip (the threshold model's own variable); false colour for both dates instead.
    assert 'alt="dNDVI"' not in html and html.count('alt="after, false colour"') == 40
    # The browser storage key depends on the points, so a regenerated sheet never shows old labels.
    key = re.search(r'const KEY = "label_sheet_" \+ AOI \+ "_" \+ "([^"]+)"', html).group(1)
    assert re.fullmatch(r"\d+_40_.+_[0-9a-f]{16}", key)
    # Coordinates are pixel centres of the drawn row/col.
    from pyproj import Transformer

    to_wgs = Transformer.from_crs(utm_grid.crs, "EPSG:4326", always_xy=True)
    for p in meta["points"][:5]:
        x, y = utm_grid.transform @ (p["col"] + 0.5, p["row"] + 0.5)
        lon, lat = to_wgs.transform(x, y)
        assert abs(lon - p["lon"]) < 1e-6 and abs(lat - p["lat"]) < 1e-6


def test_allocation_moves_remainder():
    assert mls.allocate(100, {"predicted_loss": 12, "predicted_no_loss": 5000},
                        {"predicted_loss": 0.5, "predicted_no_loss": 0.5}) == {"predicted_loss": 12,
                                                                                 "predicted_no_loss": 88}
