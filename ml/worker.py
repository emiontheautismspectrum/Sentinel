"""ML worker: Redis queue -> pipeline.run -> PostgreSQL.

Contract with the Go API (see docs/architecture.md):
  * waits on the Redis list `jobs:analysis` for {"job_id": ..., "type": "analysis"};
  * atomically claims the job (queued -> running); a job somebody else took is skipped;
  * reads the AOI polygon, periods and source from PostgreSQL (Redis carries only the id);
  * runs the pipeline into data/results/<job_id>/ (served by Nginx as /layers/<job_id>/...);
  * writes analysis_result + loss_polygon and sets status done, or failed + error text.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import tempfile
from pathlib import Path

import psycopg
import redis

import causes
import ndvi_tasks
import scenes
from pipeline import config, run
from pipeline.errors import PipelineError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("worker")

QUEUE = "jobs:analysis"
MODEL = os.environ.get("ML_MODEL", config.MODEL_DEFAULT)  # threshold | rf
RF_VERSION = os.environ.get("ML_RF_VERSION", config.RF_VERSION)
LOCAL_OFFSET = os.environ.get("ML_LOCAL_OFFSET", config.LOCAL_OFFSET_DEFAULT)  # auto | 0 | -1000
MAX_ERROR_LEN = 1000

# pipeline.run.step name prefix -> (progress % when the step starts, stage text for the UI).
# Downloading from Copernicus dominates the run time, hence the wide fetch ranges.
STAGES = (
    ("load AOI", 2, "Reading the area"),
    ("fetch before", 5, "Downloading imagery (before)"),
    ("cloud mask + composite before", 40, "Cloud mask and composite (before)"),
    ("fetch after", 45, "Downloading imagery (after)"),
    ("cloud mask + composite after", 80, "Cloud mask and composite (after)"),
    ("indices", 85, "Computing NDVI / NBR / NDMI"),
    ("forest mask", 88, "Forest mask"),
    ("threshold model", 91, "Detecting forest loss"),
    ("rf model", 91, "Detecting forest loss"),
    ("vectorize", 94, "Building loss polygons"),
    ("map layers", 96, "Rendering map layers"),
)


class Cancelled(Exception):
    """The user cancelled the job; raised between pipeline steps."""


def set_progress(conn: psycopg.Connection, job_id: str, percent: int, stage: str) -> bool:
    """Store progress and return True if cancellation was requested."""
    row = conn.execute(
        "UPDATE analysis_job SET progress = %s, stage = %s WHERE id = %s AND status = 'running' "
        "RETURNING cancel_requested",
        (percent, stage, job_id),
    ).fetchone()
    return bool(row and row[0])


def install_progress_hook(conn: psycopg.Connection, job_id: str) -> None:
    """Wrap pipeline.run.step: report progress at the start of every known step, stop on cancel."""
    original = getattr(run, "_orig_step", None) or run.step
    run._orig_step = original

    def step(name: str):
        for prefix, percent, stage in STAGES:
            if name.startswith(prefix):
                try:
                    if set_progress(conn, job_id, percent, stage):
                        raise Cancelled()
                except psycopg.Error as exc:  # progress is cosmetic: never fail the job because of it
                    log.warning("progress update failed: %s", exc)
                break
        return original(name)

    run.step = step


def claim(conn: psycopg.Connection, job_id: str) -> dict | None:
    """queued -> running in one statement. None if the job is not queued (taken or unknown)."""
    with conn.transaction():
        row = conn.execute(
            """UPDATE analysis_job j SET status = 'running', started_at = now()
               FROM aoi a
               WHERE j.id = %s AND j.status = 'queued' AND a.id = j.aoi_id
               RETURNING j.source, j.aoi_id,
                         to_char(lower(j.period_before), 'YYYY-MM-DD') || '/' || to_char(upper(j.period_before) - 1, 'YYYY-MM-DD'),
                         to_char(lower(j.period_after),  'YYYY-MM-DD') || '/' || to_char(upper(j.period_after)  - 1, 'YYYY-MM-DD'),
                         ST_AsGeoJSON(a.geom)""",
            (job_id,),
        ).fetchone()
    if row is None:
        return None
    return {"source": row[0], "aoi_id": str(row[1]), "before": row[2], "after": row[3],
            "geometry": json.loads(row[4])}


def fail(conn: psycopg.Connection, job_id: str, message: str) -> None:
    conn.execute(
        "UPDATE analysis_job SET status = 'failed', error = %s, finished_at = now() "
        "WHERE id = %s AND status = 'running'",
        (message[:MAX_ERROR_LEN], job_id),
    )


def cancelled(conn: psycopg.Connection, job_id: str) -> None:
    conn.execute(
        "UPDATE analysis_job SET status = 'cancelled', error = 'cancelled', finished_at = now() "
        "WHERE id = %s AND status = 'running'",
        (job_id,),
    )


def run_pipeline(job_id: str, job: dict) -> Path:
    """Run the CLI pipeline for one job; returns data/results/<job_id>."""
    with tempfile.TemporaryDirectory(prefix="aoi-") as tmp:
        aoi_path = Path(tmp) / "aoi.geojson"
        aoi_path.write_text(json.dumps({"type": "Feature", "properties": {"name": f"job_{job_id[:8]}"},
                                        "geometry": job["geometry"]}), encoding="utf-8")
        argv = ["--aoi", str(aoi_path), "--before", job["before"], "--after", job["after"],
                "--source", job["source"], "--run-id", job_id, "--overwrite", "--non-interactive",
                "--model", MODEL]
        if job["source"] == "local":
            argv += ["--local-offset", LOCAL_OFFSET]
        if MODEL == "rf":
            argv += ["--rf-version", RF_VERSION]
        return run.run(run.parse_args(argv))


def save_result(conn: psycopg.Connection, job_id: str, out_dir: Path, job: dict) -> None:
    """Persist result.json: stats, layers, polygons; mark the job done (one transaction)."""
    result = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    stats, layers = result["stats"], result["layers"]
    model_version = result["model"]["version"]
    warnings = list(result.get("warnings") or [])
    features = result["polygons"]["features"]
    found, cause_warnings = causes.causes_for_result(features, out_dir, job["before"], job["after"])
    warnings += cause_warnings

    with conn.transaction():
        conn.execute("DELETE FROM loss_polygon WHERE job_id = %s", (job_id,))
        conn.execute("DELETE FROM analysis_result WHERE job_id = %s", (job_id,))
        conn.execute(
            """INSERT INTO analysis_result (job_id, forest_area_ha, loss_area_ha, loss_percent, layers, warnings)
               VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb)""",
            (job_id, stats["forest_area_ha"], stats["loss_area_ha"], stats["loss_percent"],
             json.dumps(layers), json.dumps(warnings)),
        )
        for feat, cause in zip(features, found or [None] * len(features)):
            props = feat.get("properties") or {}
            # ST_Dump keeps the Polygon column type even if a feature is a MultiPolygon
            conn.execute(
                """INSERT INTO loss_polygon (job_id, geom, area_ha, cause, cause_confidence, cause_evidence,
                                            became, confidence)
                   SELECT %s, d.geom, %s, %s, %s, %s, %s, %s
                   FROM ST_Dump(ST_SetSRID(ST_GeomFromGeoJSON(%s::text), 4326)) d""",
                (job_id, props.get("area_ha"),
                 cause.presumed_cause if cause else props.get("cause"),
                 cause.cause_confidence if cause else None, cause.cause_evidence if cause else None,
                 props.get("became"), props.get("confidence"), json.dumps(feat["geometry"])),
            )
        conn.execute(
            "UPDATE analysis_job SET status = 'done', finished_at = now(), model_version = %s, error = NULL "
            "WHERE id = %s",
            (model_version, job_id),
        )


def save_scenes(conn: psycopg.Connection, job: dict) -> list[str]:
    """NDVI time series + preview/NDVI-map images of every usable date; returns warnings.

    Reuses the cached downloads of the run that just finished. Optional: a failure here never
    fails the analysis, it only leaves the time series of the area as it was.
    """
    from pipeline import aoi as aoi_mod
    from pipeline.period import Period
    from datetime import date as _date

    aoi_id = job["aoi_id"]
    out_dir = config.RESULTS_DIR / "scenes" / aoi_id
    try:
        with tempfile.TemporaryDirectory(prefix="aoi-") as tmp:
            path = Path(tmp) / "aoi.geojson"
            path.write_text(json.dumps({"type": "Feature", "properties": {"name": f"scenes_{aoi_id[:8]}"},
                                        "geometry": job["geometry"]}), encoding="utf-8")
            area = aoi_mod.load_aoi(path)
        mask = area.mask()
        rows: list[dict] = []
        for label in (job["before"], job["after"]):
            a, b = (_date.fromisoformat(x) for x in label.split("/"))
            period = Period(a, b)
            if job["source"] == "copernicus":
                from pipeline.sources.copernicus import fetch_scenes

                stack = fetch_scenes(area, period, non_interactive=True)
            else:
                from pipeline.sources.local_files import fetch_scenes as fetch_local
                from pipeline.sources.local_files import parse_local_offset

                stack = fetch_local(area, period, config.INPUTS_DIR,
                                    local_offset=parse_local_offset(LOCAL_OFFSET), offset_flag="--local-offset")
            rows += scenes.analyze(stack, mask, out_dir, f"/layers/scenes/{aoi_id}")
        with conn.transaction():
            for r in rows:
                conn.execute(
                    """INSERT INTO scene (aoi_id, date, cloud_pct, ndvi_mean, preview, ndvi_map, bounds)
                       VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
                       ON CONFLICT (aoi_id, date) DO UPDATE SET cloud_pct = EXCLUDED.cloud_pct,
                         ndvi_mean = EXCLUDED.ndvi_mean, preview = EXCLUDED.preview,
                         ndvi_map = EXCLUDED.ndvi_map, bounds = EXCLUDED.bounds""",
                    (aoi_id, r["date"], r["cloud_pct"], r["ndvi_mean"], r["preview"], r["ndvi_map"],
                     json.dumps(r["bounds"])),
                )
                if r["ndvi_mean"] is not None:
                    conn.execute(
                        """INSERT INTO ndvi_timeseries (aoi_id, date, ndvi) VALUES (%s, %s, %s)
                           ON CONFLICT (aoi_id, date) DO UPDATE SET ndvi = EXCLUDED.ndvi""",
                        (aoi_id, r["date"], r["ndvi_mean"]),
                    )
        log.info("job scenes: %d dates saved for area %s", len(rows), aoi_id)
        return []
    except Exception as exc:  # noqa: BLE001 - optional step
        log.exception("saving scenes failed")
        return [f"NDVI time series was not updated ({exc.__class__.__name__}: {exc})."]


def process(conn: psycopg.Connection, job_id: str) -> None:
    job = claim(conn, job_id)
    if job is None:
        log.info("job %s is not queued (already taken or unknown), skipping", job_id)
        return
    log.info("job %s running: %s %s vs %s", job_id, job["source"], job["before"], job["after"])
    try:
        install_progress_hook(conn, job_id)
        out_dir = run_pipeline(job_id, job)
        if set_progress(conn, job_id, 98, "Saving results"):
            raise Cancelled()
        save_result(conn, job_id, out_dir, job)
        scene_warnings = save_scenes(conn, job)
        if scene_warnings:
            conn.execute("UPDATE analysis_result SET warnings = warnings || %s::jsonb WHERE job_id = %s",
                         (json.dumps(scene_warnings), job_id))
        conn.execute("UPDATE analysis_job SET progress = 100, stage = 'Done' WHERE id = %s", (job_id,))
        log.info("job %s done", job_id)
    except Cancelled:
        log.info("job %s cancelled by the user", job_id)
        cancelled(conn, job_id)
    except PipelineError as exc:  # expected failures: bad AOI, too cloudy, no auth, no network
        log.warning("job %s failed: %s", job_id, exc)
        fail(conn, job_id, str(exc))
    except Exception as exc:  # noqa: BLE001 - never let one job kill the worker
        log.exception("job %s crashed", job_id)
        fail(conn, job_id, f"internal error: {exc.__class__.__name__}: {exc}")


HEARTBEAT_FILE = Path(os.environ.get("WORKER_HEARTBEAT_FILE", "/tmp/worker.alive"))


def start_heartbeat(rdb: redis.Redis, interval: float = 10.0) -> None:
    """Touch HEARTBEAT_FILE every `interval` s while Redis answers; the container healthcheck
    needs the file to be fresh. A thread keeps it alive during pipeline runs that last many minutes."""
    import threading
    import time

    def beat() -> None:
        while True:
            try:
                rdb.ping()
                HEARTBEAT_FILE.touch()
            except (redis.RedisError, OSError) as exc:
                log.warning("heartbeat: %s", exc)
            time.sleep(interval)

    threading.Thread(target=beat, name="heartbeat", daemon=True).start()


def load_scene_rows(conn: psycopg.Connection, aoi_id: str) -> list[dict]:
    """Scenes of an area whose NDVI map file exists, as ndvi_tasks expects them."""
    rows = []
    for d, cloud, ndvi, preview, ndvi_map, bounds in conn.execute(
            "SELECT date, cloud_pct, ndvi_mean, preview, ndvi_map, bounds FROM scene WHERE aoi_id = %s ORDER BY date",
            (aoi_id,)).fetchall():
        f = config.RESULTS_DIR / ndvi_map.removeprefix("/layers/")
        if f.is_file():
            rows.append({"date": d, "cloud_pct": cloud, "ndvi_mean": ndvi, "preview": preview,
                         "ndvi_url": ndvi_map, "ndvi_file": f, "bounds": bounds})
    return rows


def process_ndvi(conn: psycopg.Connection, task_id: str) -> None:
    """NDVI change zones between two dates, or land-cover plots with NDVI dynamics (see ndvi_tasks.py)."""
    with conn.transaction():
        row = conn.execute(
            """UPDATE ndvi_task SET status = 'running', started_at = now()
               WHERE id = %s AND status = 'queued' RETURNING aoi_id, kind, date_before, date_after""",
            (task_id,)).fetchone()
    if row is None:
        log.info("ndvi task %s is not queued, skipping", task_id)
        return
    aoi_id, kind, d0, d1 = str(row[0]), row[1], row[2], row[3]
    log.info("ndvi task %s running: %s %s", task_id, kind, aoi_id)
    try:
        rows = load_scene_rows(conn, aoi_id)
        if not rows:
            raise PipelineError("The area has no saved scene maps; run an analysis first.")
        if kind == "analysis":
            have = {r["date"] for r in rows}
            if d0 not in have or d1 not in have:
                raise PipelineError(f"No saved NDVI map for {d0} or {d1}.")
            series = [{"date": d, "ndvi": v} for d, v in conn.execute(
                "SELECT date, ndvi FROM ndvi_timeseries WHERE aoi_id = %s ORDER BY date", (aoi_id,)).fetchall()]
            series = [{"date": r["date"].isoformat(), "ndvi": round(r["ndvi"], 4)} for r in series]
            result = ndvi_tasks.analysis(rows, series, d0, d1, config.RESULTS_DIR / "scenes" / aoi_id,
                                         f"/layers/scenes/{aoi_id}")
        else:
            from pipeline import aoi as aoi_mod
            from pipeline.reference.worldcover import landcover

            geometry = json.loads(conn.execute("SELECT ST_AsGeoJSON(geom) FROM aoi WHERE id = %s", (aoi_id,)).fetchone()[0])
            with tempfile.TemporaryDirectory(prefix="aoi-") as tmp:
                path = Path(tmp) / "aoi.geojson"
                path.write_text(json.dumps({"type": "Feature", "properties": {"name": f"plots_{aoi_id[:8]}"},
                                            "geometry": geometry}), encoding="utf-8")
                area = aoi_mod.load_aoi(path)
            classes = landcover(area.grid)
            classes = classes * area.mask().astype(classes.dtype)  # 0 outside the area
            result = {"plots": ndvi_tasks.plots(classes, area.grid.transform, area.grid.epsg, rows)}
        result["kind"] = kind
        conn.execute("UPDATE ndvi_task SET status = 'done', finished_at = now(), result = %s::jsonb WHERE id = %s",
                     (json.dumps(result), task_id))
        log.info("ndvi task %s done", task_id)
    except PipelineError as exc:
        log.warning("ndvi task %s failed: %s", task_id, exc)
        conn.execute("UPDATE ndvi_task SET status = 'failed', error = %s, finished_at = now() WHERE id = %s",
                     (str(exc)[:MAX_ERROR_LEN], task_id))
    except Exception as exc:  # noqa: BLE001
        log.exception("ndvi task %s crashed", task_id)
        conn.execute("UPDATE ndvi_task SET status = 'failed', error = %s, finished_at = now() WHERE id = %s",
                     (f"internal error: {exc.__class__.__name__}: {exc}"[:MAX_ERROR_LEN], task_id))


def connect_db() -> psycopg.Connection:
    return psycopg.connect(os.environ["DATABASE_URL"], autocommit=True)


def main() -> None:
    host, _, port = os.environ.get("REDIS_ADDR", "localhost:6379").partition(":")
    rdb = redis.Redis(host=host, port=int(port or 6379))
    log.info("worker started: model=%s, data dir=%s", MODEL, config.DATA_DIR)
    start_heartbeat(rdb)
    conn = connect_db()
    while True:
        try:
            item = rdb.brpop(QUEUE, timeout=5)
            if item is None:
                continue
            try:
                msg = json.loads(item[1])
                job_id, kind = msg["job_id"], msg.get("type", "analysis")
            except (ValueError, KeyError, TypeError, AttributeError):
                log.error("bad queue message: %r", item[1])
                continue
            if conn.closed:
                conn = connect_db()
            if kind == "ndvi":
                process_ndvi(conn, job_id)
            else:
                process(conn, job_id)
        except (redis.RedisError, psycopg.OperationalError) as exc:
            log.error("connection problem: %s; retrying in 3 s", exc)
            import time

            time.sleep(3)
            if conn.closed:
                try:
                    conn = connect_db()
                except psycopg.Error:
                    pass


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
