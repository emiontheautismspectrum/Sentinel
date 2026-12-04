# ML pipeline: forest loss from Sentinel-2

Command-line pipeline that takes one area of interest (AOI) and two date periods,
downloads Sentinel-2 L2A imagery, removes clouds, builds median composites,
computes vegetation indices, flags forest loss with a dNDVI threshold, turns the
loss into polygons with areas in hectares, writes map layers and, optionally,
compares the result with Hansen Global Forest Change.

No model training in this stage; results are files under `data/` (not in git).

## Setup (Windows PowerShell, Python 3.11)

Run from the repository root:

```powershell
python -m venv ml\.venv
ml\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r ml\requirements.txt
pip install -e ml            # makes `python -m pipeline.run` work from the repo root
```

On Linux/macOS use `source ml/.venv/bin/activate`; everything else is the same.

## Credentials

Copy `ml/.env.example` to `ml/.env` (gitignored) and fill in what you need.

- **Copernicus Data Space (needed only to download new Sentinel-2 data; runs
  whose data is already in `data/cache/` need no login).** Two ways to log in:
  - *Browser login (personal use).* Leave `OPENEO_AUTH_CLIENT_ID` and
    `OPENEO_AUTH_CLIENT_SECRET` empty. The first download prints a login URL
    (OIDC device code flow); log in with your CDSE account. The openeo client keeps
    a refresh token in its own config folder, so later downloads do not ask again.
  - *Client credentials (scripts, servers).* Set both `OPENEO_AUTH_CLIENT_ID` and
    `OPENEO_AUTH_CLIENT_SECRET` (OIDC client credentials flow; CDSE documents
    registering personal OAuth clients at
    https://shapps.dataspace.copernicus.eu/dashboard). `OPENEO_AUTH_PROVIDER_ID` is
    needed only for a non-default provider. Setting only one of the two variables
    is always an error.

  Whether a browser login may start depends on the mode. In a terminal the run is
  interactive. When stdin is not a terminal (a scheduled job, a backend worker,
  stdin redirected from `NUL` or `/dev/null`, an IDE or agent shell) it is
  non-interactive: no browser login, and without client credentials the download
  stops at once with a clear error. `--interactive` / `--non-interactive`
  override the detection; use `--interactive` from a non-terminal shell to reuse
  the stored refresh token.
- **Google Earth Engine (optional).** Set `EE_PROJECT` to your Cloud project and run
  `earthengine authenticate` once. Then Hansen GFC is read through Earth Engine;
  without it the public Hansen tiles are downloaded directly. ESA WorldCover is
  always read directly from its public bucket. No other credentials are needed.

## Run

```powershell
python -m pipeline.run `
  --aoi ml/aois/uz_demo_namangan.geojson `
  --before 2023-06-01/2023-08-31 `
  --after 2024-06-01/2024-08-31 `
  --source copernicus `
  --evaluate
```

Useful flags: `--threshold -0.25` (dNDVI threshold), `--min-area-ha 1.0`,
`--run-id my_run` (letters, digits, `_`, `-`; an existing folder is refused
unless `--overwrite`), `--source local --inputs-dir data/inputs` with
`--local-offset {auto,0,-1000}` and the per-period `--local-offset-before` /
`--local-offset-after` (see "Local input format"),
`--allow-old-mask` (with `--evaluate`: evaluate a "before" period that starts
before 2021, the WorldCover year; otherwise refused), `--allow-outside-region`
(accept an AOI centroid outside lat 30..50 / lon 50..90, otherwise refused as
likely swapped coordinates), `--update-docs` (with `--evaluate`: rebuild the
tables in `docs/validation.md` from all runs in `data/results`), `-v` (debug
logs). Expected failures (bad AOI, too cloudy, auth missing, network, inputs
with unclear scaling) print one error line and exit with code 2.

`SENTINEL_DATA_DIR` (environment or `ml/.env`) moves `data/` elsewhere. AOIs are
limited to 100 km2 and their bounding box to 200 km2 (`config.py`).

AOIs in `ml/aois/` (all in Uzbekistan; roles and results in `docs/validation.md`):
`uz_demo_namangan` (demo; tree cover loss in 2024, likely a plantation or
orchard on the floodplain, not natural forest), `uz_test_zaamin` (Hansen loss
2022), `uz_demo_bostanliq` (Hansen loss 2025, visible from summer 2026),
`uz_control_ugam` (stable-forest control, open canopy, no Hansen loss 2001-2025) and
`uz_negative_syrdarya` (forest mask check: irrigated fields outside the mask).

Tests (no network): `pytest ml`

### Outputs: `data/results/<run_id>/`

| File | Content |
|---|---|
| `result.json` | contract for backend/frontend (below) |
| `metrics.json` | validation metrics (with `--evaluate`) |
| `before_rgb.png`, `after_rgb.png`, `loss_mask.png` | map layers, EPSG:3857, transparent where no data |
| `polygons.geojson` | same polygons as in `result.json` |
| `composite_{before,after}.tif`, `..._count.tif` | median reflectance (6 bands) and number of clear observations |
| `indices_{before,after}.tif` | NDVI, NBR, NDMI |
| `forest_before.tif`, `dndvi.tif`, `loss_mask.tif`, `hansen_loss.tif` | intermediate rasters in the UTM grid (`hansen_loss.tif` only when Hansen has labels for the window) |

A run writes into a staging folder `data/results/.<run_id>.partial-<pid>` and
renames it to `data/results/<run_id>` only when everything succeeded; with
`--overwrite` the old folder is first renamed to `.<run_id>.old-<pid>` and deleted
after the switch. A failed run removes its staging folder. If the final rename is
refused (on Windows: a file of the folder is open in Explorer, an editor or an
antivirus scan), the run stops with one error line that names the folder holding
the new results; the previous results stay as they were. Such leftover
`.partial-*` / `.old-*` folders are never read by `pipeline.report`; move or
delete them by hand.

Downloads are cached in `data/cache/` (Sentinel-2 per AOI + period + bands, and
reference rasters per grid), so reruns do not download again.

### result.json

```json
{
  "job_id": "<run_id>",
  "aoi_id": "<aoi name>",
  "period_before": "YYYY-MM-DD/YYYY-MM-DD",
  "period_after": "YYYY-MM-DD/YYYY-MM-DD",
  "stats": { "forest_area_ha": 0.0, "loss_area_ha": 0.0, "loss_percent": 0.0 },
  "polygons": { "type": "FeatureCollection", "features": [] },
  "layers": {
    "before_rgb": "/layers/<run_id>/before_rgb.png",
    "after_rgb": "/layers/<run_id>/after_rgb.png",
    "loss_mask": "/layers/<run_id>/loss_mask.png",
    "bounds": [[0.0, 0.0], [0.0, 0.0]]
  },
  "model": { "version": "threshold_v1", "params": {} }
}
```

- `polygons`: EPSG:4326, one feature per loss patch, largest first, with feature
  `id` and properties `area_ha`, `cause` (null), `became` (null), `confidence`
  (null for the threshold model).
- `loss_percent` = loss area / forest area before x 100. If forest area is 0 it is
  0 and a `warnings` list is added.
- `warnings` is optional (present only when non-empty). Besides zero forest it
  carries: periods covering different months, a "before" period older than the
  WorldCover 2021 mask, an AOI outside the expected region (with
  `--allow-outside-region`), local files dropped (fully cloudy or without usable
  offset evidence) and a `--local-offset` value that disagrees with the files'
  evidence. `metrics.json` repeats the same list.
- Layer URLs are `/layers/<run_id>/<name>.png`; the files are in
  `data/results/<run_id>/`, so the backend serves that folder under `/layers/`.
- `bounds` = `[[south, west], [north, east]]` in EPSG:4326 of the PNGs.

## What each step does

| Step | Module | What it does |
|---|---|---|
| AOI | `aoi.py` | Reads one Polygon (EPSG:4326, UTF-8 with or without BOM), checks validity, the 100 km2 area and 200 km2 bounding-box limits and the expected region, picks the UTM zone of its centroid and builds a 10 m grid snapped to whole pixels. All raster work and areas use this CRS. |
| Fetch | `sources/copernicus.py` | Runs an openEO batch job on CDSE: `load_collection(SENTINEL2_L2A, bands, bbox, period, max_cloud_cover=80)` -> `resample_spatial(10 m, UTM, nearest)` -> one GeoTIFF per date, cached. |
| Fetch (offline) | `sources/local_files.py` | Same contract from GeoTIFFs in `data/inputs/`, with value-type, offset and plausibility checks (see below). |
| Cloud mask | `processing/cloud_mask.py` | Drops observations whose SCL class is 0, 1, 3, 8, 9, 10 or 11, or whose reflectance is no data. |
| Composite | `processing/composite.py` | Per-pixel median of the clear observations plus their count; fails if more than 30 % of the AOI has no clear observation. |
| Indices | `processing/indices.py` | NDVI, NBR, NDMI; zero denominators and no data become NaN without numpy warnings. |
| Forest mask | `reference/worldcover.py` | ESA WorldCover 2021 class 10 (Tree cover), nearest-neighbour onto the grid. |
| Detection | `models/threshold.py` | Loss = forest before AND dNDVI <= -0.20 (default, `config.py`), only where NDVI exists in both periods. |
| Polygons | `postprocess/vectorize.py`, `area.py` | Polygonizes the mask (4-connectivity), drops patches < 0.5 ha, areas in hectares from the UTM geometry, exports EPSG:4326. |
| Layers | `layers.py` | RGB (B04/B03/B02) with a shared 2-98 % stretch and the loss mask, warped to EPSG:3857 and saved as RGBA PNGs. |
| Reference | `reference/hansen.py` | Hansen GFC `lossyear` and `treecover2000`, nearest-neighbour from 30 m to 10 m; label = loss year in [midpoint year of before, midpoint year of after]; `--evaluate` needs periods of at most 12 months. |
| Validation | `validation.py`, `report.py` | Precision, recall, F1, IoU, confusion matrix and loss areas inside the forest mask; `python -m pipeline.report` fills the metrics table and the AOI table in `docs/validation.md`. |

All thresholds and defaults are in `pipeline/config.py`.

### Reflectance scaling

Reflectance = DN x 0.0001. Sentinel-2 L2A products from processing baseline 04.00
(25 Jan 2022) carry a `BOA_ADD_OFFSET` (SentiWiki, S2 products). The CDSE openEO
`SENTINEL2_L2A` collection metadata (`summaries.raster:bands`) states
`scale 0.0001, offset 0` for every spectral band, i.e. the backend already removes
that offset, so no offset is applied (`S2_DN_OFFSET = 0`). Each downloaded scene
is still checked against clear water (dark target, see below); a contradiction
stops the run.

### Local input format (`--source local`)

One GeoTIFF per acquisition date anywhere under `data/inputs/`, the date in the
file name as `YYYY-MM-DD` or `YYYYMMDD`. Bands B02, B03, B04, B08, B11, B12 and
SCL, identified by band descriptions or, without descriptions, exactly these 7
bands in this order. Any CRS/resolution; bands are resampled onto the 10 m grid
with nearest neighbour.

- **Value types.** Integer bands are DN (reflectance x 10000, possibly + 1000).
  Float bands are accepted only as reflectance 0..1: the 1st-99th percentile of
  clear values must lie in -0.2..1.5 and the 99th percentile must be at least
  0.05. They become DN = round(reflectance x 10000) before the offset is applied.
  Other float files are refused.
- **Offset: `--local-offset 0` or `-1000` (recommended at the hackathon once the
  data product is known).** Raw products from processing baseline 04.00 store
  DN = reflectance x 10000 + 1000. With an explicit value, that offset is applied
  to every local file. The evidence below is still collected, and a disagreement
  only adds a warning to `result.json`. Use `0` for harmonized data (CDSE openEO
  output, e.g. a `data/cache/s2/<key>/` folder, or ESA products before baseline
  04.00) and `-1000` for raw ESA products from baseline 04.00.
- **Offset: `--local-offset auto` (default) never guesses.** Per file:
  - A -1000 tag (`BOA_ADD_OFFSET*`, `PROCESSING_BASELINE` >= 04.00, or a GDAL
    band scale 0.0001 with offset -0.1) is accepted only if the values confirm
    it: at most 0.1 % of the clear B02-B04 values below DN 1000 (with the offset,
    anything below would be negative reflectance), and clear water, if present,
    not dark. If the values contradict the tag (e.g. a double offset), the run is
    refused. If there are too few clear values to confirm, the file is dropped.
  - A 0 tag is accepted unless clear water shows the offset.
  - Without a tag, only a dark target decides: the 10th percentile of B12 over
    clear water (SCL 6, at least 20 pixels in a 1:4 decimated read). Below DN 1000
    means no offset, at or above means offset. "No visible values below 1000"
    alone never decides -1000, because bright bare scenes (desert, snow, bright
    soil) also have none. B12 is used, not B08: in the cached CDSE scenes (no
    offset) turbid Syr Darya water reached a B08 10th percentile of 1543, while
    B12 stayed at or below 592 in all 71 scenes with water.
  - A file without a tag and with fewer than 1000 clear visible values is dropped
    with a warning. It never takes the offset of the other files. A file without
    a tag and without clear water stops the run with a hint to use
    `--local-offset`.
  - Files of one period that disagree are refused.
- **Before and after with different offsets** (periods on both sides of processing
  baseline 04.00, e.g. raw ESA summer 2021 vs summer 2022). This is accepted only
  when the offset of each period is confirmed on its own, and each period is then
  harmonized with its own offset. A period counts as confirmed when every file has
  metadata and the values agree with it: at most 0.1 % of clear visible values below
  DN 1000 for -1000, at least 1 % for 0, or clear water agreeing. An explicit
  offset for that period also counts. A file decided by clear water alone (no
  metadata) does not confirm its period. Otherwise the pair is refused, and the
  error names the unconfirmed period. `metrics.json` records per period
  `input_boa_offset`, `input_offset_confirmed` and `input_offset_basis`.
- **Per-period flags.** `--local-offset-before` and `--local-offset-after` take the
  same values as `--local-offset` and override it for their period only, e.g.
  `--local-offset-before 0 --local-offset-after -1000` for raw ESA products from
  before and after baseline 04.00.
- **Dropped files (every mode).** Fully cloudy files, and float files with too few
  clear values (under 100) to verify, are dropped with a warning in `result.json`.
  If no file of a period is left, the period is refused.
- **Plausibility (every file).** After harmonization the median B08 of clear
  vegetation and bare-land pixels (SCL 4, 5) must be 500..8000 DN, checked when a
  file has at least 100 such pixels and they are at least 10 % of its pixels with
  data; otherwise the run is refused and names the file. Mostly cloudy scenes are
  not judged: their few "clear land" pixels are often cloud edges (two cached CDSE
  scenes had a median B08 of 6000..8500 that way, while the 357 judged cached
  scenes had 1964..4768). This catches gross errors (reflectance in percent, DN x 10). A +-1000
  offset error stays inside the window, which is why the offset rules above exist.
- **No data.** -32768 (and NaN in float files) and the file's declared nodata value
  are always no data. DN 0 is no data only when the file declares no nodata value
  or carries the offset (ESA convention); with a declared nodata such as -32768
  (CDSE output), 0 is a value.
- **Known limits.**
  - Auto mode needs a tag or clear water in each file, so dry scenes without water
    need `--local-offset` (or the per-period flags).
  - A pair whose periods have different offsets but are not both confirmed (e.g.
    untagged files decided by clear water only) is refused. Pass the per-period
    flags if you know the products.

## Deviations from the brief

- **Package versions.** The newest releases of rasterio (1.5.x), numpy (2.5.x)
  and pyproj (3.8.x) require Python >= 3.12, so the newest versions that support
  Python 3.11 are pinned (rasterio 1.4.4, numpy 2.4.6, pyproj 3.7.2). All others
  are the current releases as of 2026-12-04.
- **Extra setup step** `pip install -e ml` (with a minimal `ml/pyproject.toml`) so
  the brief's command `python -m pipeline.run --aoi ml/aois/...` works from the
  repository root.
- **Extra modules** beyond the suggested layout: `errors.py`, `period.py`,
  `raster_io.py`, `result.py` (result.json contract + checker), `report.py`
  (docs table generator), `reference/_warp.py` (shared tile reader).
- **SCL class 1** (saturated or defective) is masked in addition to the classes
  listed in the brief. Class 2 (cast shadows) is kept.
- **20 m bands** (B11, B12, SCL) are put on the 10 m grid with nearest neighbour,
  not interpolated, so no new reflectance values are invented and SCL stays
  categorical.
- **Map layers are in EPSG:3857**, not in the UTM grid: web maps draw image
  overlays linearly in Web Mercator, so a UTM image would be rotated relative to
  the polygons. `bounds` keep the requested `[[south, west], [north, east]]` form.
- **result.json** additionally has an optional `warnings` list (the brief asks for
  it when forest area is 0; it is also used for the season warning) and a
  standard GeoJSON `id` on each feature.
- **Layer files location**: written to `data/results/<run_id>/` next to
  `result.json`; the backend maps `/layers/<run_id>/` to that folder.
- **ESA WorldCover** is read only by direct download (public Cloud Optimized
  GeoTIFFs); Earth Engine is used only for Hansen, as the fallback order in the
  brief describes.
- **Evaluation domain** excludes forest pixels without a clear observation instead
  of counting them as "no loss"; their number is reported.
- **Hansen version**: the latest is GFC-2025-v1.13 (loss up to 2025; Earth Engine
  asset `UMD/hansen/global_forest_change_2025_v1_13`). Its download page still says
  "1-20" for `lossyear` while the Earth Engine catalog says 1-25 for 2001-2025; the
  code follows the catalog (value k = year 2000 + k).
- **openEO endpoint**: CDSE documents two endpoints; the core one
  (`openeo.dataspace.copernicus.eu`) is used, overridable with `OPENEO_URL`.
- **openEO download**: a batch job (one GeoTIFF per date) instead of a synchronous
  download, because a time series cannot be returned as a single GeoTIFF; cloud
  masking and compositing run locally so both sources share one code path.

## AI assistance

Significant AI-generated parts: the code in `ml/pipeline/`, the tests in
`ml/tests/`, this README and `docs/validation.md` were generated with Claude Code
(Claude Opus 5.5) from the team's written brief, which fixed the method, the
stack, the steps and the output contract. The team reviews it and must be able to
explain every step listed above.
