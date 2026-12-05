# UzSpace architecture (backend)

Source description: "UzSpace: platform architecture (backend)" (`docs/uzspace-backend-architecture.pdf`). Below is what is
implemented and where it differs from the original plan.

## Principles

- **PostgreSQL is the single source of truth.** Redis only tells the worker that a job exists and caches immutable
  responses. If Redis or the worker restarts nothing is lost: the scheduler pushes lost messages again.
- **Go and Python never call each other over HTTP.** An analysis takes minutes, so they talk through the queue and the database.
- **The contract comes first:** `api/openapi.yaml`.

## Database (`backend/migrations/`)

| Table | Purpose |
|---|---|
| `aoi` | area polygons (`GEOMETRY(Polygon, 4326)`) |
| `analysis_job` | job: periods, source, status (`queued/running/done/failed/cancelled`), `stage`, `progress`, `cancel_requested`, `model_version` |
| `analysis_result`, `loss_polygon` | statistics, layer URLs, warnings; polygons with `cause`, `cause_confidence`, `cause_evidence`, `became` (always null), `confidence` |
| `monitor`, `alert` | periodic monitoring and its alerts (one alert per job) |
| `ndvi_timeseries`, `scene` | mean NDVI per observation date; per-date cloud share, preview and NDVI-map images |
| `ndvi_task` | on-demand NDVI products: change zones between two dates, land-cover plots |
| `district_result`, `district_loss` | pre-computed Challenge 4 `result.json` (schema 1.1) and its loss polygons as PostGIS rows (year, cause, `construction_signal`) |

Geometry stays in PostGIS; GeoJSON and areas are produced in SQL. Deleting an area cascades to everything that belongs to it.

## Go API (`backend/`)

- Validation: polygon validity (`ST_IsValid`), area limit, period order and format, source.
- `POST /analyses`: a finished analysis with the same area, periods, source and **model version** is returned at once (200);
  otherwise the job is queued (202). Result bodies are cached in Redis (`result:<job>`, 1 h); district responses 10 min.
- Scheduler (`internal/scheduler`, tick 1 min):
  - **monitoring:** for active monitors whose interval has passed and that have no `queued/running` job it creates
    a job "last max(interval, 30) days vs the same days one year earlier" (`FOR UPDATE SKIP LOCKED`);
  - **watchdog:** `running` longer than `JOB_TIMEOUT` (40 min) becomes `failed` ("timeout"); NDVI tasks after 15 min;
  - **lost messages:** jobs `queued` for over 2 minutes are pushed again (the worker claims atomically, duplicates are safe);
  - **alerts:** a finished monitor job with loss above the monitor's threshold creates an alert.
- Optional static bearer token (`API_TOKEN`), pagination with `X-Total-Count`, unified error format.
- Migrations run at start (`go:embed`, advisory lock). An empty database receives the bundled demo (`SEED_DEMO`), and
  `outputs/challenge4/<name>/` (`result.json`, `loss_<name>.geojson`) is imported; folders that vanished are removed from the database.

## Worker (`ml/worker.py`)

`BRPOP jobs:analysis` → message type:

- `analysis`: atomic `UPDATE ... WHERE status='queued'` → `pipeline.run` (progress is reported at every pipeline step by
  wrapping `pipeline.run.step`; a cancellation request stops the job at the next step) → presumed causes (`ml/causes.py`) →
  `analysis_result` and `loss_polygon` in one transaction → `done` → per-date scenes and NDVI series (`ml/scenes.py`, from the
  cached downloads). Expected pipeline errors give `failed` with a message; unexpected exceptions never stop the worker.
- `ndvi`: change zones between two dates or plots from the saved NDVI maps (`ml/ndvi_tasks.py`), result stored in `ndvi_task`.

A background thread touches a heartbeat file while Redis answers; it is the container healthcheck.

## Differences from the original plan

| Plan | Implemented |
|---|---|
| Area limit "not too large" | 100 km² (limit of the ML pipeline) |
| `cause`: logging / fire / construction | `fire`, `logging`, `degradation` (the official classes) with a confidence and evidence; construction is the boolean `construction_signal` on a `logging` polygon (Challenge 4) |
| `became`: EuroSAT class | not implemented, always `null` |
| 11-step pipeline, threshold and Random Forest | implemented in `ml/pipeline` (see `docs/validation.md`) |
| Next.js frontend | outside this repository, contract in `api/openapi.yaml` |
| Redis cache of frequent responses | finished results and district responses |
| `internal/jobs`, `internal/alerts` packages | job and alert logic lives in `internal/store` and `internal/scheduler` |
| (not in plan) | NDVI territory products, Challenge 4 districts, cancellation, progress, static token, pagination |
