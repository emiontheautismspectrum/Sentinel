"""FIRMS cause classification: windows, filtering, fire/logging decision, failure handling."""
from datetime import date

import pytest

import firms

SQUARE = {"type": "Polygon", "coordinates": [[[71.50, 40.80], [71.51, 40.80], [71.51, 40.81], [71.50, 40.81], [71.50, 40.80]]]}
FEATURE = {"type": "Feature", "geometry": SQUARE, "properties": {"area_ha": 5}}


def test_windows_cover_range_in_chunks_of_five():
    w = firms._windows(date(2024, 7, 1), date(2024, 7, 12))
    assert w == [(date(2024, 7, 1), 5), (date(2024, 7, 6), 5), (date(2024, 7, 11), 2)]
    assert firms._windows(date(2024, 7, 1), date(2024, 7, 1)) == [(date(2024, 7, 1), 1)]


def test_classify_fire_near_and_logging_far():
    near = firms.Point(71.512, 40.805)  # ~170 m east of the polygon
    far = firms.Point(71.60, 40.90)
    assert firms.classify([FEATURE], [near, far]) == ["fire"]
    assert firms.classify([FEATURE], [far]) == ["logging"]
    assert firms.classify([FEATURE], []) == ["logging"]


def test_no_key_leaves_cause_unknown_with_warning():
    causes, warns = firms.causes_for_result(None, [FEATURE], "2023-06-01/2023-08-31", "2024-06-01/2024-08-31")
    assert causes == [None] and "FIRMS_MAP_KEY" in warns[0]


def test_no_polygons_needs_no_firms():
    assert firms.causes_for_result("k", [], "2023-06-01/2023-08-31", "2024-06-01/2024-08-31") == ([], [])


def test_failure_leaves_cause_unknown(monkeypatch):
    def boom(*a, **k):
        raise firms.FirmsError("quota")

    monkeypatch.setattr(firms, "fetch_fires", boom)
    causes, warns = firms.causes_for_result("k", [FEATURE], "2023-06-01/2023-08-31", "2024-06-01/2024-08-31")
    assert causes == [None] and "unavailable" in warns[0]


def test_fetch_filters_type_confidence_and_dedupes(monkeypatch):
    header = "latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,instrument,confidence,version,bright_ti5,frp,daynight,type\n"
    rows = (
        "40.805,71.512,330,0.4,0.4,2024-07-02,817,N,VIIRS,n,2,300,4,D,0\n"      # kept
        "40.806,71.513,330,0.4,0.4,2024-07-02,817,N,VIIRS,l,2,300,4,D,0\n"      # low confidence
        "40.807,71.514,330,0.4,0.4,2024-07-02,817,N,VIIRS,h,2,300,4,D,2\n"      # static source
    )

    def fake_get(url):
        if "data_availability" in url:
            product = url.rsplit("/", 1)[1]
            return f"data_id,min_date,max_date\n{product},2012-01-20,2026-08-31\n"
        return header + rows

    monkeypatch.setattr(firms, "_get", fake_get)
    fires = firms.fetch_fires("k", (71.4, 40.7, 71.6, 40.9), date(2024, 7, 1), date(2024, 7, 5))
    assert len(fires) == 1 and (fires[0].x, fires[0].y) == (71.512, 40.805)


def test_error_text_from_service_raises(monkeypatch):
    class R:
        status_code, text = 200, "Invalid MAP_KEY."

    monkeypatch.setattr(firms.requests, "get", lambda *a, **k: R())
    with pytest.raises(firms.FirmsError):
        firms._get("http://x")
