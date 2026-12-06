# Terraxis: forest-loss detection and NDVI monitoring from Sentinel-2

UzSpace hackathon, Deforestation Detection track. The platform takes an area (polygon) and two periods, finds forest
loss between them, measures it in hectares, gives a presumed cause per loss patch, prepares map layers, and can watch
areas on a schedule with alerts. It also serves per-date NDVI products (time series, change zones, land-cover plots)
and pre-computed Challenge 4 district results.

This repository holds everything in one place: the React frontend (`web/`), the Go backend (`backend/`), the Python ML
worker and pipeline (`ml/`), the pre-computed Challenge 4 results (`outputs/challenge4/`) and the deployment files
(`deploy/`). The API contract is [`api/openapi.yaml`](api/openapi.yaml).

## Run it with one command

Docker (Compose v2) is the only requirement.

```bash
cp deploy/.env.example deploy/.env      # optional: add your keys (see below)
docker compose -f deploy/docker-compose.yml up --build
```

Open <http://localhost/> for the web app (Nginx serves the built frontend, `/api/` and `/layers/`). Check:
`curl localhost/api/health` returns `{"postgres":"ok","redis":"ok"}`. All five services (postgres, redis, api, worker,
nginx) report `healthy`. The deployed frontend is built in `real` mode: when the API is unreachable it shows an error,
never demo data. District results (both Challenge 4 districts) are in **Monitoring -> Districts**.

Optional monitoring (Prometheus, Grafana, node-exporter, cAdvisor, UIs on `127.0.0.1` only):
`docker compose -f deploy/docker-compose.yml --profile monitoring up -d`. The API exposes Prometheus metrics at
`/api/metrics` (job counts by status, oldest queued/running job, districts loaded); Nginx does not publish it.

Deploying to a VPS (TLS, backups, rollback): [`docs/deploy.md`](docs/deploy.md).

On the first start an empty database is filled with **pre-computed demo areas** (Namangan, Zaamin, Bostanlyk) together
with their map layers, NDVI time series and scene images, so the demo works without internet or Copernicus access:

```bash
curl localhost/api/aois                                   # areas
curl -X POST localhost/api/analyses -H 'Content-Type: application/json' \
  -d '{"aoi_id":"<area id>","period_before":"2023-06-01/2023-08-31","period_after":"2024-06-01/2024-08-31"}'
# 200 with a finished result for the Namangan demo area; layers: http://localhost/layers/<job_id>/before_rgb.png
curl localhost/api/dates                                  # observation dates, allowed pairs, a recommended pair
```

Set `SEED_DEMO=false` to skip the demo data.

## Keys and settings (`deploy/.env`)

| Variable | Purpose |
|---|---|
| `OPENEO_AUTH_CLIENT_ID`, `OPENEO_AUTH_CLIENT_SECRET` | Copernicus Data Space credentials (OIDC client credentials) for `source: copernicus`. Without them new Copernicus analyses fail with an authorization error. Create a client at <https://shapps.dataspace.copernicus.eu/dashboard> |
| `FIRMS_MAP_KEY` | NASA FIRMS key, used for fire evidence in the presumed cause. Without it the cause is still computed from spectral evidence only and the result carries a warning. Key: <https://firms.modaps.eosdis.nasa.gov/api/map_key/> |
| `ML_MODEL` | `rf` (Random Forest, default; `ml/artifacts/rf_v1.joblib` is in the repository, SHA-256 checked) or `threshold` (dNDVI baseline) |
| `API_TOKEN` | Optional static bearer token. When set, every `/api` request except `/api/health` needs `Authorization: Bearer <token>`. Empty means an open API. `/layers/` stays public. The bundled Nginx adds the header itself, so the token never reaches the browser bundle |
| `HTTP_PORT` | Host port of the web app (default 80) |
| `SEED_DEMO`, `SCHEDULER_TICK` | Demo seed on an empty database (default `true`); monitor scheduler tick (default `1m`) |
| `DOMAIN`, `GRAFANA_PASSWORD` | VPS only: public domain for automatic TLS; Grafana admin password (see `docs/deploy.md`) |
| `ML_LOCAL_OFFSET` | `auto`, `0` or `-1000`: reflectance offset of your own GeoTIFFs (`source: local`) |
| `MAX_AREA_KM2` | Largest accepted area, default 100 (limit of the ML pipeline) |
| `JOB_TIMEOUT` | How long an analysis may stay `running` before it is marked `failed`; default 40 minutes |
| `SEED_DEMO` | Load the bundled demo areas into an empty database (default `true`) |

Secrets live only in `deploy/.env`, which git ignores; `deploy/.env.example` is the template.

## Architecture

```
Frontend ─► Nginx ─┬─ /api/    ─► Go API ─┬─► PostgreSQL + PostGIS   (source of truth)
                   └─ /layers/ ─► files   └─► Redis (job queue + response cache) ─► ML worker (Python) ─► PostgreSQL
```

