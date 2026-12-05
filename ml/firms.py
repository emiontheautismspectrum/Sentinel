"""Loss cause from NASA FIRMS active fires (VIIRS 375 m).

A loss polygon gets cause="fire" when a vegetation-fire detection lies within
FIRE_BUFFER_DEG of it during the change window (end of the "before" period ->
end of the "after" period). Every other polygon gets cause="logging".

If FIRMS cannot be reached (no key, network, quota) the cause stays unknown
(None) and the caller adds a warning: we never claim "logging" without having
checked for fires.
"""
from __future__ import annotations

import csv
import io
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import requests
from shapely.geometry import Point, shape
from shapely.strtree import STRtree

log = logging.getLogger("firms")

BASE = "https://firms.modaps.eosdis.nasa.gov/api"
PRODUCTS = ("VIIRS_SNPP_SP", "VIIRS_SNPP_NRT")  # archive (standard processing), then near-real-time
WINDOW_DAYS = 5  # FIRMS area API accepts a day range of 1..5
FIRE_BUFFER_DEG = 0.004  # ~400 m: one VIIRS pixel plus geolocation error
VEGETATION_FIRE = "0"  # VIIRS `type`: 0 presumed vegetation fire (1 volcano, 2 static land source, 3 offshore)
MIN_CONFIDENCE = {"n", "h"}  # drop low-confidence detections
TIMEOUT_S = 30
RETRIES = 3


class FirmsError(Exception):
    """FIRMS could not be queried; the cause of the loss stays unknown."""


def _get(url: str) -> str:
    last: Exception | None = None
    for _ in range(RETRIES):
        try:
            r = requests.get(url, timeout=TIMEOUT_S)
            if r.status_code == 200:
                text = r.text
                # The service answers 200 with a plain message on bad key / quota / range errors.
                if text.lstrip().lower().startswith(("invalid", "you have exceeded", "error", "{")):
                    raise FirmsError(text.strip()[:200])
                return text
            last = FirmsError(f"HTTP {r.status_code}")
        except requests.RequestException as exc:
            last = exc
    raise FirmsError(f"FIRMS request failed: {last}")


def availability(key: str) -> dict[str, tuple[date, date]]:
    """{product: (first day, last day)} of the data FIRMS has for the products we use."""
    out: dict[str, tuple[date, date]] = {}
    for p in PRODUCTS:
        text = _get(f"{BASE}/data_availability/csv/{key}/{p}")
        for row in csv.DictReader(io.StringIO(text)):
            out[row["data_id"]] = (date.fromisoformat(row["min_date"]), date.fromisoformat(row["max_date"]))
    return out


def _windows(start: date, end: date) -> list[tuple[date, int]]:
    """Split [start, end] (inclusive) into (first_day, n_days<=5) windows."""
    out, d = [], start
    while d <= end:
        n = min(WINDOW_DAYS, (end - d).days + 1)
        out.append((d, n))
        d += timedelta(days=n)
    return out


def fetch_fires(key: str, bbox: tuple[float, float, float, float], start: date, end: date) -> list[Point]:
    """Vegetation-fire detections inside bbox (west, south, east, north) between start and end."""
    if end < start:
        return []
    avail = availability(key)
    jobs: list[tuple[str, date, int]] = []
    for product in PRODUCTS:
        if product not in avail:
            continue
        lo, hi = max(start, avail[product][0]), min(end, avail[product][1])
        jobs += [(product, d, n) for d, n in _windows(lo, hi)] if lo <= hi else []

    w, s, e, n_ = bbox

    def one(job: tuple[str, date, int]) -> list[tuple[str, str, str, str, str]]:
        product, day, days = job
        text = _get(f"{BASE}/area/csv/{key}/{product}/{w:.5f},{s:.5f},{e:.5f},{n_:.5f}/{days}/{day.isoformat()}")
        rows = []
        for r in csv.DictReader(io.StringIO(text)):
            if r.get("type", VEGETATION_FIRE) == VEGETATION_FIRE and r.get("confidence", "n").lower() in MIN_CONFIDENCE:
                rows.append((r["latitude"], r["longitude"], r["acq_date"], r["acq_time"], r.get("satellite", "")))
        return rows

    seen: set[tuple[str, str, str, str, str]] = set()
    with ThreadPoolExecutor(max_workers=6) as pool:
        for rows in pool.map(one, jobs):
            seen.update(rows)  # the SP and NRT ranges may overlap
    log.info("FIRMS: %d fire detections in %d requests", len(seen), len(jobs))
    return [Point(float(lon), float(lat)) for lat, lon, *_ in seen]


def classify(features: list[dict], fires: list[Point]) -> list[str]:
    """Cause per polygon feature: 'fire' if a detection is within FIRE_BUFFER_DEG, else 'logging'."""
    if not fires:
        return ["logging"] * len(features)
    tree = STRtree(fires)
    causes = []
    for feat in features:
        zone = shape(feat["geometry"]).buffer(FIRE_BUFFER_DEG)
        hit = len(tree.query(zone, predicate="intersects")) > 0
        causes.append("fire" if hit else "logging")
    return causes


def causes_for_result(key: str | None, features: list[dict], before: str, after: str) -> tuple[list[str | None], list[str]]:
    """(cause per feature, warnings). `before`/`after` are 'YYYY-MM-DD/YYYY-MM-DD'."""
    unknown: list[str | None] = [None] * len(features)
    if not features:
        return [], []
    if not key:
        return unknown, ["FIRMS_MAP_KEY is not set: loss cause (fire/logging) was not determined."]
    try:
        start = date.fromisoformat(before.split("/")[1]) + timedelta(days=1)
        end = date.fromisoformat(after.split("/")[1])
        minx = min(shape(f["geometry"]).bounds[0] for f in features) - FIRE_BUFFER_DEG
        miny = min(shape(f["geometry"]).bounds[1] for f in features) - FIRE_BUFFER_DEG
        maxx = max(shape(f["geometry"]).bounds[2] for f in features) + FIRE_BUFFER_DEG
        maxy = max(shape(f["geometry"]).bounds[3] for f in features) + FIRE_BUFFER_DEG
        fires = fetch_fires(key, (minx, miny, maxx, maxy), start, end)
        return list(classify(features, fires)), []
    except FirmsError as exc:
        log.warning("FIRMS unavailable: %s", exc)
        return unknown, [f"NASA FIRMS was unavailable, loss cause was not determined ({exc})."]
