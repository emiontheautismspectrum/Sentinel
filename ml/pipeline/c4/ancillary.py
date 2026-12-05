"""Context data for the presumed cause: NASA FIRMS hotspots and OSM roads / protected areas.

Both are optional. Any failure (no FIRMS_MAP_KEY, network, HTTP error, bad answer)
is logged in one line and the run continues with firms_checked = false or
roads_checked = false; nothing here may stop the pipeline. Answers are cached in
data/cache/c4/ (FIRMS per source and chunk of up to FIRMS_MAX_DAYS days, OSM per query), so reruns do not
download again. The FIRMS key is never logged: requests errors carry the URL, so
only the exception class is reported.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import time
import logging
import os
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import requests
import shapely
from pyproj import Transformer
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.ops import linemerge, polygonize, unary_union

from .. import config

log = logging.getLogger(__name__)
USER_AGENT = "sentinel-c4-forest-loss-pipeline (research; python-requests)"


@dataclass
class Hotspots:
    checked: bool
    points_utm: list[Point]
    dates: list[date]
    note: str = ""


def _bbox_str(bbox_wgs84) -> str:
    w, s, e, n = bbox_wgs84
    return f"{w:.4f},{s:.4f},{e:.4f},{n:.4f}"


class _FirmsLimit(Exception):
    """FIRMS refused a request because the key is over its transaction limit."""


def _firms_status(key: str) -> tuple[int, int]:
    """(current transactions, limit) of the key; the status call itself is not a data request."""
    r = requests.get(config.FIRMS_STATUS_URL.format(key=key), timeout=60, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    d = r.json()
    try:
        cur, lim = int(d.get("current_transactions") or 0), int(d.get("transaction_limit") or 0)
    except (AttributeError, TypeError, ValueError):
        raise RuntimeError("FIRMS key status: unexpected answer") from None
    if lim <= 0:  # an error object (e.g. a revoked key) instead of the status
        raise RuntimeError("FIRMS key status has no transaction limit (Invalid MAP_KEY?)")
    return cur, lim


def _room(cur: int, lim: int) -> int:
    return int((lim - cur - config.FIRMS_MARGIN) // config.FIRMS_COST_PER_REQUEST)


def _fetch_within_budget(key: str, todo: list, fetch, is_done) -> None:
    """Run fetch(chunk) for every chunk with not is_done(chunk), in batches that fit the key's free transactions.

    Before each batch the key status is read; while fewer than FIRMS_COST_PER_REQUEST x 1
    transactions (plus FIRMS_MARGIN) are free, wait FIRMS_LIMIT_WAIT_S without sending data
    requests. A batch stops at its first error (unstarted requests are cancelled; the pool waits
    for the running ones). After a refusal for the limit the chunks not yet done go back. A
    refusal while the status read just after it still shows free transactions, three times in a
    row, means the key itself is invalid; a full status resets that count (the key is counted).
    """
    from concurrent.futures import ThreadPoolExecutor

    deadline = time.monotonic() + config.FIRMS_LIMIT_MAX_WAIT_S
    refused_with_room, said = 0, False
    todo = [c for c in todo if not is_done(c)]
    while todo:
        cur, lim = _firms_status(key)
        room = _room(cur, lim)
        if room <= 0:
            refused_with_room = 0
            if time.monotonic() > deadline:
                raise RuntimeError(f"FIRMS transaction limit: still {cur} of {lim} used after waiting")
            if not said:
                log.info("FIRMS: %d of %d transactions used; waiting for the 10-minute window (%d requests left)",
                         cur, lim, len(todo))
                said = True
            time.sleep(config.FIRMS_LIMIT_WAIT_S)
            continue
        said = False
        limited = False
        with ThreadPoolExecutor(max_workers=config.FIRMS_WORKERS) as ex:
            futs = [ex.submit(fetch, c) for c in todo[:room]]
            try:
                for f in futs:
                    f.result()
            except _FirmsLimit:
                limited = True
            finally:
                for f in futs:
                    f.cancel()
        # the pool has waited for the requests that were running: a chunk is done when its answer is cached
        todo = [c for c in todo if not is_done(c)]
        if limited:
            if _room(*_firms_status(key)) > 0:
                refused_with_room += 1
                if refused_with_room >= 3:
                    raise RuntimeError("FIRMS refused requests three times although the key status shows free "
                                       "transactions: Invalid MAP_KEY")
            else:
                refused_with_room = 0
            log.info("FIRMS refused a request (limit); %d requests left", len(todo))
            time.sleep(config.FIRMS_LIMIT_WAIT_S)
        else:
            refused_with_room = 0
        log.info("FIRMS: %d requests left", len(todo))


def firms_hotspots(bbox_wgs84, start: date, end: date, epsg: int, enabled: bool = True,
                   cache_dir: Path = config.C4_CACHE_DIR) -> Hotspots:
    """MODIS + VIIRS hotspots in the bbox between start and end (inclusive)."""
    key = (os.environ.get("FIRMS_MAP_KEY") or "").strip()
    if not enabled:
        return Hotspots(False, [], [], "FIRMS disabled (--no-firms)")
    if not key:
        log.warning("FIRMS_MAP_KEY is not set: fire hotspots are not checked (firms_checked = false).")
        return Hotspots(False, [], [], "FIRMS_MAP_KEY not set")
    to_utm = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    area = _bbox_str(bbox_wgs84)
    pts, dates = [], []
    folder = cache_dir / "firms" / hashlib.sha256(area.encode()).hexdigest()[:12]
    folder.mkdir(parents=True, exist_ok=True)
    chunks = []
    for source in config.FIRMS_SOURCES:
        day = start
        while day <= end:
            days = min(config.FIRMS_MAX_DAYS, (end - day).days + 1)
            chunks.append((source, day, days))
            day += timedelta(days=days)

    def cache_of(chunk) -> Path:
        source, day, days = chunk
        return folder / f"{source}_{day.isoformat()}_{days}.csv"

    def fetch(chunk) -> None:
        source, day, days = chunk
        url = config.FIRMS_AREA_URL.format(key=key, source=source, area=area, days=days, date=day.isoformat())
        r = requests.get(url, timeout=120, headers={"User-Agent": USER_AGENT})
        low = r.text.lower()
        if r.status_code == 200 and low.startswith("latitude"):
            text = r.text
        elif r.status_code == 200 and r.text.strip() == "":
            text = ""
        elif "transaction limit" in low or "invalid map_key" in low:
            raise _FirmsLimit(f"{source} {day}")  # a key over its limit is also answered "Invalid MAP_KEY"
        else:  # the API explains errors in plain text; the key never appears in it, but redact anyway
            why = " ".join(r.text.replace(key, "***").split())[:120]
            raise RuntimeError(f"{source} {day}: HTTP {r.status_code}: {why or 'unexpected answer'}")
        cache_of(chunk).write_text(text, encoding="utf-8")

    try:
        _fetch_within_budget(key, chunks, fetch, lambda c: cache_of(c).exists())
        texts = [cache_of(c).read_text(encoding="utf-8") for c in chunks]
        for text in texts:
            for row in csv.DictReader(io.StringIO(text)):
                d = date.fromisoformat(row["acq_date"])
                if start <= d <= end:
                    x, y = to_utm.transform(float(row["longitude"]), float(row["latitude"]))
                    pts.append(Point(x, y))
                    dates.append(d)
    except Exception as exc:  # noqa: BLE001 - nothing here may stop the pipeline; RuntimeError texts are key-free
        msg = str(exc) if type(exc) is RuntimeError else exc.__class__.__name__
        log.warning("FIRMS request failed (%s): fire hotspots are not checked (firms_checked = false).", msg)
        return Hotspots(False, [], [], f"FIRMS request failed ({msg})")
    log.info("FIRMS: %d hotspots %s..%s (%d requests of <= %d days, %s)", len(pts), start, end, len(chunks),
             config.FIRMS_MAX_DAYS, ", ".join(config.FIRMS_SOURCES))
    return Hotspots(True, pts, dates)


def count_hotspots(poly_utm, hs: Hotspots, start: date, end: date, radius_m: float) -> int | None:
    if not hs.checked:
        return None
    zone = poly_utm.buffer(radius_m)
    return sum(1 for p, d in zip(hs.points_utm, hs.dates) if start <= d <= end and zone.contains(p))


def _overpass(query: str, cache: Path) -> dict:
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    last: Exception | None = None
    data = None
    for url in config.OVERPASS_URLS:  # public instances; busy ones answer 429 or 504
        for attempt in range(config.OVERPASS_ATTEMPTS):
            try:
                r = requests.post(url, data={"data": query}, timeout=config.OVERPASS_TIMEOUT_S + 60,
                                  headers={"User-Agent": USER_AGENT})
                if r.status_code in (429, 502, 503, 504):
                    raise requests.HTTPError(f"HTTP {r.status_code}", response=r)
                r.raise_for_status()
                data = r.json()
                break
            except (requests.RequestException, ValueError) as exc:
                last = exc
                log.info("Overpass %s attempt %d: %s", url.split("/")[2], attempt + 1, exc.__class__.__name__)
                time.sleep(config.OVERPASS_RETRY_S * (attempt + 1))
        if data is not None:
            break
    if data is None:
        raise last if last else ValueError("Overpass: no answer")
    if "elements" not in data:
        raise ValueError("Overpass answer without elements")
    if data.get("remark") and "error" in data["remark"].lower():
        raise ValueError(f"Overpass: {data['remark'][:120]}")
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(data), encoding="utf-8")
    return data


@dataclass
class Roads:
    checked: bool
    tree: shapely.STRtree | None
    n: int
    note: str = ""

    def distance(self, poly_utm) -> float | None:
        if not self.checked:
            return None
        if self.tree is None or self.n == 0:
            return float("inf")
        _, dist = self.tree.query_nearest(poly_utm, return_distance=True, all_matches=False)
        return float(dist[0]) if len(dist) else float("inf")


def osm_roads(bbox_wgs84, epsg: int, enabled: bool = True, cache_dir: Path = config.C4_CACHE_DIR) -> Roads:
    """All OSM ways tagged highway=* (roads, tracks, paths) in the bbox, as UTM lines."""
    if not enabled:
        return Roads(False, None, 0, "OSM disabled")
    w, s, e, n = bbox_wgs84
    q = f'[out:json][timeout:{config.OVERPASS_TIMEOUT_S}];way["highway"]({s:.4f},{w:.4f},{n:.4f},{e:.4f});out geom;'
    cache = cache_dir / "osm" / f"roads_{hashlib.sha256(q.encode()).hexdigest()[:12]}.json"
    try:
        data = _overpass(q, cache)
    except (requests.RequestException, ValueError) as exc:
        log.warning("Overpass roads failed (%s): roads not checked (roads_checked = false).", exc.__class__.__name__)
        return Roads(False, None, 0, f"Overpass failed ({exc.__class__.__name__})")
    to_utm = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    lines = []
    for el in data["elements"]:
        g = el.get("geometry") or []
        if el.get("type") == "way" and len(g) >= 2:
            xs, ys = to_utm.transform([p["lon"] for p in g], [p["lat"] for p in g])
            lines.append(LineString(zip(xs, ys)))
    log.info("OSM: %d highway ways", len(lines))
    return Roads(True, shapely.STRtree(lines) if lines else None, len(lines))


@dataclass
class ForestUnit:
    name: str
    kind: str
    geometry_utm: Polygon | MultiPolygon
    osm_id: str


def osm_protected_areas(bbox_wgs84, epsg: int, cache_dir: Path = config.C4_CACHE_DIR) -> tuple[list[ForestUnit], str]:
    """Protected areas (national parks, reserves) from OSM; ([], note) on failure."""
    w, s, e, n = bbox_wgs84
    b = f"({s:.4f},{w:.4f},{n:.4f},{e:.4f})"
    q = (f'[out:json][timeout:{config.OVERPASS_TIMEOUT_S}];('
         f'relation["boundary"~"^(protected_area|national_park)$"]{b};way["boundary"~"^(protected_area|national_park)$"]{b};'
         f'relation["leisure"="nature_reserve"]{b};way["leisure"="nature_reserve"]{b};);out geom;')
    cache = cache_dir / "osm" / f"protected_{hashlib.sha256(q.encode()).hexdigest()[:12]}.json"
    try:
        data = _overpass(q, cache)
    except (requests.RequestException, ValueError) as exc:
        return [], f"Overpass protected areas failed ({exc.__class__.__name__})"
    to_utm = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)

    def line(geom):
        xs, ys = to_utm.transform([p["lon"] for p in geom], [p["lat"] for p in geom])
        return LineString(zip(xs, ys))

    units = []
    for el in data["elements"]:
        tags = el.get("tags") or {}
        name = tags.get("name:en") or tags.get("name") or f"unnamed protected area (OSM {el['type']} {el['id']})"
        kind = tags.get("protect_class") and f"protect_class {tags['protect_class']}" or tags.get("boundary") or tags.get("leisure", "")
        try:
            if el["type"] == "way":
                g = el.get("geometry") or []
                if len(g) < 4:
                    continue
                poly = Polygon(line(g).coords)
            else:
                outer = [line(m["geometry"]) for m in el.get("members", []) if m.get("type") == "way"
                         and m.get("role") in ("outer", "") and len(m.get("geometry") or []) >= 2]
                inner = [line(m["geometry"]) for m in el.get("members", []) if m.get("type") == "way"
                         and m.get("role") == "inner" and len(m.get("geometry") or []) >= 2]
                polys = list(polygonize(linemerge(outer))) if outer else []
                if not polys:
                    continue
                poly = unary_union(polys)
                holes = list(polygonize(linemerge(inner))) if inner else []
                if holes:
                    poly = poly.difference(unary_union(holes))
            poly = poly.buffer(0)
            if poly.is_empty or poly.area < 1e4:
                continue
            units.append(ForestUnit(str(name), str(kind), poly, f"{el['type']}/{el['id']}"))
        except (ValueError, shapely.errors.GEOSException):
            continue
    return units, f"{len(units)} OSM protected area(s)"

