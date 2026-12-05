"""Seasonal (July-August) median composites per year from CDSE openEO, cached on disk.

Unlike pipeline.run (one GeoTIFF per date, composited locally), districts are far
too large to download every scene, so the composite is made on the backend. One
batch job per year:

    load_collection(SENTINEL2_L2A, bbox of the domain (UTM), [Y-07-01, Y-09-01),
                    B02 B03 B04 B08 B11 B12 SCL, max_cloud_cover=80)
    -> resample_spatial(10 m, UTM zone of the area, nearest)        (as pipeline.run)
    -> filter_spatial(domain cells of each 10 km tile)             (only the forest domain is loaded)
    -> mask(SCL not in {2, 4, 5, 6, 7})        (= config.SCL_INVALID_CLASSES removed, as pipeline.run)
    -> reduce_dimension(t, median)  +  COUNT = number of SCL-clear observations
    -> GTiff, one file per tile (sample_by_feature)

The median of the SCL-clear observations is the same reduction as
processing/composite.py. Reflectance = DN x 0.0001; the CDSE collection metadata
states offset 0 (the backend removes the baseline >= 04.00 BOA_ADD_OFFSET). The
per-scene offset checks of the local path cannot run on a backend composite, so
series.py checks the plausibility of the composite over tree cover instead.

Composites are cached per tile under data/cache/c4/composites/<area key>/<season>/<year>/
<tile_id>.tif, listed in tiles.json with the tile geometry hash, plus every job's id,
credits, usage and timings. Reruns request only the missing tiles.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import Resampling, reproject

from .. import config
from ..aoi import Grid
from ..errors import PipelineError
from ..period import Period
from .area import StudyArea, Tile

log = logging.getLogger(__name__)

BANDS_OUT = config.S2_SPECTRAL_BANDS + ("COUNT",)
VALID_SCL = tuple(c for c in range(12) if c not in config.SCL_INVALID_CLASSES)  # (2, 4, 5, 6, 7)
CUBE_VERSION = "c4composite_v1"  # part of the cache key: change it when the process graph changes


def season_period(year: int, season: tuple[str, str] = config.C4_SEASON) -> Period:
    (m0, d0), (m1, d1) = (tuple(int(x) for x in s.split("-")) for s in season)
    return Period(date(year, m0, d0), date(year, m1, d1))


def season_tag(season: tuple[str, str]) -> str:
    return f"{season[0].replace('-', '')}_{season[1].replace('-', '')}"


def year_dir(area: StudyArea, year: int, season: tuple[str, str], cache_dir: Path = config.C4_CACHE_DIR) -> Path:
    url = os.environ.get("OPENEO_URL") or config.OPENEO_URL
    payload = json.dumps({"area": area.key(), "collection": config.S2_COLLECTION, "bands": list(config.S2_ALL_BANDS),
                          "cloud": config.S2_MAX_SCENE_CLOUD_COVER, "valid_scl": VALID_SCL, "url": url,
                          "cube": CUBE_VERSION}, sort_keys=True)
    key = hashlib.sha256(payload.encode()).hexdigest()[:16]
    return cache_dir / "composites" / f"{area.name}_{key}" / season_tag(season) / str(year)


def _geom_hash(feature: dict) -> str:
    return hashlib.sha256(json.dumps(feature["geometry"], sort_keys=True).encode()).hexdigest()[:16]


def _manifest(folder: Path) -> dict:
    f = folder / "tiles.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"tiles": {}, "jobs": []}


def _write_manifest(folder: Path, man: dict) -> None:
    tmp = folder / "tiles.json.part"
    tmp.write_text(json.dumps(man, indent=1), encoding="utf-8")
    os.replace(tmp, folder / "tiles.json")


def missing_features(folder: Path, features_fc: dict) -> list[dict]:
    """Features (tiles) of the request that are not cached with the same geometry."""
    done = _manifest(folder)["tiles"]
    return [f for f in features_fc["features"]
            if done.get(f["properties"]["tile_id"], {}).get("geom") != _geom_hash(f)]


def connect(non_interactive: bool = True):
    """Authenticated openEO connection without ever prompting in non-interactive mode.

    Order: client credentials (OPENEO_AUTH_CLIENT_ID + _SECRET) -> the refresh token
    stored by an earlier browser login (no prompt) -> device login (interactive only).
    """
    import openeo
    from openeo.rest import OpenEoApiError, OpenEoClientException

    url = os.environ.get("OPENEO_URL") or config.OPENEO_URL
    cid = (os.environ.get("OPENEO_AUTH_CLIENT_ID") or "").strip()
    secret = (os.environ.get("OPENEO_AUTH_CLIENT_SECRET") or "").strip()
    if bool(cid) != bool(secret):
        raise PipelineError("openEO client credentials are half-set; set both OPENEO_AUTH_CLIENT_ID and _SECRET, or neither.")
    try:
        con = openeo.connect(url)
        if cid:
            con.authenticate_oidc_client_credentials()
            return con
        try:
            con.authenticate_oidc_refresh_token()
            return con
        except (OpenEoClientException, OpenEoApiError) as exc:
            if non_interactive:
                raise PipelineError(
                    "No openEO client credentials and no usable stored refresh token "
                    f"({exc.__class__.__name__}); log in once with --interactive or set "
                    "OPENEO_AUTH_CLIENT_ID/_SECRET in ml/.env."
                ) from None
        con.authenticate_oidc()
        return con
    except (OpenEoClientException, OpenEoApiError) as exc:
        raise PipelineError(f"openEO authentication with {url} failed: {exc}") from None
    except OSError as exc:
        raise PipelineError(f"Cannot reach the openEO backend {url}: {exc}") from None


def build_cube(con, area: StudyArea, bbox: tuple[float, float, float, float], period: Period, features_fc: dict):
    left, bottom, right, top = bbox
    cube = con.load_collection(
        config.S2_COLLECTION,
        spatial_extent={"west": left, "south": bottom, "east": right, "north": top, "crs": area.epsg},
        temporal_extent=[period.start.isoformat(), period.end_exclusive.isoformat()],
        bands=list(config.S2_ALL_BANDS),
        max_cloud_cover=config.S2_MAX_SCENE_CLOUD_COVER,
    )
    cube = cube.resample_spatial(resolution=config.PIXEL_SIZE_M, projection=area.epsg, method="near")
    cube = cube.filter_spatial(features_fc)
    scl = cube.band(config.S2_SCL_BAND)
    valid = scl == VALID_SCL[0]
    for c in VALID_SCL[1:]:
        valid = valid | (scl == c)
    spectral = cube.filter_bands(list(config.S2_SPECTRAL_BANDS)).mask(~valid)
    comp = spectral.reduce_dimension(dimension="t", reducer="median")
    count = valid.reduce_dimension(dimension="t", reducer="sum").add_dimension(name="bands", label="COUNT", type="bands")
    return comp.merge_cubes(count)


@dataclass
class YearResult:
    year: int
    folder: Path
    meta: dict  # {"files": [...], "jobs": [...]}


def _bounds_of(path: Path) -> dict:
    with rasterio.open(path) as src:
        return {"file": path.name, "bounds": list(src.bounds), "crs": src.crs.to_epsg(), "count": src.count,
                "descriptions": list(src.descriptions)}


def _job_info(job) -> dict:
    try:
        d = job.describe()
    except Exception as exc:  # metadata is best effort
        return {"describe_error": str(exc)[:200]}
    return {k: d.get(k) for k in ("id", "status", "created", "updated", "costs", "usage") if k in d}


def load_year(folder: Path, year: int) -> YearResult:
    man = _manifest(folder)
    files = [v["meta"] for v in man["tiles"].values() if v.get("meta")]
    return YearResult(year, folder, {"files": files, "jobs": man["jobs"]})


def bbox_of(features: list[dict], epsg: int) -> tuple[float, float, float, float]:
    from pyproj import Transformer
    from shapely.geometry import shape as _shape

    to_utm = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    xs, ys = [], []
    for f in features:
        b = _shape(f["geometry"]).bounds
        x, y = to_utm.transform([b[0], b[2], b[0], b[2]], [b[1], b[1], b[3], b[3]])
        xs += list(x)
        ys += list(y)
    pad = 2 * config.PIXEL_SIZE_M
    return (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)


def fetch_year(con, area: StudyArea, features_fc: dict, year: int, season: tuple[str, str],
               folder: Path, label: str = "") -> dict | None:
    """One batch job for the tiles of `features_fc` not cached yet; returns its job record (None if all cached)."""
    from openeo.rest import JobFailedException, OpenEoApiError, OpenEoClientException

    todo = missing_features(folder, features_fc)
    if not todo:
        return None
    fc = {"type": "FeatureCollection", "features": todo}
    period = season_period(year, season)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder.with_name(f"{folder.name}.partial-{os.getpid()}-{threading.get_ident()}")
    shutil.rmtree(tmp, ignore_errors=True)
    t0 = time.perf_counter()
    job = None
    try:
        cube = _retry_429(lambda: build_cube(con, area, bbox_of(todo, area.epsg), period, fc))
        job = _retry_429(lambda: cube.create_job(
            out_format="GTiff", title=f"sentinel-c4 {area.name} {period.label} {label}".strip(), validate=False,
            sample_by_feature=True, feature_id_property="tile_id", filename_prefix=f"c4_{area.name}_{year}"))
        _retry_429(job.start)
        log.info("openEO job %s started: %s %s, %d tile(s)", job.job_id, area.name, period.label, len(todo))
        _wait(job)
        tmp.mkdir(parents=True)
        _retry_429(lambda: job.get_results().download_files(tmp))
    except JobFailedException as exc:
        try:
            for entry in list(job.logs(level="error"))[:5]:
                log.warning("openEO job %s: %s", job.job_id, entry.get("message"))
        except Exception:  # logs are best effort
            pass
        raise PipelineError(f"openEO job for {area.name} {period.label} failed: {exc}") from None
    except (OpenEoClientException, OpenEoApiError) as exc:
        raise PipelineError(f"openEO request for {area.name} {period.label} failed: {exc}") from None
    except OSError as exc:
        raise PipelineError(f"Network error for {area.name} {period.label}: {exc}") from None
    record = {"job": _job_info(job), "wall_seconds": round(time.perf_counter() - t0, 1), "tiles": len(todo),
              "label": label, "period": period.label}
    with _LOCK:
        man = _manifest(folder)
        got = {p.name: p for p in tmp.glob("*.tif")}
        for f in todo:
            tid = f["properties"]["tile_id"]
            name = next((n for n in got if tid in n), None)
            if name is None:  # not recorded, so the next run asks for this tile again
                log.warning("%s %s: the backend returned no GeoTIFF for tile %s", area.name, period.label, tid)
                continue
            dst = folder / f"{tid}.tif"
            os.replace(got[name], dst)
            man["tiles"][tid] = {"geom": _geom_hash(f), "meta": _bounds_of(dst)}
        man["jobs"].append(record)
        _write_manifest(folder, man)
    shutil.rmtree(tmp, ignore_errors=True)
    if not any((man["tiles"].get(f["properties"]["tile_id"]) or {}).get("meta") for f in todo):
        raise PipelineError(f"{area.name} {period.label}: the backend returned no GeoTIFF for any tile.")
    return record


_LOCK = threading.Lock()
# CDSE answers 429 ("Too Many Requests", "max connections reached") when too many
# jobs or requests run at once; in tests on 2026-12-05 two batch jobs ran in parallel.
MAX_PARALLEL_JOBS = 2
RETRY_429_S = 30.0
RETRY_429_MAX_S = 3 * 3600.0
POLL_S = 30.0
JOB_MAX_WAIT_S = 3 * 3600.0  # a job still queued or running after this is given up (the run fails, cache kept)


def _is_429(exc: Exception) -> bool:
    code = getattr(exc, "http_status_code", None)
    if code is not None:
        return code == 429
    msg = str(exc)
    return msg.startswith("[429]") or "Too Many Requests" in msg


def _retry_429(call):
    """Run an openEO request, waiting while the backend answers 429 (up to RETRY_429_MAX_S).

    A 429 without a JSON body arrives as OpenEoApiPlainError, the parent of
    OpenEoApiError, so the common base OpenEoRestError is caught.
    """
    from openeo.rest import OpenEoRestError

    t0 = time.monotonic()
    while True:
        try:
            return call()
        except OpenEoRestError as exc:
            if not _is_429(exc) or time.monotonic() - t0 > RETRY_429_MAX_S:
                raise
            time.sleep(RETRY_429_S)


def _wait(job) -> None:
    """Poll the job status every POLL_S; tolerate 429 and short network failures."""
    from openeo.rest import JobFailedException, OpenEoRestError

    failures = 0
    t0 = time.monotonic()
    while True:
        if time.monotonic() - t0 > JOB_MAX_WAIT_S:
            raise PipelineError(f"openEO job {job.job_id} not finished after {JOB_MAX_WAIT_S / 3600:g} h; "
                                "rerun later (finished tiles are cached)")
        try:
            status = job.status()
            failures = 0
        except (OpenEoRestError, OSError) as exc:
            if isinstance(exc, OpenEoRestError) and not _is_429(exc):
                raise
            failures += 1
            if failures > 40:
                raise
            time.sleep(POLL_S)
            continue
        if status == "finished":
            return
        if status in ("error", "canceled"):
            raise JobFailedException(f"Batch job {job.job_id!r} has status {status!r}", job=job)
        time.sleep(POLL_S)


def fetch_years(area: StudyArea, features_fc: dict, years: list[int], season: tuple[str, str],
                non_interactive: bool = True, max_parallel: int = MAX_PARALLEL_JOBS) -> dict[int, YearResult]:
    """All years; cached tiles need no login. Missing tiles of each year run as one batch job, years in parallel."""
    todo = []
    for y in years:
        folder = year_dir(area, y, season)
        if missing_features(folder, features_fc):
            todo.append((y, folder))
        else:
            log.info("composite %s %d: cached", area.name, y)
    if todo:
        con = connect(non_interactive)
        errors: list[str] = []

        def work(item):
            y, folder = item
            try:
                rec = fetch_year(con, area, features_fc, y, season, folder)
                if rec:
                    log.info("composite %s %d: %.0f s, %s credits", area.name, y, rec["wall_seconds"],
                             rec["job"].get("costs"))
            except PipelineError as exc:
                with _LOCK:
                    errors.append(str(exc))

        with ThreadPoolExecutor(max_workers=max(1, min(max_parallel, len(todo)))) as pool:
            list(pool.map(work, todo))
        if errors:
            raise PipelineError(f"{len(errors)} composite job(s) failed (finished tiles are cached; rerun to resume): "
                                + " | ".join(errors[:3]))
    return {y: load_year(year_dir(area, y, season), y) for y in years}


def read_tile(res: YearResult, tile: Tile, area_grid: Grid) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """(bands: reflectance float32, NaN = no clear observation; count uint16) on the tile grid."""
    g = tile.grid(area_grid)
    left, bottom, right, top = g.bounds
    bands = np.full((len(BANDS_OUT), *g.shape), np.nan, dtype=np.float32)
    for f in res.meta["files"]:
        fl, fb, fr, ft = f["bounds"]
        if fl >= right or fr <= left or fb >= top or ft <= bottom:
            continue
        with rasterio.open(res.folder / f["file"]) as src:
            order = _band_order(list(src.descriptions), src.count)
            data = src.read().astype(np.float32)
            nod = src.nodata
            if nod is not None and not np.isnan(nod):
                data[data == nod] = np.nan
            for i, b in enumerate(order):
                dst = np.full(g.shape, np.nan, dtype=np.float32)
                reproject(source=data[b], destination=dst, src_transform=src.transform, src_crs=src.crs,
                          src_nodata=np.nan, dst_transform=g.transform, dst_crs=g.crs, dst_nodata=np.nan,
                          resampling=Resampling.nearest)
                fill = np.isfinite(dst) & ~np.isfinite(bands[i])
                bands[i][fill] = dst[fill]
    count_raw = bands[-1]
    count = np.where(np.isfinite(count_raw), count_raw, 0).astype(np.uint16)
    out = {}
    for i, b in enumerate(config.S2_SPECTRAL_BANDS):
        arr = bands[i] * np.float32(config.S2_DN_SCALE)
        arr[count == 0] = np.nan
        out[b] = arr
    return out, count


def _band_order(descriptions: list, n: int) -> list[int]:
    """Index in the file of each band of BANDS_OUT (by description, else by position)."""
    if n != len(BANDS_OUT):
        raise PipelineError(f"composite file has {n} bands, expected {len(BANDS_OUT)} ({', '.join(BANDS_OUT)})")
    names = [str(d or "") for d in descriptions]
    if all(b in names for b in BANDS_OUT):
        return [names.index(b) for b in BANDS_OUT]
    return list(range(n))
