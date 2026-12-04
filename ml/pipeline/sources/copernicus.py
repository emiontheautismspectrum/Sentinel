"""Sentinel-2 L2A from the Copernicus Data Space Ecosystem (CDSE) openEO backend.

What is requested (standard openEO processes only):
    load_collection(SENTINEL2_L2A, bbox of the pipeline grid in UTM, period,
                    bands B02 B03 B04 B08 B11 B12 SCL, max_cloud_cover)
    -> resample_spatial(10 m, AOI UTM zone, nearest)
    -> save_result(GTiff)  as a batch job: one GeoTIFF per acquisition date
Nearest neighbour puts the 20 m bands (B11, B12, SCL) on the 10 m grid without
inventing new values; SCL is categorical and must not be interpolated anyway.

Cloud masking and compositing run locally (processing/), exactly as for
`local_files`; the downloaded folder is itself a valid `--source local` input.

Authentication (credentials from ml/.env or the environment, never from code):
- OPENEO_AUTH_CLIENT_ID + OPENEO_AUTH_CLIENT_SECRET set -> OIDC client credentials
  flow (non-interactive; optional OPENEO_AUTH_PROVIDER_ID);
- otherwise interactive OIDC: a stored refresh token is used if present, else the
  device code flow prints a login URL. The refresh token is kept by the openeo
  client in its own config folder, so later runs do not ask again;
- non-interactive runs (--non-interactive, the default when stdin is not a TTY)
  never start a login: without both client variables they fail at once.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import time
from datetime import date
from pathlib import Path

from .. import config
from ..aoi import AOI
from ..errors import PipelineError
from ..period import Period
from . import SceneStack
from .local_files import date_from_name, stack_from_files

log = logging.getLogger(__name__)


def cache_key(aoi: AOI, period: Period, url: str) -> str:
    payload = json.dumps(
        {
            "aoi": aoi.hash(),
            "period": period.label,
            "bands": list(config.S2_ALL_BANDS),
            "collection": config.S2_COLLECTION,
            "max_cloud_cover": config.S2_MAX_SCENE_CLOUD_COVER,
            "url": url,
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def auth_method(non_interactive: bool) -> str:
    """Decide how to log in, before any network call.

    - both OPENEO_AUTH_CLIENT_ID and OPENEO_AUTH_CLIENT_SECRET set -> "client_credentials";
    - only one of them set -> error (always: it is a broken configuration);
    - none set -> "interactive" (refresh token or device login), but in
      non-interactive mode this is an error instead of a login prompt.
    """
    cid = (os.environ.get("OPENEO_AUTH_CLIENT_ID") or "").strip()
    secret = (os.environ.get("OPENEO_AUTH_CLIENT_SECRET") or "").strip()
    if bool(cid) != bool(secret):
        missing = "OPENEO_AUTH_CLIENT_SECRET" if cid else "OPENEO_AUTH_CLIENT_ID"
        raise PipelineError(f"openEO client credentials are half-set: {missing} is empty. Set both in ml/.env, or neither.")
    if cid:
        return "client_credentials"
    if non_interactive:
        raise PipelineError(
            "Non-interactive run and no openEO client credentials: set OPENEO_AUTH_CLIENT_ID and "
            "OPENEO_AUTH_CLIENT_SECRET in ml/.env, or pass --interactive to log in through the browser."
        )
    return "interactive"


def connect(non_interactive: bool = False):
    """Open an authenticated openEO connection or raise PipelineError."""
    import openeo
    from openeo.rest import OpenEoApiError, OpenEoClientException

    method = auth_method(non_interactive)  # fails fast, before any login attempt
    url = os.environ.get("OPENEO_URL") or config.OPENEO_URL
    try:
        con = openeo.connect(url)
        if method == "client_credentials":
            # Reads OPENEO_AUTH_CLIENT_ID / _CLIENT_SECRET / _PROVIDER_ID from the environment.
            con.authenticate_oidc_client_credentials()
        else:
            con.authenticate_oidc()
    except (OpenEoClientException, OpenEoApiError) as exc:
        raise PipelineError(
            f"openEO authentication with {url} failed: {exc}. "
            "Run interactively once to log in, or set OPENEO_AUTH_CLIENT_ID and "
            "OPENEO_AUTH_CLIENT_SECRET in ml/.env (see ml/README.md)."
        ) from None
    except OSError as exc:
        raise PipelineError(f"Cannot reach the openEO backend {url}: {exc}") from None
    return con


def build_cube(con, aoi: AOI, period: Period):
    left, bottom, right, top = aoi.grid.bounds
    cube = con.load_collection(
        config.S2_COLLECTION,
        spatial_extent={"west": left, "south": bottom, "east": right, "north": top, "crs": aoi.epsg},
        temporal_extent=[period.start.isoformat(), period.end_exclusive.isoformat()],
        bands=list(config.S2_ALL_BANDS),
        max_cloud_cover=config.S2_MAX_SCENE_CLOUD_COVER,
    )
    return cube.resample_spatial(resolution=config.PIXEL_SIZE_M, projection=aoi.epsg, method="near")


def _scene_files(folder: Path) -> list[tuple[date, Path]]:
    """(date, path) for every GeoTIFF in folder (.tif or .tiff)."""
    files = []
    for p in sorted(folder.iterdir()):
        if p.suffix.lower() not in (".tif", ".tiff"):
            continue
        day = date_from_name(p.name)
        if day is None:
            raise PipelineError(f"Unexpected file name from openEO (no date): {p}")
        files.append((day, p))
    return files


def _log_job_errors(job) -> None:
    """Show the backend's error log lines; they usually say why a job failed."""
    try:
        for entry in list(job.logs(level="error"))[:5]:
            log.warning("openEO job %s: %s", job.job_id, entry.get("message"))
    except Exception as exc:  # logs are best effort only
        log.debug("could not fetch job logs: %s", exc)


