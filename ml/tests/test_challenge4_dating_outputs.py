"""Challenge 4: dating rule, patch filter, polygon layers (schema, areas in UTM), summary."""

import json

import numpy as np
import pytest
from affine import Affine
from pyproj import Transformer
from shapely.geometry import box, shape
import shapely

from pipeline import config
from pipeline.aoi import Grid
from pipeline.c4 import outputs
from pipeline.c4.ancillary import Hotspots, Roads
from pipeline.c4.area import StudyArea, Tile, domain_cells, make_tiles
from pipeline.c4.dating import bit, date_loss, make_pairs
from pipeline.c4.prepare import Prepared
from pipeline.c4.series import Series, lookup, patch_filter

U = config.C4_LOSSYEAR_UNDATED


def _bits(*idx):
    return sum(1 << i for i in idx)


def test_make_pairs_annual_then_long():
    pairs = make_pairs(2018, 2025)
    assert [p.pair_id for p in pairs] == ["2018_2019", "2019_2020", "2020_2021", "2021_2022", "2022_2023",
                                          "2023_2024", "2024_2025", "2018_2025"]
    assert [p.kind for p in pairs].count("period") == 1 and pairs[-1].idx == 7
    assert [p.mask_year for p in pairs] == [2020, 2020, 2020, 2021, 2021, 2021, 2021, 2020]


def test_dating_first_detection_wins_and_undated():
    pairs = make_pairs(2018, 2021)  # idx 0: 18-19, 1: 19-20, 2: 20-21, 3: 18-21 (long)
    bits = np.array([[_bits(1, 2), _bits(3), _bits(2, 3), 0, _bits(0)]], dtype=np.uint16)
    nodata = np.array([[False, False, False, True, True]])
    out = date_loss(bits, pairs, nodata)
    assert out.tolist() == [[2020, U, 2021, config.C4_LOSSYEAR_NODATA, 2019]]
    assert out.dtype == np.uint16


def test_dating_without_long_pair():
    pairs = make_pairs(2018, 2019)
    assert len(pairs) == 1
    out = date_loss(np.array([[1, 0]], dtype=np.uint16), pairs)
    assert out.tolist() == [[2019, 0]]


def test_patch_filter_keeps_large_4_connected_patches():
    m = np.zeros((20, 20), bool)
    m[0:3, 0:4] = True  # 12 px = 0.12 ha
    m[10, 10] = m[11, 11] = True  # diagonal pair: two 1 px patches with 4-connectivity
    kept = patch_filter(m, 0.1, 100.0)
    assert kept[0:3, 0:4].all() and not kept[10, 10] and not kept[11, 11]
    assert not patch_filter(m, 0.5, 100.0).any()


def test_domain_cells_and_tiles():
    tree = np.zeros((300, 300), bool)
    tree[150, 105] = True  # 5 px into cell column 1; the 100 m buffer reaches cell column 0
    cells = domain_cells(tree, np.ones_like(tree), pixel_m=10, buffer_m=100, cell_m=1000)
    assert cells.tolist() == [[False, False, False], [True, True, False], [False, False, False]]
    grid = Grid(32642, Affine(10, 0, 500000, 0, -10, 4600000), 300, 300)
    tiles = make_tiles(cells, grid, cell_m=1000, tile_m=2000)
    assert [t.tile_id for t in tiles] == ["T000_000"]


# --------------------------------------------------------------------------- synthetic layer
def _ctx(loss_blocks: dict[int, tuple], pairs):
    grid = Grid(32642, Affine(10, 0, 500000, 0, -10, 4600000), 100, 100)
    geom_utm = box(500000, 4599000, 501000, 4600000)
    to_wgs = Transformer.from_crs("EPSG:32642", "EPSG:4326", always_xy=True).transform
    area = StudyArea("testdistrict", "district", shapely.transform(geom_utm, to_wgs, interleaved=False), geom_utm, 32642, grid, {})
    ones = np.ones(grid.shape, bool)
    wc = {2020: np.full(grid.shape, 10, np.uint8), 2021: np.full(grid.shape, 10, np.uint8)}
    prep = Prepared(area, ones, wc, np.ones((1, 1), bool), ones, [Tile("T000_000", 0, 0, 100, 100)], {}, (0, 0, 0, 0))
    loss = np.zeros(grid.shape, np.uint16)
    values = {}
    for p in pairs:
        m = np.zeros(grid.shape, bool)
        for (r0, r1, c0, c1) in loss_blocks.get(p.idx, []):
            m[r0:r1, c0:c1] = True
        loss |= (m.astype(np.uint16) << p.idx)
        flat = np.flatnonzero(m)
        values[p.idx] = (flat, np.full(flat.size, -0.5, np.float32), np.full(flat.size, 0.05, np.float32),
                         np.full(flat.size, 0.02, np.float32))
    s = Series(pairs, loss.copy(), np.full(grid.shape, 0xFF, np.uint16), loss, 0.1, -0.2, values)
    return outputs.Context(prep, s, config.C4_SEASON, Hotspots(False, [], [], "test"), Roads(False, None, 0, "test"))


