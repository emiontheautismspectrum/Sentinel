"""Shared test helpers: synthetic Sentinel-2 scene files and a synthetic CLI scenario."""

import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import rasterio
from affine import Affine

from pipeline import config, run
from pipeline.aoi import AOI, load_aoi
from pipeline.reference import hansen as hansen_mod
from pipeline.reference import worldcover as worldcover_mod

SUMMER_23, SUMMER_24 = "2023-06-01/2023-08-31", "2024-06-01/2024-08-31"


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


def make_scenario(tmp_path, monkeypatch):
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
        pond = np.zeros(src_shape, bool)
        pond[-20:, -30:] = True  # clear water in the non-forest bottom rows: the dark target for --local-offset auto
        inputs = tmp_path / "inputs"
        inputs.mkdir(exist_ok=True)
        for k in range(4):
            for year, cleared in ((year_before, False), (year_after, True)):
                day = date(year, 6, 10) + timedelta(days=10 * k)
                scl = np.where(pond, 6, 4)
                if k == 0:
                    scl[:5, :] = 9  # some cloud in the first scene
                values = {"B02": np.where(pond, 400, 500), "B03": np.where(pond, 500, 700),
                          "B04": np.where(cleared & cut, 1500, np.where(pond, 300, 400)),
                          "B08": np.where(cleared & cut, 2000, np.where(pond, 200, 3500)),
                          "B11": np.where(pond, 120, 1500), "B12": np.where(pond, 80, 900)}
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