def download(aoi: AOI, period: Period, out_dir: Path, non_interactive: bool = False) -> list[tuple[date, Path]]:
    """Run the batch job and download one GeoTIFF per date into out_dir."""
    from openeo.rest import JobFailedException, OpenEoClientException

    con = connect(non_interactive)
    tmp = out_dir.with_name(out_dir.name + ".partial")
    shutil.rmtree(tmp, ignore_errors=True)  # leftovers of an interrupted download
    job = None
    try:
        cube = build_cube(con, aoi, period)
        job = cube.create_job(out_format="GTiff", title=f"sentinel-ml {aoi.name} {period.label}")
        log.info("openEO batch job %s started for %s", job.job_id, period.label)
        job.start_and_wait(print=lambda msg: log.debug("%s", msg), show_error_logs=False)
        tmp.mkdir(parents=True)
        job.get_results().download_files(tmp)
    except JobFailedException as exc:
        _log_job_errors(job)
        raise PipelineError(f"openEO batch job for {period.label} failed: {exc}") from None
    except OpenEoClientException as exc:  # API errors, plain HTTP errors, too many soft errors
        raise PipelineError(f"openEO request for {period.label} failed: {exc}") from None
    except OSError as exc:
        raise PipelineError(f"Network error while talking to openEO for {period.label}: {exc}") from None

    if not _scene_files(tmp):
        raise PipelineError(f"Period {period.label}: the backend returned no Sentinel-2 scenes.")
    shutil.rmtree(out_dir, ignore_errors=True)
    tmp.replace(out_dir)
    return _scene_files(out_dir)


def fetch_scenes(
    aoi: AOI, period: Period, cache_dir: Path = config.CACHE_DIR, non_interactive: bool = False
) -> SceneStack:
    """Scenes for the period; cached downloads need no credentials."""
    url = os.environ.get("OPENEO_URL") or config.OPENEO_URL
    folder = cache_dir / "s2" / cache_key(aoi, period, url)
    done_flag = folder / "cache_meta.json"  # written only after a complete, checked download
    if done_flag.exists():
        log.info("using cached scenes for %s: %s", period.label, folder)
        files = _scene_files(folder)
    else:
        t0 = time.perf_counter()
        files = download(aoi, period, folder, non_interactive)
        done_flag.write_text(
            json.dumps(
                {
                    "aoi": aoi.name,
                    "period": period.label,
                    "collection": config.S2_COLLECTION,
                    "bands": list(config.S2_ALL_BANDS),
                    "max_cloud_cover": config.S2_MAX_SCENE_CLOUD_COVER,
                    "backend": url,
                    "files": [p.name for _, p in files],
                    "download_seconds": round(time.perf_counter() - t0, 1),
                },
                indent=2,
            )
        )
    # CDSE collection metadata: scale 0.0001, offset 0 (see config.S2_DN_OFFSET).
    return stack_from_files(files, aoi, period, known_offset=0)
