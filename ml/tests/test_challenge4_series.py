"""Challenge 4 series on synthetic backend composites (no network): read_tile, detection
per pair with the pair's mask year, patch filter across tiles, plausibility check."""

import numpy as np
import pytest
import rasterio
import shapely
from affine import Affine
from pyproj import Transformer
from shapely.geometry import box

from pipeline import config
from pipeline.aoi import Grid
from pipeline.c4.area import StudyArea, Tile
from pipeline.c4.composites import BANDS_OUT, YearResult, read_tile
from pipeline.c4.dating import bit, date_loss, make_pairs
from pipeline.c4.prepare import Prepared
from pipeline.c4.series import run_series
from pipeline.errors import PipelineError

GRID = Grid(32642, Affine(10, 0, 500000, 0, -10, 4600000), 200, 100)  # two 100 x 100 tiles side by side
TILES = [Tile("T000_000", 0, 0, 100, 100), Tile("T000_001", 0, 100, 100, 100)]


def _write_year(folder, year, cut=None, b02=300.0):
    """Forest everywhere (NIR 3000, red 300); `cut` = (r0, r1, c0, c1) cleared (red 1500, NIR 2000)."""
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    for t in TILES:
        g = t.grid(GRID)
        data = np.zeros((len(BANDS_OUT), 100, 100), np.float32)
        vals = {"B02": b02, "B03": 500, "B04": 300, "B08": 3000, "B11": 1500, "B12": 700, "COUNT": 20}
        for i, b in enumerate(BANDS_OUT):
            data[i] = vals[b]
        if cut:
            r0, r1, c0, c1 = cut
            sub = (slice(max(r0 - t.row0, 0), max(min(r1 - t.row0, 100), 0)),
                   slice(max(c0 - t.col0, 0), max(min(c1 - t.col0, 100), 0)))
            data[BANDS_OUT.index("B04")][sub] = 1500
            data[BANDS_OUT.index("B08")][sub] = 2000
            data[BANDS_OUT.index("B12")][sub] = 2500
        data[:, 0, 0] = np.nan  # one pixel without observation (backend nodata)
        p = folder / f"{t.tile_id}.tif"
        with rasterio.open(p, "w", driver="GTiff", width=100, height=100, count=len(BANDS_OUT), dtype="float32",
                           crs=g.crs.to_wkt(), transform=g.transform, nodata=float("nan")) as dst:
            dst.write(data)
            for i, b in enumerate(BANDS_OUT, 1):
                dst.set_band_description(i, b)
        files.append({"file": p.name, "bounds": list(rasterio.open(p).bounds)})
    return YearResult(year, folder, {"files": files, "jobs": []})


def _prep(wc2021_extra=None):
    geom_utm = box(*GRID.bounds)
    to_wgs = Transformer.from_crs("EPSG:32642", "EPSG:4326", always_xy=True).transform
    area = StudyArea("synthetic", "district", shapely.transform(geom_utm, to_wgs, interleaved=False), geom_utm,
                     32642, GRID, {})
    ones = np.ones(GRID.shape, bool)
    wc20 = np.full(GRID.shape, 10, np.uint8)
    wc20[:, 150:] = 30  # grassland in WorldCover 2020 on the right part
    wc21 = np.full(GRID.shape, 10, np.uint8)
    return Prepared(area, ones, {2020: wc20, 2021: wc21}, np.ones((1, 2), bool), ones, TILES, {}, (0, 0, 0, 0))


def test_read_tile_bands_scale_and_nodata(tmp_path):
    res = _write_year(tmp_path / "2018", 2018)
    bands, count = read_tile(res, TILES[1], GRID)
    assert bands["B08"][5, 5] == pytest.approx(0.3) and count[5, 5] == 20
    assert np.isnan(bands["B08"][0, 0]) and count[0, 0] == 0


def test_series_cut_across_tiles_mask_years_and_dating(tmp_path):
    # 2019: a cut crossing the tile edge (cols 95-105, 6 x 10 px = 0.6 ha); 2022: a cut at cols 160-170
    # (grass in WorldCover 2020, forest in 2021: in the union mask of pairs before 2021 and in the 2021 mask)
    cut1 = (10, 16, 95, 105)
    cut2 = (50, 60, 160, 170)
    comps = {
        2018: _write_year(tmp_path / "18", 2018),
        2019: _write_year(tmp_path / "19", 2019, cut1),
        2021: _write_year(tmp_path / "21", 2021),
        2022: _write_year(tmp_path / "22", 2022, cut2),
    }
    from pipeline.c4.dating import Pair
    pairs = [Pair(0, 2018, 2019, "annual"), Pair(1, 2021, 2022, "annual"), Pair(2, 2018, 2022, "period")]
    s = run_series(_prep(), comps, pairs, min_patch_ha=0.5)
    assert bit(s.loss, 0)[cut1[0]:cut1[1], cut1[2]:cut1[3]].all()  # 0.6 ha across the tile edge survives 0.5 ha
    assert bit(s.loss, 0).sum() == 60
    assert bit(s.loss, 1).sum() == 100  # WorldCover 2021 mask
    assert bit(s.loss, 2)[cut2[0]:cut2[1], cut2[2]:cut2[3]].all()  # long pair: union of WorldCover 2020 and 2021
    ly = date_loss(s.loss, pairs)
    assert (ly == 2019).sum() == 60 and (ly == 2022).sum() == 100
    vals = s.values[0]
    assert vals[0].size == 60 and np.all(vals[1] < -0.2) and np.all(vals[2] > 0.27)
    # dNDBI = NDBI_after - NDBI_before: B11 1500 with B08 3000 -> 2000 gives -0.333 -> -0.143
    assert len(vals) == 4 and np.allclose(vals[3], (1500 - 2000) / 3500 - (1500 - 3000) / 4500, atol=1e-4)
    assert s.plausibility[2018]["B02"] == pytest.approx(0.03)
    assert not bit(s.decidable, 0)[0, 0] and not bit(s.decidable, 0)[0, 100]  # no observation at tile corners


