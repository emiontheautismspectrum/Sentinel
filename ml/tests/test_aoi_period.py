import json

import pytest

from pipeline.aoi import load_aoi, utm_epsg
from pipeline.errors import PipelineError
from pipeline.period import Period, check_order, parse_period, season_warning
from pipeline.reference import hansen, worldcover


def _write(tmp_path, geometry, name="t.geojson", props=None):
    p = tmp_path / name
    p.write_text(json.dumps({"type": "Feature", "properties": props or {}, "geometry": geometry}))
    return p


def _square(lon, lat, d):
    return {"type": "Polygon", "coordinates": [[[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]]}


def test_valid_aoi_uses_utm_and_snapped_grid(tmp_path):
    aoi = load_aoi(_write(tmp_path, _square(69.9, 41.6, 0.02), props={"name": "demo"}))
    assert aoi.name == "demo" and aoi.epsg == 32642
    assert 2.5 < aoi.area_km2 < 4.5
    left, bottom, right, top = aoi.grid.bounds
    assert all(v % 10 == 0 for v in (left, bottom, right, top))
    assert aoi.grid.width * 10 == pytest.approx(right - left)
    assert aoi.mask().sum() * 100 / 1e6 == pytest.approx(aoi.area_km2, rel=0.02)


@pytest.mark.parametrize(
    "geometry,match",
    [
        (_square(69.0, 41.0, 0.2), "above the limit"),
        ({"type": "Polygon", "coordinates": [[[69, 41], [69.01, 41.01], [69.01, 41], [69, 41.01], [69, 41]]]}, "invalid"),
        ({"type": "MultiPolygon", "coordinates": [_square(69, 41, 0.01)["coordinates"], _square(69.1, 41, 0.01)["coordinates"]]}, "single polygon"),
        ({"type": "Point", "coordinates": [69, 41]}, "Polygon"),
    ],
)
def test_bad_aoi(tmp_path, geometry, match):
    with pytest.raises(PipelineError, match=match):
        load_aoi(_write(tmp_path, geometry))


@pytest.mark.parametrize("wrapper", ["polygon", "feature", "collection"])
def test_accepts_polygon_feature_or_single_feature_collection(tmp_path, wrapper):
    poly = _square(68.5, 39.63, 0.02)
    feature = {"type": "Feature", "properties": {"id": "loss_01", "kind": "loss"}, "geometry": poly}
    data = {"polygon": poly, "feature": feature, "collection": {"type": "FeatureCollection", "features": [feature]}}[wrapper]
    path = tmp_path / "uz_test_zaamin.geojson"
    path.write_text(json.dumps(data))
    aoi = load_aoi(path)
    assert aoi.name == "uz_test_zaamin"  # no "name" property -> file name
    assert aoi.epsg == 32642 and aoi.area_km2 == pytest.approx(3.8, rel=0.1)


def test_feature_collection_with_two_features_is_rejected(tmp_path):
    feature = {"type": "Feature", "properties": {}, "geometry": _square(68.5, 39.63, 0.02)}
    path = tmp_path / "two.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [feature, feature]}))
    with pytest.raises(PipelineError, match="exactly one feature"):
        load_aoi(path)


def test_long_diagonal_strip_hits_bbox_limit(tmp_path):
    # ~0.002 deg wide, ~0.9 deg long diagonal: small area, huge bounding box
    coords = [[69.0, 41.0], [69.9, 41.7], [69.902, 41.7], [69.002, 41.0], [69.0, 41.0]]
    with pytest.raises(PipelineError, match="bounding box"):
        load_aoi(_write(tmp_path, {"type": "Polygon", "coordinates": [coords]}))


def test_missing_file(tmp_path):
    with pytest.raises(PipelineError, match="not found"):
        load_aoi(tmp_path / "nope.geojson")


def test_utm_zones():
    assert utm_epsg(69.3, 41.3) == 32642
    assert utm_epsg(66.0, 39.0) == 32642
    assert utm_epsg(65.9, 39.0) == 32641
    assert utm_epsg(-70.0, -10.0) == 32719


def test_periods_and_season_warning():
    b, a = parse_period("2023-06-01/2023-08-31"), parse_period("2024-06-01/2024-08-31")
    assert b.label == "2023-06-01/2023-08-31" and b.end_exclusive.isoformat() == "2023-09-01"
    assert season_warning(b, a) is None
    assert "different months" in season_warning(b, parse_period("2024-03-01/2024-05-31"))
    check_order(b, a)
    with pytest.raises(PipelineError):
        check_order(a, b)
    for bad in ("2023-06-01", "2023-06-01/2023-02-30", "2023-08-01/2023-06-01"):
        with pytest.raises(PipelineError):
            parse_period(bad)


def test_reference_tiles_and_label_years():
    assert worldcover.tiles_for_bounds(69.9, 41.5, 70.1, 41.6) == ["N39E069"]
    assert worldcover.tiles_for_bounds(68.9, 41.9, 69.1, 42.1) == ["N39E066", "N39E069", "N42E066", "N42E069"]
    assert hansen.tiles_for_bounds(69.9, 41.5, 70.1, 41.6) == ["50N_060E", "50N_070E"]
    assert hansen.tiles_for_bounds(-60.5, -10.5, -60.2, -10.2) == ["10S_070W"]
    b, a = parse_period("2023-06-01/2023-08-31"), parse_period("2024-06-01/2024-08-31")
    assert hansen.label_years(b, a) == (2023, 2024)
    import numpy as np

    lossyear = np.array([0, 22, 23, 24, 25], np.uint8)
    np.testing.assert_array_equal(hansen.loss_label(lossyear, 2023, 2024), [False, False, True, True, False])
    # Two-year gap (Bostanliq rerun): summer 2024 vs summer 2026 -> loss years 2024, 2025, 2026
    b2, a2 = parse_period("2024-06-01/2024-08-31"), parse_period("2026-06-01/2026-08-31")
    assert hansen.label_years(b2, a2) == (2024, 2026)
    lossyear = np.array([0, 23, 24, 25, 26, 27], np.uint8)
    np.testing.assert_array_equal(hansen.loss_label(lossyear, 2024, 2026), [False, False, True, True, True, False])


@pytest.mark.parametrize("before,after,years", [
    ("2023-06-01/2023-08-31", "2024-06-01/2024-08-31", (2023, 2024)),  # summers: unchanged
    ("2024-06-01/2024-08-31", "2026-06-01/2026-08-31", (2024, 2026)),
    # winter periods: midpoints 2022-12-30 and 2023-12-31, not the end/start years 2023 and 2023
    ("2022-10-01/2023-03-31", "2023-10-01/2024-03-31", (2022, 2023)),
    # a period ending early in a year no longer pulls that year into the window
    ("2023-06-01/2024-02-29", "2024-06-01/2024-08-31", (2023, 2024)),
])
def test_label_window_uses_period_midpoints(before, after, years):
    assert hansen.label_years(parse_period(before), parse_period(after)) == years


@pytest.mark.parametrize("text,longer", [
    ("2023-01-01/2023-12-31", False),  # exactly 12 months
    ("2023-01-01/2024-01-01", True),
    ("2024-02-29/2025-02-28", False),  # leap day start, clamped
    ("2024-02-29/2025-03-01", True),
    ("2023-06-01/2023-08-31", False),
])
def test_twelve_month_limit(text, longer):
    assert parse_period(text).longer_than_months(12) is longer


def test_evaluate_refuses_periods_longer_than_12_months(caplog):
    from pipeline import run

    code = run.main(["--aoi", "not-read.geojson", "--before", "2022-06-01/2023-08-31",
                     "--after", "2024-06-01/2024-08-31", "--evaluate"])
    assert code == 2
    assert "at most 12 months" in caplog.text and "--before 2022-06-01/2023-08-31" in caplog.text


@pytest.mark.parametrize("before,warns", [
    ("2020-06-01/2020-08-31", True),
    ("2020-12-31/2021-02-28", True),
    ("2021-01-01/2021-03-31", False),
    ("2023-06-01/2023-08-31", False),
])
def test_forest_mask_age_warning(before, warns):
    msg = worldcover.mask_age_warning(parse_period(before))
    assert (msg is not None) is warns
    if warns:
        assert "WorldCover 2021" in msg


_SQ = [[[69, 41], [69.01, 41], [69.01, 41.01], [69, 41.01], [69, 41]]]


@pytest.mark.parametrize("data,match", [
    ({"type": "FeatureCollection", "features": ["x"]}, "not a GeoJSON Feature"),
    ({"type": "FeatureCollection", "features": {"a": 1}}, "must be a list"),
    ({"type": "Feature", "properties": "x", "geometry": {"type": "Polygon", "coordinates": _SQ}}, "properties"),
    ({"type": "Feature", "properties": {}, "geometry": None}, "no geometry"),
    ({"type": "Polygon", "coordinates": _SQ, "crs": "EPSG:4326"}, "malformed 'crs'"),
    ({"type": "Polygon", "coordinates": _SQ, "crs": {"type": "name", "properties": "x"}}, "malformed 'crs'"),
    ([], "GeoJSON object"),
])
def test_malformed_aoi_gives_one_line_error(tmp_path, data, match):
    p = tmp_path / "bad.geojson"
    p.write_text(json.dumps(data))
    with pytest.raises(PipelineError, match=match):
        load_aoi(p)


def test_malformed_aoi_through_cli_is_one_log_line(tmp_path, caplog):
    from pipeline import run

    p = tmp_path / "bad.geojson"
    p.write_text(json.dumps({"type": "FeatureCollection", "features": ["x"]}))
    assert run.main(["--aoi", str(p), "--before", "2023-06-01/2023-08-31", "--after", "2024-06-01/2024-08-31"]) == 2
    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert len(errors) == 1 and errors[0].exc_info is None


def test_swapped_coordinates_are_refused_unless_allowed(tmp_path):
    # Tashkent-area square with lon/lat swapped: lon 41.6, lat 69.9
    path = _write(tmp_path, _square(41.6, 69.9, 0.02), name="swapped.geojson")
    with pytest.raises(PipelineError, match="swapped coordinates.*--allow-outside-region"):
        load_aoi(path)
    allowed = load_aoi(path, allow_outside_region=True)
    assert len(allowed.warnings) == 1 and "swapped" in allowed.warnings[0]
    normal = load_aoi(_write(tmp_path, _square(69.9, 41.6, 0.02), name="ok.geojson"))
    assert normal.warnings == ()


def test_cli_outside_region_flag(tmp_path, caplog):
    from pipeline import run

    path = _write(tmp_path, _square(41.6, 69.9, 0.02), name="swapped.geojson")
    code = run.main(["--aoi", str(path), "--before", "2023-06-01/2023-08-31", "--after", "2024-06-01/2024-08-31",
                     "--source", "local", "--inputs-dir", str(tmp_path / "none")])
    assert code == 2 and "--allow-outside-region" in caplog.text
    caplog.clear()
    code = run.main(["--aoi", str(path), "--before", "2023-06-01/2023-08-31", "--after", "2024-06-01/2024-08-31",
                     "--source", "local", "--inputs-dir", str(tmp_path / "none"), "--allow-outside-region"])
    assert code == 2 and "Local inputs folder not found" in caplog.text  # got past the AOI check


def test_aoi_file_with_utf8_bom(tmp_path):
    p = tmp_path / "bom.geojson"
    p.write_bytes("﻿".encode("utf-8") + json.dumps({"type": "Feature", "properties": {"name": "bom"},
                                                 "geometry": _square(69.9, 41.6, 0.02)}).encode())
    assert load_aoi(p).name == "bom"
