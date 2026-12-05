"""ndvi_tasks: change zones and land-cover plots from synthetic NDVI maps."""
from datetime import date

import numpy as np
from affine import Affine
from PIL import Image

import ndvi_tasks as nt

H = W = 100
BOUNDS = [[40.90, 71.00], [40.93, 71.04]]  # ~3.3 km x 3.4 km


def _save(tmp_path, name, ndvi):
    arr = np.full((H, W), nt.NODATA, dtype=np.uint8)
    ok = np.isfinite(ndvi)
    arr[ok] = np.clip(np.round((ndvi[ok] + 1) / 2 * 254), 0, 254).astype(np.uint8)
    p = tmp_path / name
    Image.fromarray(arr, mode="L").save(p)
    return p


def _scene(tmp_path, day, ndvi, name):
    return {"date": day, "cloud_pct": 0.0, "ndvi_mean": float(np.nanmean(ndvi)), "ndvi_file": _save(tmp_path, name, ndvi),
            "preview": f"/p/{name}", "ndvi_url": f"/n/{name}", "bounds": BOUNDS}


def test_encoding_roundtrip():
    v = np.array([[-1.0, 0.0, 0.75, np.nan]])
    b = np.array([[0, 127, 222, 255]], dtype=np.uint8)
    out = nt.to_ndvi(b)
    assert np.allclose(out[0, :3], [-1.0, 0.0, 0.748], atol=0.01) and np.isnan(out[0, 3])


def test_analysis_finds_decline_and_growth_zones(tmp_path):
    base = np.full((H, W), 0.7, dtype="float32")
    after = base.copy()
    after[10:40, 10:40] = 0.2      # decline 0.5
    after[60:90, 60:90] = 0.95     # growth 0.25
    after[0:3, 0:3] = np.nan       # no data
    mid = base.copy()
    mid[10:40, 10:40] = 0.4
    scenes = [_scene(tmp_path, date(2024, 6, 1), base, "a.png"), _scene(tmp_path, date(2024, 7, 1), mid, "m.png"),
              _scene(tmp_path, date(2024, 8, 1), after, "b.png")]
    series = [{"date": s["date"], "ndvi": s["ndvi_mean"]} for s in scenes]
    res = nt.analysis(scenes, series, date(2024, 6, 1), date(2024, 8, 1), tmp_path, "/layers/scenes/x")
    kinds = {f["properties"]["kind"]: f["properties"] for f in res["zones"]["features"]}
    assert set(kinds) == {"decline", "growth"}
    assert abs(kinds["decline"]["mean_dndvi"] + 0.5) < 0.02 and abs(kinds["growth"]["mean_dndvi"] - 0.25) < 0.02
    # 30 x 30 px of ~33 m x 34 m (cos(lat) applied): a few tens of hectares
    assert 50 < kinds["decline"]["area_ha"] < 120
    assert res["images"]["change"] == "/layers/scenes/x/change_2024-06-01_2024-08-01.png"
    assert (tmp_path / "change_2024-06-01_2024-08-01.png").exists()
    zs = {r["date"]: r["ndvi"] for r in res["series"]["decline_zones"]}
    assert zs["2024-06-01"] > zs["2024-07-01"] > zs["2024-08-01"]  # the decline zone darkens over time
    assert res["bbox"] == [71.0, 40.9, 71.04, 40.93]
    assert all(f["geometry"]["type"] in ("Polygon", "MultiPolygon") for f in res["zones"]["features"])


def test_small_zones_are_dropped(tmp_path):
    base = np.full((H, W), 0.7, dtype="float32")
    after = base.copy()
    after[50:52, 50:52] = 0.1  # 4 px ~ 0.4 ha < ZONE_MIN_HA
    scenes = [_scene(tmp_path, date(2024, 6, 1), base, "a.png"), _scene(tmp_path, date(2024, 8, 1), after, "b.png")]
    res = nt.analysis(scenes, [], date(2024, 6, 1), date(2024, 8, 1), tmp_path, "/p")
    assert res["zones"]["features"] == []


def test_plots_trend_and_priority(tmp_path):
    # UTM grid 10 m, 100 x 100 px; left half cropland (40), right half grassland (30)
    classes = np.zeros((100, 100), dtype=np.uint8)
    classes[:, :50] = 40
    classes[:, 50:] = 30
    # web maps of the same place: reuse BOUNDS; the plot polygons are projected from UTM, so build the grid there
    from pyproj import Transformer
    x, y = Transformer.from_crs("EPSG:4326", "EPSG:32642", always_xy=True).transform(71.02, 40.915)
    tr = Affine(10, 0, round(x / 10) * 10 - 500, 0, -10, round(y / 10) * 10 + 500)
    bounds = []
    inv = Transformer.from_crs("EPSG:32642", "EPSG:4326", always_xy=True)
    w, n = inv.transform(tr.c, tr.f)
    e, s = inv.transform(tr.c + 1000, tr.f - 1000)
    bounds = [[s, w], [n, e]]
    scenes = []
    for i, day in enumerate([date(2024, 6, 1), date(2024, 6, 20), date(2024, 7, 10), date(2024, 7, 30)]):
        m = np.full((H, W), 0.7, dtype="float32")
        m[:, : W // 2] = 0.7 - 0.12 * i  # cropland (left) falls fast
        sc = _scene(tmp_path, day, m, f"s{i}.png")
        sc["bounds"] = bounds
        scenes.append(sc)
    res = nt.plots(classes, tr, 32642, scenes)
    feats = {f["properties"]["kind"]: f["properties"] for f in res["features"]}
    assert set(feats) == {"cropland", "grassland"}
    assert feats["cropland"]["trend_per_30d"] < -0.1 and abs(feats["grassland"]["trend_per_30d"]) < 0.02
    assert feats["cropland"]["priority"] == "high" and feats["grassland"]["priority"] == "low"
    assert res["features"][0]["properties"]["kind"] == "cropland"  # sorted by priority
    assert len(feats["cropland"]["dynamics"]) == 4
    assert abs(feats["cropland"]["area_ha"] - 50.0) < 0.5
