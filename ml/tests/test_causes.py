"""causes.py: per-polygon cause from index rasters + (mocked) FIRMS / OSM context."""
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import LineString, Point, box, mapping
from pyproj import Transformer

import causes
from pipeline.c4.ancillary import Hotspots, Roads

EPSG = 32642
ORIGIN = (500000.0, 4400000.0)  # UTM 42N, 10 m pixels, 40x40 px


def _write(path, ndvi, nbr):
    with rasterio.open(path, "w", driver="GTiff", width=40, height=40, count=3, dtype="float32",
                       crs=f"EPSG:{EPSG}", transform=from_origin(ORIGIN[0], ORIGIN[1], 10, 10)) as d:
        d.write(ndvi.astype("float32"), 1)
        d.write(nbr.astype("float32"), 2)
        d.write(np.zeros((40, 40), "float32"), 3)


def _feature(utm_box):
    t = Transformer.from_crs(f"EPSG:{EPSG}", "EPSG:4326", always_xy=True).transform
    from shapely.ops import transform
    return {"type": "Feature", "geometry": mapping(transform(t, utm_box)), "properties": {}}


@pytest.fixture
def run_dir(tmp_path):
    before_ndvi = np.full((40, 40), 0.8)
    after_ndvi = before_ndvi.copy()
    before_nbr, after_nbr = np.full((40, 40), 0.7), np.full((40, 40), 0.7)
    after_ndvi[5:15, 5:15] = 0.2   # compact patch: dNDVI -0.6, no burn signal
    after_ndvi[25:35, 25:35] = 0.3
    after_nbr[25:35, 25:35] = 0.1  # dNBR +0.6: burn signal
    _write(tmp_path / "indices_before.tif", before_ndvi, before_nbr)
    _write(tmp_path / "indices_after.tif", after_ndvi, after_nbr)
    return tmp_path


def _patch(box_px):
    x0, y0, x1, y1 = box_px
    return box(ORIGIN[0] + x0 * 10, ORIGIN[1] - y1 * 10, ORIGIN[0] + x1 * 10, ORIGIN[1] - y0 * 10)


def _mock(monkeypatch, hs, roads):
    monkeypatch.setattr(causes, "firms_hotspots", lambda *a, **k: hs)
    monkeypatch.setattr(causes, "osm_roads", lambda *a, **k: roads)


def test_burn_signal_is_fire_even_without_hotspots(run_dir, monkeypatch):
    _mock(monkeypatch, Hotspots(True, [], []), Roads(True, None, 0))
    feats = [_feature(_patch((25, 25, 35, 35)))]
    found, warns = causes.causes_for_result(feats, run_dir, "2024-06-01/2024-08-31", "2025-06-01/2025-08-31")
    assert found[0].presumed_cause == "fire" and warns == []


def test_compact_strong_drop_near_road_is_logging_high(run_dir, monkeypatch):
    import shapely
    road = LineString([(ORIGIN[0], ORIGIN[1] - 100), (ORIGIN[0] + 400, ORIGIN[1] - 100)])  # along the patch edge
    _mock(monkeypatch, Hotspots(True, [], []), Roads(True, shapely.STRtree([road]), 1))
    feats = [_feature(_patch((5, 5, 15, 15)))]
    found, _ = causes.causes_for_result(feats, run_dir, "2024-06-01/2024-08-31", "2025-06-01/2025-08-31")
    assert found[0].presumed_cause == "logging" and found[0].cause_confidence == "high"


def test_hotspot_inside_window_makes_fire(run_dir, monkeypatch):
    from datetime import date
    c = _patch((5, 5, 15, 15)).centroid
    hs = Hotspots(True, [Point(c.x, c.y)], [date(2025, 7, 1)])
    _mock(monkeypatch, hs, Roads(True, None, 0))
    found, _ = causes.causes_for_result([_feature(_patch((5, 5, 15, 15)))], run_dir,
                                        "2024-06-01/2024-08-31", "2025-06-01/2025-08-31")
    assert found[0].presumed_cause == "fire"


def test_missing_context_adds_warnings_and_lowers_confidence(run_dir, monkeypatch):
    _mock(monkeypatch, Hotspots(False, [], [], "FIRMS_MAP_KEY not set"), Roads(False, None, 0, "Overpass failed"))
    found, warns = causes.causes_for_result([_feature(_patch((5, 5, 15, 15)))], run_dir,
                                            "2024-06-01/2024-08-31", "2025-06-01/2025-08-31")
    assert len(warns) == 2 and "FIRMS" in warns[0] and "OpenStreetMap" in warns[1]
    assert found[0].cause_confidence in ("low", "medium")


def test_failure_never_raises(tmp_path):
    found, warns = causes.causes_for_result([_feature(_patch((5, 5, 15, 15)))], tmp_path,
                                            "2024-06-01/2024-08-31", "2025-06-01/2025-08-31")
    assert found == [None] and "not determined" in warns[0]


def test_no_features():
    assert causes.causes_for_result([], None, "a", "b") == ([], [])