def test_dated_layer_schema_years_areas_in_utm():
    pairs = make_pairs(2018, 2021)
    # 2019: 10x10 block (1 ha); 2021 and long pair: 5x4 block; long pair only: 3x5 block (undated)
    ctx = _ctx({0: [(0, 10, 0, 10)], 2: [(50, 55, 50, 54)], 3: [(50, 55, 50, 54), (80, 83, 80, 85)]}, pairs)
    lossyear = date_loss(ctx.series.loss, pairs)
    fc = outputs.dated_layer(ctx, lossyear)
    json.dumps(fc)  # serialisable
    props = [f["properties"] for f in fc["features"]]
    assert all(outputs.feature_errors(f) == [] for f in fc["features"])
    by_year = {p["year"]: p for p in props}
    assert set(by_year) == {2019, 2021, None}
    assert by_year[2019]["area_ha"] == pytest.approx(1.0)
    assert by_year[2021]["area_ha"] == pytest.approx(0.2)
    assert by_year[None]["dating"] == "undated" and by_year[None]["area_ha"] == pytest.approx(0.15)
    assert by_year[None]["period_before"] == "2018-07-01/2018-08-31"
    assert by_year[None]["period_after"] == "2021-07-01/2021-08-31"
    assert by_year[2019]["period_before"] == "2018-07-01/2018-08-31"
    assert by_year[2019]["mean_dndvi"] == pytest.approx(-0.5) and by_year[2019]["mean_dnbr"] == pytest.approx(0.05)
    assert by_year[2019]["presumed_cause"] == "logging"  # compact square, dNDVI -0.5, no fire signal
    assert all(p["firms_checked"] is False and p["roads_checked"] is False and p["firms_count"] is None for p in props)
    # geometry is EPSG:4326; area_ha was computed in UTM and matches the re-projected geometry
    to_utm = Transformer.from_crs("EPSG:4326", "EPSG:32642", always_xy=True).transform
    g = shape(next(f for f in fc["features"] if f["properties"]["year"] == 2019)["geometry"])
    assert -180 <= g.bounds[0] <= 180 and -90 <= g.bounds[1] <= 90
    assert shapely.transform(g, to_utm, interleaved=False).area / 1e4 == pytest.approx(1.0, rel=1e-3)  # 6-decimal coordinates


def test_period_layer_majority_year_and_feature_ids():
    pairs = make_pairs(2018, 2021)
    ctx = _ctx({0: [(0, 10, 0, 6)], 1: [(0, 10, 6, 10)], 3: [(0, 10, 0, 10)]}, pairs)
    lossyear = date_loss(ctx.series.loss, pairs)
    fc = outputs.period_layer(ctx, lossyear, pairs[-1])
    assert len(fc["features"]) == 1
    p = fc["features"][0]["properties"]
    assert p["year"] == 2019 and p["dating"] == "majority_of_annual" and p["id"] == fc["features"][0]["id"] == 1
    assert outputs.feature_errors(fc["features"][0]) == []


def test_feature_errors_catches_missing_and_wrong_types():
    f = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [0, 0]},
         "properties": {"id": "1", "year": 2020, "dating": "x", "presumed_cause": "aliens"}}
    errs = " | ".join(outputs.feature_errors(f))
    for needle in ("id has type str", "missing district", "dating must", "presumed_cause must", "geometry"):
        assert needle in errs


def test_summary_rows_totals():
    pairs = make_pairs(2018, 2021)
    ctx = _ctx({0: [(0, 10, 0, 10)], 2: [(50, 55, 50, 54)], 3: [(50, 55, 50, 54), (80, 83, 80, 85)]}, pairs)
    lossyear = date_loss(ctx.series.loss, pairs)
    dated = outputs.dated_layer(ctx, lossyear)
    long_fc = outputs.period_layer(ctx, lossyear, pairs[-1])
    rows = outputs.summary_rows(dated, long_fc, pairs[-1], [], "no units", ctx.prep.area.grid)
    total = next(r for r in rows if r["group"] == "district" and r["year"] == "all" and r["presumed_cause"] == "all")
    assert total["area_ha"] == pytest.approx(1.35) and total["polygons"] == 3
    undated = next(r for r in rows if r["year"] == "undated" and r["presumed_cause"] == "all")
    assert undated["area_ha"] == pytest.approx(0.15)
    long_total = next(r for r in rows if r["group"] == "pair_2018-2021" and r["presumed_cause"] == "all")
    assert long_total["polygons"] == 2 and long_total["area_ha"] == pytest.approx(0.35)
    assert any(r["group"] == "forest_unit" and "not available" in r["unit"] for r in rows)


def test_lookup_refuses_non_loss_pixels():
    vals = (np.array([3, 7, 9]), np.array([-.3, -.4, -.5], np.float32), np.array([.1, .2, .3], np.float32))
    dv, nv = lookup(vals, np.array([7, 9]))
    assert dv.tolist() == pytest.approx([-.4, -.5])
    with pytest.raises(RuntimeError):
        lookup(vals, np.array([8]))


def test_bit_helper():
    assert bit(np.array([5], np.uint16), 2).tolist() == [True]
    assert bit(np.array([5], np.uint16), 1).tolist() == [False]


def test_period_only_mode_is_undated():
    pairs = make_pairs(2018, 2025, annual=False)
    assert [(p.idx, p.before, p.after, p.kind) for p in pairs] == [(0, 2018, 2025, "period")]
    assert pairs[0].mask_year == 2020
    loss = np.array([[1, 0]], np.uint16)
    ly = date_loss(loss, pairs)
    assert ly.tolist() == [[config.C4_LOSSYEAR_UNDATED, config.C4_LOSSYEAR_NONE]]