| Service | Role |
|---|---|
| Go API (`backend/`) | requests, validation, jobs, results, Redis response cache, monitoring scheduler, stuck-job watchdog, alerts, migrations at start |
| PostgreSQL + PostGIS | areas, jobs, results, polygons, monitors, alerts, scenes, NDVI tasks, district results |
| Redis | the queue `jobs:analysis` (messages `{"job_id","type":"analysis"|"ndvi"}`) and a cache of immutable responses |
| ML worker (`ml/`) | takes a job from Redis, reads the area and periods from PostgreSQL, runs the pipeline, writes results to PostgreSQL and layers to `/data/results/` |
| Nginx | `/api/` to the Go API, `/layers/` serves PNG layers |

Life of an analysis: `POST /api/analyses` inserts a row in `analysis_job` (`queued`) and pushes the id to Redis; the
worker atomically moves it `queued → running`, reports progress (`stage`, `progress`), saves the result and sets `done`
(or `failed` with a message, or `cancelled`). A finished identical analysis (area, periods, source and model version)
is returned at once. Details: [`docs/architecture.md`](docs/architecture.md).

## API

The full contract is [`api/openapi.yaml`](api/openapi.yaml) (OpenAPI 3, validated).

| Area | Endpoints |
|---|---|
| Areas | `POST/GET /aois`, `GET/PATCH/DELETE /aois/{id}`, `GET /aois/{id}/analyses/latest`, `GET /aois/{id}/timeseries` |
| Analyses | `POST/GET /analyses`, `GET /analyses/{id}`, `GET /analyses/{id}/result`, `POST /analyses/{id}/cancel` |
| Monitoring | `POST/GET /monitors`, `GET/PATCH/DELETE /monitors/{id}`, `GET /alerts`, `PATCH /alerts/{id}`, `POST /alerts/read-all` |
| NDVI territory | `GET /territory`, `GET /dates`, `GET /aois/{id}/ndvi-analysis?from=&to=`, `GET /plots`, `GET /ndvi-tasks/{id}` |
| Challenge 4 | `GET /districts`, `GET /districts/{name}/result` (schema 1.1), `GET /districts/{name}/loss?year=&cause=&min_area_ha=&bbox=&limit=` |
| Health | `GET /health` |

Lists accept `limit` and `offset` and return the total in `X-Total-Count`. Errors share one format:
`{"error":{"code","message"}}`.

## Challenge 4 districts

Whole-district annual loss 2018-2025 (Zaamin, Bostanlyk, about 1400 km² each) takes hours of Copernicus processing and
credits, so it is computed offline by the ML side (`python -m pipeline.challenge`, see [`ml/README.md`](ml/README.md)) and
**imported, never computed by the API**. Expected layout, committed by the ML side:

```
outputs/challenge4/<name>/result.json            # schema 1.1
outputs/challenge4/<name>/loss_<name>.geojson    # loss polygons (year, presumed_cause, construction_signal, ...)
outputs/challenge4/<name>/layers/*.png, summary_*.csv, *.tif, README
```

At every API start the folder is read (mounted read-only at `/data/challenge4`, `DISTRICTS_DIR`): `result.json` is
validated and stored as JSON, `loss_<name>.geojson` is loaded into PostGIS (`district_loss`), so `/districts/{name}/loss`
filters by year, cause, size and bounding box in SQL. A district folder removed from `outputs/challenge4/` disappears from the
API at the next start. The import takes seconds and needs no openEO. Layers and downloads are served by Nginx under
`/layers/challenge4/<name>/`. To load new results: put the folders in `outputs/challenge4/` and
`docker compose -f deploy/docker-compose.yml restart api`.

`construction_signal` (boolean per polygon) is the ML flag for clearing/construction evidence; such polygons keep
`presumed_cause = logging`, so there is no fourth cause class. Show it on the map as a flag.

## ML pipeline

The ML part is described in [`ml/README.md`](ml/README.md) and [`docs/validation.md`](docs/validation.md) (accuracy against
Hansen Global Forest Change, training and limits). In short: Sentinel-2 L2A (10 m) → SCL cloud mask → median composite
per period → NDVI/NBR/NDMI → ESA WorldCover forest mask → loss detection (dNDVI threshold or Random Forest) → polygons
with area in hectares → PNG layers.

**Presumed cause** (`ml/causes.py`, rules in `ml/pipeline/cause.py`): per loss polygon, `fire` if the burn signal
(dNBR ≥ 0.27) or a NASA FIRMS hotspot within 1 km is present; `logging` if the NDVI drop is strong and the shape is compact
or an OpenStreetMap road is within 200 m; otherwise `degradation`. Each cause comes with a confidence (`high|medium|low`)
and the evidence string. FIRMS or OSM being unreachable never fails the job: the cause is computed with what is
available, confidence drops and a warning is added.