def test_series_patch_filter_drops_small_cut(tmp_path):
    comps = {2018: _write_year(tmp_path / "a", 2018), 2019: _write_year(tmp_path / "b", 2019, (10, 13, 10, 13))}
    s = run_series(_prep(), comps, make_pairs(2018, 2019), min_patch_ha=0.1)
    assert bit(s.raw, 0).sum() == 9 and bit(s.loss, 0).sum() == 0  # 0.09 ha < 0.1 ha


def test_series_refuses_implausible_scaling(tmp_path):
    comps = {2018: _write_year(tmp_path / "a", 2018, b02=1300.0), 2019: _write_year(tmp_path / "b", 2019)}
    with pytest.raises(PipelineError, match="implausible composite"):
        run_series(_prep(), comps, make_pairs(2018, 2019), min_patch_ha=0.1)


def _write_grid(folder, year, red, nir):
    """Synthetic composite from full-grid red / NIR arrays (other bands constant)."""
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    for t in TILES:
        g = t.grid(GRID)
        data = np.zeros((len(BANDS_OUT), 100, 100), np.float32)
        vals = {"B02": 300, "B03": 500, "B04": 300, "B08": 3000, "B11": 1500, "B12": 700, "COUNT": 20}
        for i, b in enumerate(BANDS_OUT):
            data[i] = vals[b]
        data[BANDS_OUT.index("B04")] = red[:, t.col0:t.col0 + 100]
        data[BANDS_OUT.index("B08")] = nir[:, t.col0:t.col0 + 100]
        p = folder / f"{t.tile_id}.tif"
        with rasterio.open(p, "w", driver="GTiff", width=100, height=100, count=len(BANDS_OUT), dtype="float32",
                           crs=g.crs.to_wkt(), transform=g.transform, nodata=float("nan")) as dst:
            dst.write(data)
            for i, b in enumerate(BANDS_OUT, 1):
                dst.set_band_description(i, b)
        files.append({"file": p.name, "bounds": list(rasterio.open(p).bounds)})
    return YearResult(year, folder, {"files": files, "jobs": []})


def test_background_normalisation_removes_region_wide_drop(tmp_path):
    from pipeline.c4.series import _hist_median, background

    red = np.full(GRID.shape, 300.0, np.float32)
    comps = {2019: _write_grid(tmp_path / "2019", 2019, red, np.full(GRID.shape, 3000.0, np.float32))}
    nir = np.full(GRID.shape, 1700.0, np.float32)  # NDVI 0.818 -> 0.700 everywhere: background -0.118
    nir[10:20, 10:20] = 1200.0  # NDVI 0.600: raw dNDVI -0.218 (loss), relative -0.100 (no loss)
    red2 = red.copy()
    red2[50:60, 50:60], nir[50:60, 50:60] = 1500.0, 2000.0  # a real clearing: raw -0.675, relative -0.557
    comps[2020] = _write_grid(tmp_path / "2020", 2020, red2, nir)
    pairs = [type(make_pairs(2019, 2020)[0])(0, 2019, 2020, "annual")]
    bg = background(_prep(), comps, pairs)
    assert bg[0]["median_dndvi"] == pytest.approx(0.700 - 0.8182, abs=1e-3)
    assert bg[0]["pixels"] == GRID.shape[0] * GRID.shape[1] - 200  # raw-loss pixels excluded
    raw = run_series(_prep(), comps, pairs, min_patch_ha=0.5, normalise=False)
    rel = run_series(_prep(), comps, pairs, min_patch_ha=0.5, normalise=True)
    assert bit(raw.loss, 0)[10:20, 10:20].all() and bit(raw.loss, 0)[50:60, 50:60].all()
    assert not bit(rel.loss, 0)[10:20, 10:20].any() and bit(rel.loss, 0)[50:60, 50:60].all()
    assert bit(rel.loss, 0).sum() == 100 and rel.background[0]["median_dndvi"] == bg[0]["median_dndvi"]
    assert np.allclose(rel.values[0][1], raw.values[0][1][np.isin(raw.values[0][0], rel.values[0][0])]
                       - bg[0]["median_dndvi"], atol=1e-3)  # stored dNDVI is the relative one
    edges = np.array([0.0, 1.0, 2.0])
    assert _hist_median(np.array([1, 1]), edges) == pytest.approx(1.0) and _hist_median(np.zeros(2), edges) is None
