# Terraxis

**Satellite forest-loss detection: where the forest went, when, and probably why.**
Sentinel-2 in, dated loss polygons with a presumed cause out. Thresholds are declared in advance, every label carries its evidence, and results are checked against a control forest, Hansen GFC and a manual sample.

![Sentinel-2](https://img.shields.io/badge/Sentinel--2-L2A-0b7285)
![React](https://img.shields.io/badge/Frontend-React-61dafb)
![Go](https://img.shields.io/badge/API-Go-00add8)
![Python](https://img.shields.io/badge/ML-Python-3776ab)
![PostGIS](https://img.shields.io/badge/PostgreSQL-PostGIS-336791)
![Redis](https://img.shields.io/badge/Queue-Redis-dc382d)
![Docker](https://img.shields.io/badge/Run-Docker%20Compose-2496ed)
![NASA FIRMS](https://img.shields.io/badge/Fire%20check-NASA%20FIRMS-e8590c)

[Live demo](http://51.250.120.136/) · [Quick start](#quick-start) · [API contract](api/openapi.yaml) · [Validation report](docs/validation.md)

Contents: [What it does](#what-it-does) · [How it works](#how-it-works) · [Results](#results) · [Architecture](#architecture) · [Quick start](#quick-start) · [Configuration](#configuration) · [API](#api) · [Challenge 4 districts](#challenge-4-districts) · [Accuracy and validation](#accuracy-and-validation) · [Tests](#tests) · [Security and data](#security-and-data) · [Use of AI](#use-of-ai) · [Known limitations](#known-limitations) · [Repository layout](#repository-layout) · [Team](#team)

UzSpace hackathon, Deforestation Detection track. Give the platform a forest and a time range, and it tells you which patches lost their trees, in which year, how many hectares, and whether the signal looks like a fire, logging or slow degradation. For example: *"a 4 ha patch lost in 2023, compact shape, a road 0 m away, no fire hotspot nearby, so logging with medium confidence"*. It can also watch areas on a schedule and raise alerts, and it serves per-date NDVI products and pre-computed whole-district results.

> **The rule behind everything: thresholds are declared before the results are looked at, and every label can be traced back to the numbers that produced it.**

> ⚠️ **Causes are rule-based estimates without field data. Recall is not measured, and the second interpreter in the manual validation was an AI. See [Known limitations](#known-limitations).**

## What it does

| Area | What you get |
|---|---|
| **District results** | Whole-district forest loss for 2018-2025: annual pairs plus the mandatory 2018→2025 pair, dated by first detection |
| **Presumed cause** | Fire, logging or degradation per polygon with confidence and an evidence string; a `construction_signal` flag for clearing near roads |
| **Map and 3D** | Before / After / Loss layers, loss polygons coloured by cause, an optional 3D terrain view |
| **Patch table** | Every polygon with area, year, cause, confidence and evidence |
| **Downloads** | Summary CSV, loss GeoJSON, loss-year PNG and GeoTIFF, tree-cover GeoTIFF |
| **Workspace** | Live comparison of two dates over an area you draw (up to 100 km²), indicative |
| **Monitoring** | Scheduled re-analysis of areas with alerts when loss crosses a threshold |
| **NDVI products** | Time series, change zones between two dates, land-cover plots ranked by decline |

## How it works

```mermaid
flowchart LR
  A["Sentinel-2 L2A<br/>via openEO"] --> B["Summer median<br/>composites 2018-2025"]
  B --> C["Forest mask<br/>WorldCover 2020 ∪ 2021"]
  C --> D["Background<br/>normalisation"]
  D --> E["Threshold dNDVI_rel ≤ −0.20<br/>patch ≥ 0.5 ha"]
  E --> F["Dating:<br/>first detection wins"]
  F --> G["Rule-based<br/>causes"]
  H["NASA FIRMS, OSM roads<br/>dNBR, dNDBI"] --> G
  G --> I["GeoJSON, GeoTIFF, PNG<br/>result.json"]
```

1. **Summer composite.** Per pixel, the median of all cloud-free July-August observations (SCL mask). Summer is compared with summer to remove seasonal change, and the median ignores stray clouds.
2. **Forest mask.** ESA WorldCover 2020 ∪ 2021 tree cover, then a forest-context filter: 8-connected patches of at least 5 ha, more than 30 m from cropland and built-up land.
3. **Background normalisation.** The median dNDVI of stable forest in each pair is subtracted, so a region-wide drought drop is not reported as loss.
4. **Detection.** A loss is a patch with `dNDVI_rel ≤ −0.20` covering at least 0.5 ha. Both values were fixed in advance.
5. **Dating.** The year of loss is the first pair of consecutive years where the patch is found. Patches seen only in the 2018→2025 pair stay *undated* (slow degradation).
6. **Causes**, evaluated in this order:

| Rule | Class | Condition |
|---|---|---|
| 0 | Logging + `construction_signal` | dNDBI rise ≥ +0.10 and an OSM road within 200 m |
| 1 | **Fire** | dNBR ≥ 0.27 or a NASA FIRMS hotspot within 1 km during the pair; high or medium confidence only with a hotspot |
| 2 | **Logging** | dNDVI ≤ −0.30 and (Polsby-Popper compactness ≥ 0.4 or a road within 200 m) |
| 3 | **Degradation** | everything else |

*Worked example, fire id 11 (Zaamin, 2021): 2.01 ha, 5 FIRMS detections on 1 August 2021 at 0-340 m, dNBR 0.40, confidence high.*

Live analysis (Workspace, Monitoring) runs the same pipeline on a user-drawn area through the worker. It does **not** use background normalisation or the construction rule and works on the periods the user picks, so its causes are indicative only.

## Results

| District | Area | Loss detected (all years) | Polygons | Fire / logging / degradation (ha) | 2018→2025 pair |
|---|---|---|---|---|---|
| **Zaamin** | 2,625 km² | **11.74 ha** | 22 | 9.51 / 1.67 / 0.56 | 6.81 ha |
| **Bostanlyk** | 5,219 km² | **188.14 ha** | 394 | 54.26 / 127.16 / 6.72 | 115.23 ha |
| *Control forest (no logging)* | | *0.00 ha false loss* | 0 | | |

*The whole-period pair and the sum of annual pairs are different measurements and are not additive.*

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

Life of an analysis: `POST /api/analyses` inserts a row in `analysis_job` (`queued`) and pushes the id to Redis; the worker atomically moves it `queued → running`, reports progress (`stage`, `progress`), saves the result and sets `done` (or `failed` with a message, or `cancelled`). A finished identical analysis (area, periods, source and model version) is returned at once. Details: [`docs/architecture.md`](docs/architecture.md).

District results are **not** computed by the API: they take hours of Copernicus processing, so the ML side computes them offline and the API imports the committed files at start (see [Challenge 4 districts](#challenge-4-districts)).

## Quick start

Docker (Compose v2) is the only requirement.

```bash
cp deploy/.env.example deploy/.env      # optional: add your keys (see Configuration)
docker compose -f deploy/docker-compose.yml up --build
```

Open <http://localhost/> for the web app (Nginx serves the built frontend, `/api/` and `/layers/`). Check: `curl localhost/api/health` returns `{"postgres":"ok","redis":"ok"}`. All five services (postgres, redis, api, worker, nginx) report `healthy`. The deployed frontend is built in `real` mode: when the API is unreachable it shows an error, never demo data. District results (both Challenge 4 districts) are in **Monitoring → Districts**.

On the first start an empty database is filled with **pre-computed demo areas** (Namangan, Zaamin, Bostanlyk) together with their map layers, NDVI time series and scene images, so the demo works without internet or Copernicus access:

```bash
curl localhost/api/aois                                   # areas
curl -X POST localhost/api/analyses -H 'Content-Type: application/json' \
  -d '{"aoi_id":"<area id>","period_before":"2023-06-01/2023-08-31","period_after":"2024-06-01/2024-08-31"}'
# 200 with a finished result for the Namangan demo area; layers: http://localhost/layers/<job_id>/before_rgb.png
curl localhost/api/dates                                  # observation dates, allowed pairs, a recommended pair
```

Set `SEED_DEMO=false` to skip the demo data.

Optional monitoring (Prometheus, Grafana, node-exporter, cAdvisor, UIs on `127.0.0.1` only):

```bash
docker compose -f deploy/docker-compose.yml --profile monitoring up -d
```

The API exposes Prometheus metrics at `/api/metrics` (job counts by status, oldest queued or running job, districts loaded); Nginx does not publish it. Deploying to a VPS (TLS, backups, rollback): [`docs/deploy.md`](docs/deploy.md).

**If containers have no internet.** Some networks (for example a phone hotspot) block container NAT traffic. Run the worker on the host network with a local, untracked `deploy/docker-compose.override.yml` (`network_mode: host` for `worker`, Postgres and Redis published on `127.0.0.1`).

## Configuration

Secrets live only in `deploy/.env`, which git ignores; `deploy/.env.example` is the template.

| Variable | Purpose |
|---|---|
| `OPENEO_AUTH_CLIENT_ID`, `OPENEO_AUTH_CLIENT_SECRET` | Copernicus Data Space credentials (OIDC client credentials) for `source: copernicus`. Without them new Copernicus analyses fail with an authorization error. Create a client at <https://shapps.dataspace.copernicus.eu/dashboard> |
| `FIRMS_MAP_KEY` | NASA FIRMS key, used for fire evidence in the presumed cause. Without it the cause is still computed from spectral evidence only and the result carries a warning. Key: <https://firms.modaps.eosdis.nasa.gov/api/map_key/> |
| `ML_MODEL` | `rf` (Random Forest, default; `ml/artifacts/rf_v1.joblib` is in the repository, SHA-256 checked) or `threshold` (dNDVI baseline) |
| `API_TOKEN` | Optional static bearer token. When set, every `/api` request except `/api/health` needs `Authorization: Bearer <token>`. Empty means an open API. `/layers/` stays public. The bundled Nginx adds the header itself, so the token never reaches the browser bundle |
| `HTTP_PORT` | Host port of the web app (default 80) |
| `SEED_DEMO`, `SCHEDULER_TICK` | Load the bundled demo areas into an empty database (default `true`); monitor scheduler tick (default `1m`) |
| `DOMAIN`, `GRAFANA_PASSWORD` | VPS only: public domain for automatic TLS; Grafana admin password (see `docs/deploy.md`) |
| `ML_LOCAL_OFFSET` | `auto`, `0` or `-1000`: reflectance offset of your own GeoTIFFs (`source: local`) |
| `MAX_AREA_KM2` | Largest accepted area, default 100 (limit of the ML pipeline) |
| `JOB_TIMEOUT` | How long an analysis may stay `running` before it is marked `failed`; default 40 minutes |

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

Lists accept `limit` and `offset` and return the total in `X-Total-Count`. Errors share one format: `{"error":{"code","message"}}`.

## Challenge 4 districts

Whole-district annual loss 2018-2025 (Zaamin 2,625 km², Bostanlyk 5,219 km²) takes hours of Copernicus processing and credits, so it is computed offline by the ML side (`python -m pipeline.challenge`, see [`ml/README.md`](ml/README.md)) and **imported, never computed by the API**. Layout committed by the ML side:

```
outputs/challenge4/<name>/result.json            # schema 1.1
outputs/challenge4/<name>/loss_<name>.geojson    # loss polygons (year, presumed_cause, construction_signal, ...)
outputs/challenge4/<name>/layers/*.png, summary_*.csv, *.tif, README
```

At every API start the folder is read (mounted read-only at `/data/challenge4`, `DISTRICTS_DIR`): `result.json` is validated and stored as JSON, and `loss_<name>.geojson` is loaded into PostGIS (`district_loss`), so `/districts/{name}/loss` filters by year, cause, size and bounding box in SQL. A district folder removed from `outputs/challenge4/` disappears from the API at the next start. The import takes seconds and needs no openEO. Layers and downloads are served by Nginx under `/layers/challenge4/<name>/`. To load new results, put the folders in `outputs/challenge4/` and run `docker compose -f deploy/docker-compose.yml restart api`.

`construction_signal` (boolean per polygon) is the ML flag for clearing or construction evidence; such polygons keep `presumed_cause = logging`, so there is no fourth cause class. Show it on the map as a flag.

## Accuracy and validation

Three independent checks, each with its own caveats:

| Check | Result |
|---|---|
| **Control forest** (no logging) | **0.00 ha** false loss (0.53 ha without normalisation) |
| **Hansen GFC v1.13** (a reference, not the truth; 30 m) | Zaamin 2021→22: precision 0.67, recall 0.37, F1 0.48 (0.72 with a 30 m tolerance). Bostanlyk: F1 about 0.03, because Hansen sees 2.7-10 ha where we see 25-115 ha |
| **Manual sample**, Bostanlyk 2023→24 (60 points, 57 used) | Precision **0.56** [0.37, 0.73] with final labels, **0.29** [0.15, 0.47] with the first interpreter's original labels. Recall is **not** claimed |

Method: stratified random sampling with design-based estimation and 95% Wilson intervals. False alarms are mostly harvested fields; true losses are mostly clearing for construction. Method, label files and the AI-labelling disclosure: [`docs/validation.md`](docs/validation.md).

## Tests

```bash
cd backend && go vet ./... && go test ./...        # Go unit tests
./scripts/test-integration.sh                       # Go integration tests on real PostGIS + Redis (docker)
docker compose -f deploy/docker-compose.yml build worker
docker compose -f deploy/docker-compose.yml run --rm --no-deps -v "$PWD/ml:/app/ml" -v "$PWD/docs:/app/docs:ro" \
  --entrypoint sh worker -c "pip install -q pytest && python -m pytest -q tests"       # ML tests, no network
```

## Security and data

- Secrets live only in git-ignored env files (`deploy/.env`; `ml/.env` for offline ML runs) and are never committed.
- `API_TOKEN` is one static bearer secret, not per-user authentication; Nginx adds it server-side, so it never reaches the browser bundle.
- The committed results (`outputs/challenge4/`) are derived products (GeoJSON, GeoTIFF, PNG, CSV), about 80 MB in total. Raw imagery and the download cache are not committed (`data/` holds only a placeholder).

## Use of AI

The hackathon rules allow AI tools. All three engineering parts of this project were built with AI assistance; this section lists what was generated, how it was checked, and what remained a human decision.

**Tools**
- Claude Code (Anthropic, Claude Opus): code generation, refactoring, test writing, running the pipeline and adversarial code reviews in fresh read-only sessions.
- Claude (Anthropic, chat): planning, writing the implementation prompts for Claude Code, checking reported numbers, and acting as a second image interpreter for validation labels.

**Backend and infrastructure.** Claude Code generated, from the architecture document, and verified by running: the Go API (`backend/`), migrations, docker-compose, Nginx config, `api/openapi.yaml`, the ML worker glue (`ml/worker.py`), the cause adapter (`ml/causes.py`), the scene and NDVI modules (`ml/scenes.py`, `ml/ndvi_tasks.py`), their tests, and this README.

**Frontend.** Built with Claude against the `api/openapi.yaml` contract.

**ML pipeline** (`ml/pipeline`, `ml/training`, `ml/tools`, `ml/validation`, model `rf_v1`). The code was generated by Claude Code from staged specifications written with Claude. The ML owner set the method and acceptance rules, reviewed every stage report, and decided on all trade-offs. Checks applied to AI-generated ML code:
- unit and end-to-end tests (285 passing), and a dry-run cost and time estimate before every Copernicus run;
- an adversarial review by a separate AI session after each major stage; found bugs were fixed and the districts were re-run on a recorded commit (`run.json`);
- thresholds and rules (dNDVI -0.20, 0.5 ha minimum patch, cause rules, forest-context filter) were declared before looking at results; the one later change (logging threshold on background-normalised dNDVI) is documented with a sensitivity table in `docs/validation.md`;
- accuracy is reported against an independent product (Hansen Global Forest Change) and a manual stratified sample, not against the model's own output.

**AI in validation labels (disclosure).** For the manual accuracy samples, Claude labelled the same image chips blind, as a second interpreter, and its labels were recorded before the human labels were read. Disagreements were adjudicated by the ML owner after seeing the AI's labels; for Bostanlyk all 19 disagreements were resolved in favour of the AI label. Both original label sets are kept in `docs/validation/labels/`, and `docs/validation.md` reports the metrics with the human's original labels as a sensitivity check (Bostanlyk precision 0.56 with final labels, 0.29 with the human's original labels).

**What AI did not decide.** The choice of data sources, the validation design, the acceptance thresholds, and what to claim in the results were human decisions. No result in this repository is an AI estimate without a computed source.

## Known limitations

**Detection and causes (ML)**
1. Normalisation **under-estimates burn area** (fire id 11: 2.01 ha versus about 11.6 ha without it).
2. A fire inside the July-August window is **diluted** by the median composite.
3. The 2018→2025 layer **inflates fires**: the FIRMS window covers all seven years. The 1 km FIRMS radius also catches **field burning** at the forest edge.
4. **Fields and orchards** inside the forest mask cause false alarms. WorldCover **under-maps sparse juniper** (Dynamic World shows +43% and +90% tree area).
5. **Recall is not measured**, and the second interpreter was an AI. Causes are presumptions without field data (`logging` and `degradation` are not validated against ground truth). Terrain shadows on steep slopes are not corrected.
6. The cause of the region-wide NDVI drop in 2021 and 2025 is not established (probably weather).

**Platform**
- A real Copernicus analysis takes 10-25 minutes; the demo uses pre-computed areas. Challenge 4 districts are pre-computed by the ML side and imported, not computed by the API.
- Area at most 100 km² and bounding box at most 200 km² (pipeline limits); the centre must be at 30-50 N, 50-90 E.
- `became` (what the land turned into) is **not implemented** and is always `null`: an unverified field would do more harm than good.
- `confidence` of a polygon is a ranking score inside one run, not a probability (`null` for the threshold model).
- NDVI change zones and plots use the saved NDVI maps (at most 640 px on the longest side), so their areas are accurate to about one map pixel. A **plot** is a connected ESA WorldCover patch, not a cadastral parcel, and priority says where to look, not what is wrong.
- Zones between June and July partly reflect seasonal change, not damage: compare dates of the same season (the recommended pair does).
- Very fresh imagery (last weeks) can fail the reflectance-scale check; the job then ends `failed` with a clear message.

## Repository layout

```
.
├── api/openapi.yaml       # API contract
├── backend/               # Go API, migrations, demo seed
├── web/                   # React frontend
├── ml/                    # Python pipeline, worker, training, tests
│   └── pipeline/          # compositing, mask, detection, causes, packaging
├── outputs/challenge4/    # committed district results (zaamin, bostanlyk)
├── deploy/                # docker-compose, Nginx, Caddy, monitoring
├── docs/                  # architecture, deploy, validation (+ label files)
├── scripts/               # integration tests and helpers
└── data/                  # local cache (git-ignored, placeholder only)
```

## Team

| | Role |
|---|---|
| **Kalashnikov Emil** | ML: pipeline, causes, validation |
| **Haitov Ozodbek** | Backend and infrastructure |
| **Tarasov Arseniy** | Frontend |
| **Ismailov Iskandar** | Pitch |