**NDVI products** are computed from per-date NDVI maps the worker saves after every analysis (`ml/scenes.py`): a time
series, previews, and on request change zones between two dates and land-cover plots (`ml/ndvi_tasks.py`).

## Honest limits

- A real Copernicus analysis takes 10-25 minutes; the demo uses pre-computed areas. Challenge 4 districts are
  pre-computed by the ML side and imported, not computed by the API.
- Area at most 100 km² and bounding box at most 200 km² (pipeline limits); centre must be at 30-50 N, 50-90 E.
- `became` (what the land turned into, EuroSAT class in the original architecture) is **not implemented** (`not implemented`:
  an unverified field would do more harm than good) and is always `null`.
- The cause is a **presumption** from spectral and contextual evidence (no field data). `logging` and `degradation`
  are not validated against ground truth. `confidence` of a polygon is a ranking score inside one run, not a probability
  (`null` for the threshold model).
- NDVI change zones and plots use the saved NDVI maps (at most 640 px on the longest side), so their areas are accurate
  to about one map pixel. A **plot** is a connected ESA WorldCover patch, not a cadastral parcel, and `kind` is the
  land-cover class, not a crop species. Priority ranks plots whose NDVI falls; it says where to look, not what is wrong.
- Zones between June and July partly reflect seasonal change, not damage: compare dates of the same season (the
  recommended pair does).
- Very fresh imagery (last weeks) can fail the reflectance-scale check; the job then ends `failed` with a clear message.
- The API token is one static secret, not per-user authentication.

## Tests

```bash
cd backend && go vet ./... && go test ./...        # Go unit tests
./scripts/test-integration.sh                       # Go integration tests on real PostGIS + Redis (docker)
docker compose -f deploy/docker-compose.yml build worker
docker compose -f deploy/docker-compose.yml run --rm --no-deps -v "$PWD/ml:/app/ml" -v "$PWD/docs:/app/docs:ro" \
  --entrypoint sh worker -c "pip install -q pytest && python -m pytest -q tests"       # ML tests, no network
```

## If containers have no internet

Some networks (for example a phone hotspot) block container NAT traffic. Run the worker on the host network with a
local, untracked `deploy/docker-compose.override.yml` (`network_mode: host` for `worker`, Postgres and Redis published on
`127.0.0.1`).

## Use of AI

The hackathon rules allow AI tools. All three engineering parts of this project were built with AI assistance; this section lists what was generated, how it was checked, and what remained a human decision.

**Tools**
- Claude Code (Anthropic, Claude Opus) - code generation, refactoring, test writing, running the pipeline and adversarial code reviews in fresh read-only sessions.
- Claude (Anthropic, chat) - planning, writing the implementation prompts for Claude Code, checking reported numbers, and acting as a second image interpreter for validation labels.

**Backend and infrastructure** - Claude Code generated, from the architecture document, and verified by running: the Go API (`backend/`), migrations, docker-compose, Nginx config, `api/openapi.yaml`, the ML worker glue (`ml/worker.py`), the cause adapter (`ml/causes.py`), the scene/NDVI modules (`ml/scenes.py`, `ml/ndvi_tasks.py`), their tests, and this README.

**Frontend** - built with Claude against the `api/openapi.yaml` contract.

**ML pipeline** (`ml/pipeline`, `ml/training`, `ml/tools`, `ml/validation`, model `rf_v1`) - the code was generated by Claude Code from staged specifications written with Claude. The ML owner set the method and acceptance rules, reviewed every stage report, and decided on all trade-offs. Checks applied to AI-generated ML code:
- unit and end-to-end tests (285 passing), a dry-run cost and time estimate before every Copernicus run;
- an adversarial review by a separate AI session after each major stage; found bugs were fixed and the districts were re-run on a recorded commit (`run.json`);
- thresholds and rules (dNDVI -0.20, 0.5 ha minimum patch, cause rules, forest-context filter) were declared before looking at results; the one later change (logging threshold on background-normalised dNDVI) is documented with a sensitivity table in `docs/validation.md`;
- accuracy is reported against an independent product (Hansen Global Forest Change) and a manual stratified sample, not against the model's own output.

**AI in validation labels (disclosure)** - for the manual accuracy samples, Claude labelled the same image chips blind, as a second interpreter, and its labels were recorded before the human labels were read. Disagreements were adjudicated by the ML owner after seeing the AI's labels; for Bostanlyk all 19 disagreements were resolved in favour of the AI label. Both original label sets are kept in `docs/validation/labels/`, and `docs/validation.md` reports the metrics with the human's original labels as a sensitivity check (Bostanlyk precision 0.56 with final labels, 0.29 with the human's original labels).

**What AI did not decide** - the choice of data sources, the validation design, the acceptance thresholds, and what to claim in the results were human decisions. No result in this repository is an AI estimate without a computed source._

## Team

Backend and infrastructure: Haitov Ozodbek. ML: Kalashnikov Emil. Frontend: Tarasov Arseniy. Pitch: Ismailov Iskandar
