"""scenes.analyze: per-date NDVI, cloud share, preview and NDVI-map PNGs from a synthetic SceneStack."""
from datetime import date

import numpy as np
from affine import Affine
from PIL import Image

import scenes
from pipeline import config
from pipeline.aoi import Grid
from pipeline.period import Period
from pipeline.sources import SceneStack

H = W = 20


def _stack():
    grid = Grid(epsg=32642, transform=Affine(10, 0, 500000, 0, -10, 4400000), width=W, height=H)
    dates = [date(2024, 6, 5), date(2024, 6, 10), date(2024, 6, 15)]
    t = len(dates)
    bands = {b: np.full((t, H, W), 500, dtype=np.int16) for b in ("B02", "B03", "B04", "B08", "B11", "B12")}
    bands["B04"][:] = 500
    bands["B08"][:] = 3500  # NDVI = 3000/4000 = 0.75
    scl = np.full((t, H, W), 4, dtype=np.uint8)  # vegetation
    scl[1, :, :] = 9  # fully cloudy
    scl[2, :, : W // 2] = 9  # half cloudy
    return SceneStack(Period(dates[0], dates[-1]), grid, dates, bands, scl)


def test_scenes_ndvi_cloud_and_files(tmp_path):
    stack = _stack()
    rows = scenes.analyze(stack, np.ones((H, W), bool), tmp_path, "/layers/scenes/x")
    assert [r["date"] for r in rows] == [date(2024, 6, 5), date(2024, 6, 15)]  # the cloudy date is dropped
    assert rows[0]["cloud_pct"] == 0.0 and abs(rows[0]["ndvi_mean"] - 0.75) < 1e-3
    assert abs(rows[1]["cloud_pct"] - 50.0) < 0.1
    assert rows[0]["preview"] == "/layers/scenes/x/2024-06-05_preview.png"
    assert len(rows[0]["bounds"]) == 2
    nd = Image.open(tmp_path / "2024-06-05_ndvi.png")
    assert nd.mode == "L"
    centre = np.asarray(nd)[nd.height // 2, nd.width // 2]
    assert centre != scenes.NDVI_NODATA_BYTE and abs(centre / 254 * 2 - 1 - 0.75) < 0.02
    assert Image.open(tmp_path / "2024-06-05_preview.png").mode == "RGBA"


def test_area_mask_limits_the_statistics(tmp_path):
    mask = np.zeros((H, W), bool)
    mask[:, W // 2:] = True  # only the clear half of the third date
    rows = scenes.analyze(_stack(), mask, tmp_path, "/p")
    assert [r["cloud_pct"] for r in rows] == [0.0, 0.0]


def test_ndvi_byte_encoding():
    v = np.array([[-1.0, 0.0, 1.0, 0.5]])
    out = scenes.ndvi_to_byte(v, np.array([[True, True, True, False]]))
    assert out.tolist() == [[0, 127, 254, 255]]


def test_zero_denominator_pixels_do_not_poison_the_mean(tmp_path):
    stack = _stack()
    stack.bands["B04"][0, 0, 0] = 0
    stack.bands["B08"][0, 0, 0] = 0  # NDVI 0/0 = NaN
    stack.bands["B04"][0, 0, 1] = 100
    stack.bands["B08"][0, 0, 1] = -100  # denominator 0, numerator -200 -> -inf
    rows = scenes.analyze(stack, np.ones((H, W), bool), tmp_path, "/p")
    assert np.isfinite(rows[0]["ndvi_mean"]) and abs(rows[0]["ndvi_mean"] - 0.75) < 0.01
