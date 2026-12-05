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
               RETURNING j.source,
                         to_char(lower(j.period_before), 'YYYY-MM-DD') || '/' || to_char(upper(j.period_before) - 1, 'YYYY-MM-DD'),
                         to_char(lower(j.period_after),  'YYYY-MM-DD') || '/' || to_char(upper(j.period_after)  - 1, 'YYYY-MM-DD'),
                         ST_AsGeoJSON(a.geom)""",
            (job_id,),
        ).fetchone()
    if row is None:
        return None
    return {"source": row[0], "before": row[1], "after": row[2], "geometry": json.loads(row[3])}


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


def connect_db() -> psycopg.Connection:
    return psycopg.connect(os.environ["DATABASE_URL"], autocommit=True)


def main() -> None:
    host, _, port = os.environ.get("REDIS_ADDR", "localhost:6379").partition(":")
    rdb = redis.Redis(host=host, port=int(port or 6379))
    log.info("worker started: model=%s, data dir=%s", MODEL, config.DATA_DIR)
    conn = connect_db()
    while True:
        try:
            item = rdb.brpop(QUEUE, timeout=5)
            if item is None:
                continue
            try:
                job_id = json.loads(item[1])["job_id"]
            except (ValueError, KeyError, TypeError):
                log.error("bad queue message: %r", item[1])
                continue
            if conn.closed:
                conn = connect_db()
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
