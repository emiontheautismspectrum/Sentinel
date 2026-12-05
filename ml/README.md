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
  `id` and properties `area_ha`, `cause` (null), `became` (null), `confidence`.
- `confidence`: the field name is kept for the result contract, but the value is
  not a calibrated probability. For the RF it is the mean of the forest's
  predicted probability over the polygon's pixels (`class_weight="balanced"`, no
  calibration step); pixels are mapped as loss only at or above the model's
  threshold (0.93 for `rf_v1`), so every polygon scores near the top of the range.
  It ranks the polygons of one run, nothing more. It is null for the threshold
  model. Do not show it to users as a percentage or as "probability of loss".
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
- **Schema versions.** A document without `schema_version` is version 1.0 (what
  `pipeline.run` writes, exactly the keys above). Version 1.1 (Challenge 4 district
  results, below) only adds optional members: `schema_version: "1.1"`, extra feature
  properties, `cause` = presumed cause instead of null, and `periods`, `area`,
  `downloads`, `summary`, `legend`, `notes`. A 1.0 reader that ignores unknown keys
  reads a 1.1 document unchanged. Examples: `docs/examples/result_v1.0.json`,
  `docs/examples/result_v1.1_challenge4_annual.json` (all pairs, `uz_control_ugam`),
  `docs/examples/result_v1.1_challenge4.json` (Zaamin, 2018->2025 only); checker: `pipeline.result.shape_errors`.
  Both are real results with the polygon list cut to 3.

**Version 1.1 members** (written by `pipeline.challenge`; `job_id` = `challenge4_<name>`,
layer and file URLs under `/layers/challenge4/<name>/`):

- Top level (`period_*`, `stats`, `polygons`, `layers`) = the long pair 2018->2025,
  so a 1.0 client shows the mandatory map. Its features carry the 1.0 properties
  (`cause` = presumed cause, `became` and `confidence` null) plus every field of the
  loss GeoJSON (`year`, `dating`, `presumed_cause`, `cause_confidence`, ...).
- `periods`: one entry per pair, for period selection: `id` (`"2018_2019"`), `kind`
  (`annual` | `period`), `year` (after-year, null for the long pair), `period_before`,
  `period_after`, `forest_mask`, `stats` (same keys as the top level; annual loss =
  loss first detected in that pair), `layers` (`before_rgb`, `after_rgb`,
  `loss_mask`, `bounds`), `polygons_url` (GeoJSON of that period, for export).
- `area`: `name`, `kind` (`district` | `aoi`), `area_km2`, `domain_km2`, `epsg`, `source`.
- `downloads`: URLs of `loss_geojson`, `loss_period_geojson`, `tree_cover_tif`,
  `loss_year_tif`, `summary_csv`, `loss_year_png`.
- `summary`: `by_year` and `by_cause`, rows of the summary CSV (`year`,
  `presumed_cause`, `area_ha`, `polygons`).
- `legend`: `loss_year` = colour of each year in `loss_year.png`, plus `undated`.
- `notes`: list of plain-language caveats to show next to the map.

## Challenge 4: districts, annual loss 2018-2025

The official brief (Challenge 4): Zaamin district (Jizzakh) and Bostanlyk district
(Tashkent), forest loss 2018-2025 down to 0.1-0.5 ha, loss year, presumed cause.

```powershell
python -m pipeline.challenge --district zaamin --dry-run            # estimate time + openEO credits first
python -m pipeline.challenge --district zaamin --allow-long --fetch-only   # only download the composites
python -m pipeline.challenge --district zaamin --pairs period       # mandatory 2018->2025 pair only
python -m pipeline.challenge --district zaamin --years 2018-2025    # annual pairs + 2018->2025
python -m validation.challenge4 hansen --district zaamin            # accuracy vs Hansen GFC
python -m validation.challenge4 label-sheet --district bostanlyk    # blank sheet for manual labels
python -m validation.c4_archa --district all                        # Dynamic World vs WorldCover check
python -m validation.c4_context --run zaamin                         # land cover around each loss polygon
python -m validation.c4_mask_effect --district all                   # what the forest-context filter removes
python -m validation.c4_radiometry --district all                    # yearly composite medians over stable forest
python -m pipeline.challenge --district zaamin --no-forest-filter --out-name zaamin_nofilter   # comparison run
python -m pipeline.challenge --district zaamin --raw-dndvi --out-name zaamin_rawdndvi   # without normalisation
python -m validation.challenge4 hansen --run zaamin_nofilter --district zaamin            # the comparison run
python -m validation.challenge4 hansen --district zaamin --common-with zaamin_nofilter   # before/after, same domain
python -m validation.challenge4 report                              # "Challenge 4" section of docs/validation.md
```

Flags: `--district zaamin|bostanlyk|all` or `--aoi <file>` (same product on one AOI),
`--years 2018-2025`, `--season 07-01/08-31`, `--min-patch-ha X`, `--pairs all|period`,
`--no-firms`, `--no-osm`, `--dry-run`, `--allow-long` (run although the dry-run
estimate is over 60 min), `--interactive` (allow an openEO browser login; by default
the command never prompts and uses client credentials or the stored refresh token).

**Rules fixed before any July-August run** (`config.py`, `pipeline/cause.py`):
- Composites strictly **July-August** (`C4_SEASON`; snow until May-June, grass
  senescence later). `pipeline.run`, its tests and the Level 1 AOIs keep June-August.
- dNDVI threshold **-0.20**, unchanged (`DNDVI_THRESHOLD`).
- Minimum patch: run `uz_control_ugam` (no Hansen loss 2001-2025) through the whole
  product at 0.1 ha; if the area it maps as loss is under 1 ha, the default is
  0.1 ha, otherwise 0.5 ha (`C4_MIN_PATCH_*`). Result in `docs/validation.md`.
- Forest mask of a pair (stage 4, `config.baseline_mask_years`, `pipeline/c4/forest.py`):
  pairs that start before 2021 use the **union** of ESA WorldCover 2020 (v100) and 2021
  (v200) tree cover; later pairs WorldCover 2021. The two maps come from different
  algorithm versions, so pixels in one map only are not evidence of change (ESA
  WorldCover 2021 v200 user manual; https://zenodo.org/records/7254221). Stage 3 used
  WorldCover 2020 alone before 2021.
- **Background normalisation of dNDVI** (stage 4, pre-declared, `config.C4_DNDVI_NORMALISE`):
  per pair, the median dNDVI of stable forest (forest mask, domain, valid in both years,
  minus the pixels the threshold flags on the raw dNDVI) is subtracted before the
  unchanged -0.20 threshold and 0.5 ha minimum. It removes region-wide shifts such as
  the 2021 and 2025 drop of forest NDVI (haze, drought, illumination); a real clearing
  stays far below the background. Polygon `mean_dndvi` is then the relative value;
  `run.json` / result `params.dndvi_background` give the subtracted median per pair.
  `--raw-dndvi` (with `--out-name`) runs without it, for comparison.
- **Forest-context filter** (fixed before any run with it): a tree pixel stays only if
  its 8-connected tree-cover patch is at least **5 ha** and no WorldCover cropland (40)
  or built-up (50) pixel of the same year(s) lies within **30 m**. It removes tree rows
  along fields, trees in villages and towns, and small orchards. `--no-forest-filter`
  (with `--out-name`) runs without it, for comparison.

**Study areas.** `ml/aois/districts/{zaamin,bostanlyk}.geojson` from geoBoundaries
(UZB ADM2, CC BY 3.0 IGO; `python ml/tools/fetch_districts.py`, details in
`ml/aois/districts/SOURCE.md`). Grid: UTM 42N, 10 m, aligned to 10 km. Processing
domain: district & (WorldCover 2020 OR 2021 tree cover, grown by 100 m), rounded up to
1 km cells; imagery is requested only for those cells, per 10 km tile.

**Composites** (`pipeline/c4/composites.py`). One openEO batch job per year on CDSE:
`SENTINEL2_L2A`, July-August, the same SCL classes removed as in `pipeline.run`,
per-pixel median and the count of clear observations computed on the backend (the
district is far too large to download every scene), one GeoTIFF per tile. Cached per
tile and year in `data/cache/c4/composites/` (`tiles.json` lists every job's credits
and timings); reruns request only missing tiles. Because the per-scene offset checks
of the local path cannot run on a backend composite, every year's median over tree
cover must be plausible (B02 <= 0.08: an un-removed offset would add 0.1). CDSE ran
two batch jobs at a time in our tests (more gave HTTP 429), so jobs are capped at two
and retried on 429. Sentinel-2 L2A exists in CDSE for July-August 2018 over both
districts (Collection 1, processing baseline 05.00; checked in the STAC catalogue).

**Detection, dating** (`pipeline/c4/series.py`, `dating.py`). Every consecutive pair
2018->2019 ... 2024->2025 and 2018->2025 runs the `threshold_v1` rule with its pair's
forest mask; the minimum patch filter (4-connected) runs over the whole district. A
pixel's year is the after-year of the first annual pair in which it is detected;
pixels found only in 2018->2025 are undated. No month: one composite per year.

**Presumed cause** (`pipeline/cause.py`, rules in its docstring, written before any
result): fire if mean dNBR >= 0.27 or a FIRMS hotspot within 1 km between the two
composites; logging if not fire, mean dNDVI <= -0.30 and (Polsby-Popper >= 0.4 or an
OSM road/track within 200 m); otherwise degradation; plus `cause_confidence` and
`cause_evidence`. Stage 4 (written before any stage-4 output): `construction_signal` =
mean dNDBI (NDBI = (B11 - B08) / (B11 + B08), after - before) >= 0.10 and an OSM road
within 200 m; with it and no FIRMS hotspot the cause is logging with evidence
"clearing/construction" (confidence medium, low when FIRMS was not checked), never
fire; fire is `medium`/`high` only with a FIRMS hotspot, otherwise `low`. FIRMS needs `FIRMS_MAP_KEY` in `ml/.env`
(https://firms.modaps.eosdis.nasa.gov/api/map_key/); without it, or if FIRMS or
Overpass fail, the run continues with `firms_checked` / `roads_checked` = false. It is
a presumption, not a verified cause: no field data.

**Outputs** (`data/results/challenge4/<district>/`):

| File | Content |
|---|---|
| `tree_cover_<d>.tif` | uint8, band 1 = forest mask of pairs starting before 2021 (WorldCover 2020 + 2021, filtered), band 2 = forest mask of pairs from 2021 (WorldCover 2021, filtered), band 3 = WorldCover 2020 + 2021 tree cover before the filter; 1 forest, 0 not, 255 outside the district; EPSG:32642, 10 m |
| `loss_year_<d>.tif` | uint16: 2019-2025 year of first detection, 1 = undated (only 2018->2025), 0 = no loss, 255 = no data (outside the district, or a pixel of either forest mask that no pair assessed: no clear observation in both years, or in the from-2021 mask only when only pairs starting before 2021 ran, as with `--pairs period`); tree cover removed by the forest-context filter is 0 |
| `loss_<d>.geojson` | EPSG:4326, one feature per connected region of one loss year: `id, district, year, dating, period_before, period_after, area_ha` (UTM), `presumed_cause, cause_confidence, cause_evidence, mean_dndvi, mean_dnbr` (dNBR = NBR before - after), `firms_count, firms_checked, roads_checked`, and since stage 4 `mean_dndbi, construction_signal` (true / false / null = unknown) |
| `loss_2018_2025_<d>.geojson` | the mandatory pair alone; `year` = most common loss year of its pixels (`dating = majority_of_annual`) or null |
| `periods/loss_<pair>.geojson` | loss first detected in each annual pair (for period selection) |
| `summary_<d>.csv` | area (ha) and polygon count by year x presumed cause, totals, the 2018-2025 pair, per OSM protected area when OSM has one |
| `layers/*.png` | EPSG:3857 overlays: `rgb_<year>`, `loss_<pair>`, `loss_year`; downsampled so the longer side is at most 4096 px (RGB block mean, loss block max) |
| `result.json` | schema 1.1: top level = the 2018->2025 pair, `periods` = every pair with stats, layers and polygon URL |
| `run.json`, `dry_run.json` | runtime, openEO jobs and credits (all jobs behind the composites used, and those started by this run), plausibility, FIRMS/OSM status; dry-run estimate (a district run needs one for the same years and season) |
| `pairs_{raw,loss,decidable}.tif`, `series_*` | per-pair bit masks (intermediate, reused by reruns and the accuracy report) |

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

## Stage 2: Random Forest

Our own pixel classifier (scikit-learn Random Forest) trained on a Ukrainian
forest change dataset and compared with the threshold baseline on three levels:
Level 3 = the dataset's own test split, Level 2 = AOIs in Kyrgyzstan and
Kazakhstan with Hansen loss, Level 1 = manually labelled points in Uzbekistan.
Results, the scaling check and the choice of the default model are in
`docs/validation.md` (generated by `python -m training.report`).

### Training data: Ukraine forest change dataset

"Satellite Forest Change Detection", Hugging Face dataset
[`Moriae/ukraine-forest-change-detection`](https://huggingface.co/datasets/Moriae/ukraine-forest-change-detection),
by the Hugging Face user Moriae, revision `8ba43bafc1` (2026-05-18). Read from its
dataset card and checked on the files:

| Item | Value |
|---|---|
| License | **CC BY-NC-SA 4.0** (card metadata): attribution, non-commercial, share-alike. We use the data only to train and evaluate; the model files (`ml/artifacts/*.joblib`) are derived from it, are not committed and must not be used commercially. |
| Samples | triplets `A` (start image), `B` (end image), `label`; splits train 13,783, val 2,454, test 3,168; temporal pairs 2017-2020 and 2020-2024 |
| Channels (A and B) | 1 B2, 2 B3, 3 B4, 4 B8, 5 B11, 6 B12, 7 NDVI, 8 NBR, 9 NDMI, 10 NBR2; float32 |
| Value scaling | not stated on the card; the values are surface reflectance 0..1 (forest B2 about 0.02, B8 about 0.3), with no gross scaling difference from our composites (DN x 0.0001): the six-band check in `docs/validation.md` rules out a factor of about 3 or more, not a smaller one |
| Index channels | the card gives no formulas; they differ from NDVI/NBR/NDMI recomputed from the bands by up to several hundredths, so we recompute indices from the bands for both sources and do not use channels 7-10 |
| Tile | 256 x 256 px, EPSG:3857, 10 m pixel in Web Mercator units (about 6.5 m on the ground at 50 N) |
| Label | binary change mask from Hansen GFC, change = `label > 0`; the exact loss years of a window are not stated; `python -m training.prepare` compares the labels with Hansen loss-year windows (result in `docs/validation.md`) |
| Size | 93 GB as three `tar.zst` archives (train 64.7 GB, val 11.5 GB, test 14.9 GB) plus `metadata.csv` |

**Subset (the full dataset is far above 10 GB; hard cap 10 GB).** There are no
per-region shards: each archive stores all `A` images, then all `B` images, then
all labels, sorted by tile id, and tile ids are ordered by region.
`python -m training.fetch --split <s>` therefore reads only windows of 30 MB from
the middle of an archive with HTTP range requests (`training/zstd_seek.py`): it
finds the zstd block chain in the window and decodes it three times: from the first
decodable block with a zero stand-in for the unseen history, from a block at least
four blocks later with a random stand-in, and from that block again with another
random stand-in that is longer than the window plus all its output, and with
initial repeat offsets just short of that length (set through a zstd-format
dictionary), so that every copy made with a repeat offset from before the window
lands in random bytes. Only tar members whose bytes agree in all three are kept:
a byte copied from before the window is 0 in the first decoding and never 0 in
the second; a byte that depends on the unknown repeat offsets is random in the
third. A wrong copy of at least 3 bytes passes only by chance (below 255**-3), and
a member is kept only if every byte agrees. The reviews' counterexamples are tests
in `tests/test_stage2_fetch.py`. Checked with the reviews' scripts (not in the repo)
on 934 windows of real archive bytes whose true content was known: 6 single bytes
agreed by chance, each between disagreeing bytes, and no wrong member. No archive
is read from the start or held in memory. Range-read bytes (failed and short reads
included) and file downloads count against `config.UKR_MAX_DOWNLOAD_GB`
(`data/ukraine/download_log.json`); HEAD requests and the Hugging Face file-list
pages (a few kB) do not.
`python -m training.fetch --reverify <split> --written-after 2026-12-05` re-reads the
archive files of a fetched split with the current decoder, compares them byte for
byte with the files on disk and compares every used label with the archive's own
label (`data/ukraine/reverify_<split>.json`).

Review note: the subset was fetched with a two-decoding check. The second review
found that two decodings with the same default repeat offsets can agree on wrong
bytes; the third review found that a third decoding with fixed far repeat offsets
can still be fooled on constant data. With the decoder described above, every
archive file of the subset that came from a window (266 train, 26 val, 50 test
images; the other 34 train and 74 val images were read from the archive start on
2026-12-04 and are exact) was re-read: all byte-identical, so nothing downstream
had to be redone (`data/ukraine/reverify_<split>.json`). Every image had also
passed the metadata check (NDVI and NBR channel means equal to `metadata.csv`
within 1e-5, every strip decoded). All 250 used labels equal the archive's own
labels. Labels are read in one window that ends at the archive end and grows back
until it starts among the images: a window that starts inside the label part
usually yields nothing trusted (the last 8 MB of the train archive: no member).
Selection (fixed seed, `config.UKR_*`): tile ids are cut into equal-width bins
(train 10, val 4, test 5) that stand in for regions, every bin gets the same quota
(train 150, val 50, test 50 tiles in total), windows are anchored at random tiles
of a bin and all usable tiles in a window are kept, then each bin is thinned at
random to its quota. Only the 2017-2020 pair is used: in train and val its 2020
image is also `<tile>_2020-2024_A.tif` (identical image statistics in the
metadata; the val fetch compares five tiles pixel by pixel), so both images come
from the `A` part. Train and val labels come from an earlier upload with loose
GeoTIFFs (revision `407685b3bc`); test "before" images and labels are loose files
of that upload too (SHA-256 checked against its LFS ids), test "after" images come
from the archive, and the last labels of the test archive are compared with the
loose ones. Every image is checked against `metadata.csv` (mean of its NDVI and
NBR channels) and every label against its changed-pixel count. Files of an earlier
run that are already on disk are reused after the same checks. The manifests
`data/ukraine/manifest_<split>.json` list the tiles per id bin, the windows read,
the bytes downloaded and stored, and every file's SHA-256.

<!-- SUBSET:START -->
| Split | Tiles | Tiles per id bin (bin: tiles) | Ids | Windows read | Stored | Downloaded |
|---|---|---|---|---|---|---|
| train | 150 of 4,996 usable | 0: 17, 1: 16, 2: 17, 3: 17, 4: 16, 5: 17, 6: 17, 7: 16, 8: 17 | 0..7392 in 10 bins | 28 | 0.72 GB | 0.88 GB |
| val | 50 of 1,227 usable | 0: 12, 1: 13, 2: 12, 3: 13 | 7393..8697 in 4 bins | 3 | 0.24 GB | 0.42 GB |
| test | 50 of 772 usable | 0: 17, 1: 17, 2: 16 | 0..1735 in 5 bins | 9 | 0.24 GB | 0.41 GB |

Downloaded by `training.fetch` in all runs: 4.54 GB of the 10 GB cap (table written by `python -m training.fetch --readme`).
<!-- SUBSET:END -->

### Features and model

`pipeline/features.py`, shared by training and the pipeline: the 6 bands before
and after (reflectance, dataset channel order), NDVI, NBR, NDMI before and after
(recomputed from the bands) and the three after-minus-before differences, 21
features. The list and order are saved in `ml/artifacts/rf_<version>.json`;
loading a model with a different list raises an error.

Forest-before mask on the Ukraine tiles: Hansen treecover2000 >= 30 % and no
Hansen loss before 2017 (WorldCover starts in 2020). Training pixels: all label
pixels in that mask plus 5 negatives per positive (`config.SAMPLE_NEG_PER_POS`)
from the train split; val keeps the natural balance (a uniform 25 % of its
pixels). RandomForestClassifier with `class_weight="balanced"`, fixed seed and
`config.RF_PARAMS` (each tree sees 300,000 pixels, so training takes about a
minute on a laptop CPU). The probability threshold is the F1 maximum on the val
pixels. The test split and the evaluation AOIs are never used for any choice;
`training/leakage.py` asserts it (split tags, no shared or overlapping tiles,
no tile on a hold-out AOI).

### Commands (repository root, in this order)

```powershell
python -m training.fetch --split val; python -m training.fetch --split train; python -m training.fetch --split test
python -m training.prepare --split train      # Hansen per tile via Earth Engine + label check (also val, test)
python -m training.sample --split train; python -m training.sample --split val
python -m training.train                       # ml/artifacts/rf_v1.joblib + rf_v1.json
python -m training.evaluate_ukraine            # Level 3
python -m training.scaling_check               # dataset vs CDSE reflectance
python ml/tools/find_aois.py --country Kyrgyzstan --pick 2 --prefix ca_kyrgyzstan   # Level 2 AOIs (done)
python -m training.run_aois --level 2          # both models on ml/aois/ca_*.geojson
python ml/tools/make_label_sheet.py --aoi ml/aois/uz_test_zaamin.geojson --before 2021-06-01/2021-08-31 --after 2022-06-01/2022-08-31 --n 100
python -m validation.reference_points --points data/label_sheets/uz_test_zaamin/points_uz_test_zaamin.json --labels labels_uz_test_zaamin.csv
python -m training.report                      # stage 2 section of docs/validation.md
```

`python -m pipeline.run ... --model rf` runs the pipeline with the Random Forest
(`--rf-version` picks the model file); `result.json` then has
`model.version = "rf_v1"` and each polygon's `confidence` = mean predicted
probability inside it (uncalibrated, see `confidence` under result.json). The default stays `--model threshold` until the RF beats
it on Level 1 and Level 2 (`config.MODEL_DEFAULT`).

### Metrics

Strict pixel metrics (precision, recall, F1, IoU, confusion matrix) inside the
forest-before domain, and boundary-tolerant ones with a fixed 30 m tolerance
(`config.TOLERANCE_M`, never tuned): a predicted loss pixel is correct if a
reference loss pixel lies within 30 m (Euclidean distance between pixel centres,
on the ground), a reference loss pixel is found if a predicted one lies within
30 m. Object level: share of reference patches (4-connected) with a prediction
within 30 m, and predicted patches with no reference within 30 m. Every
`--evaluate` run now also writes `tolerant` and `objects` into `metrics.json`.

### Level 1 label sheets

`ml/tools/make_label_sheet.py` writes `data/label_sheets/<aoi>/label_sheet_<aoi>.html`
(one file, works offline) and `points_<aoi>.json`. Points are stratified random
pixels of the forest domain: stratum "predicted loss" = loss of either model,
"predicted no loss" = the rest (50/50, `config.LABEL_STRATA`). Each row shows
310 m (31 pixels) before/after chips in true colour and in false colour
(SWIR2/NIR/red) with one stretch for both dates; there is no dNDVI chip, because
dNDVI is the threshold model's own decision variable and would pull the labels
toward it. The sheet does not show the strata or the predictions, and the browser
keeps the choices under a key that changes with the points, so a regenerated sheet
never shows old labels; `reference_points` also refuses a CSV whose coordinates do
not match the sheet. Labels are kept in the browser until "Export CSV"
downloads `labels_<aoi>.csv`. `python -m validation.reference_points` then
estimates precision, recall and F1 of both models with stratum weights and 95 %
intervals (Wilson score intervals for precision, recall and the loss share, with
the effective sample size of the stratified estimate; bootstrap for F1), excluding
"unsure" points (and counting them). Degenerate intervals (an estimate of 0 or 1,
no design variance, an empty denominator, a zero-width bootstrap) are flagged in
`ci_notes` and listed in the report. When two or more interpreters' own files
`<name>_labels_<aoi>.csv` sit next to the sheet, the report adds their agreement
(identical labels, and on the points both decided the share agreeing and Cohen's
kappa, as sample counts) and each interpreter's labels by stratum. Who labelled a
sheet, what they saw and who adjudicated is recorded in `LEVEL1_NOTES` in
`training/report.py` and printed as a limitation. For `uz_test_zaamin` the second
interpreter and the adjudicator was Claude (AI).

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

### Stage 2 deviations

- **Only the 2017-2020 pair, and a 250-tile subset** (train 150, val 50, test 50),
  read from the middle of the archives under a 10 GB cap (see the subset table
  above). An earlier attempt streamed the archives from the start; it was stopped
  after about 8 GB in total (val 4.0 GB, train 2.5 GB, test 1.5 GB at the last log
  lines) because it reached only the first region; valid files from it are reused,
  and its unused files (not in any manifest) were deleted on 2026-12-05. Region coverage: train
  has tiles in 9 of 10 id bins (the last bin, ids 6654-7392, has no reachable
  labels); test in 3 of 5 bins (ids 0-1041), because the loose "before" images of
  the earlier upload exist only there; val in all 4 bins.
  The 2020-2024 pair is not used for training or Level 3.
- **Train and val labels from an earlier revision** of the same dataset (loose
  files), checked against the released test labels; train tiles without a loose
  label (1,895 of 6,891) are not used.
- **Forest-before mask on Ukraine tiles = Hansen** (treecover2000 >= 30 %, no loss
  before 2017), because WorldCover has no 2017 map. Dataset label pixels outside it
  are neither trained on nor evaluated (their share is in `docs/validation.md`).
- **Level 3 applies the pipeline's 0.5 ha patch filter** to both models (as Level 1
  and 2 do); metrics without it are in `data/training/eval_l3.json`. The RF
  threshold is chosen on raw val pixels, without the filter.
- **`RF_PARAMS["max_samples"]`** (300,000 pixels per tree) bounds the training
  time; without it a forest on about 4 million pixels takes far longer than minutes.
- **Level 2 has no Tajikistan AOI**: its best 4 x 4 km box has 0.6 ha of Hansen loss
  2022-2024 inside treecover2000 >= 30 %. Loss years are limited to 2022-2024 so the
  "before" period (summer of year - 1) is not older than WorldCover 2021 and the
  "after" period (summer of year + 1) still has Hansen labels; the search area is
  limited to the pipeline's expected region (lat 30-50, lon 50-90), which leaves out
  northern Kazakhstan.
- **Reference point estimator**: the strata (union of both models' loss) are not
  the map classes of either model, so precision and recall use the ratio
  estimators of Stehman (2014), which equal those of Olofsson et al. (2014) when
  strata and map classes coincide; the F1 interval comes from a stratified bootstrap,
  and the F1 difference between the models from a paired bootstrap (RF counts as
  better on Level 1 only if that interval is above 0). Precision, recall and the
  loss share get Wilson score intervals with the effective sample size
  n_eff = R(1 - R)/V, set to the number of points in the denominator when it is
  larger, when R is 0 or 1, or when V is 0 (NCHS rule; Parker et al. 2017). The
  stage 2 review replaced the normal-approximation intervals (R +- 1.96 sqrt(V)),
  which give [1, 1] for an all-correct sample, before any Level 1 label existed.
  A stratum without any reference loss point adds nothing to recall's variance
  although the models may miss loss there, so recall's lower end is lowered to
  allow for the Wilson upper bound of loss in such a stratum (flagged).
- **Level 2 rule, made stricter after the results**: RF counts as better on Level 2
  only if its strict and tolerant F1 are higher on the pooled counts, as the mean
  over AOIs, and on a majority of the AOIs. The majority condition was added at the
  stage 2 review, after the Level 2 results were known: pooled and mean alone read
  "better", but that gain came from one AOI of four (`ca_kazakhstan_2`, a change
  that looks like a burn or canopy dieback), and RF predicts no loss in the other
  three. The change can only keep the threshold as the default, never promote RF.
- **Scaling check conclusion**: it compares all six bands and NDVI, and its verdict
  is "no gross scaling error" (every band's median ratio within 1/3..3, dark
  visible bands within 0.1). An earlier wording said the remaining differences were
  only regional and seasonal; the check cannot show that, and a scaling error below
  about 3x would pass it.
  The exported CSV keeps unlabelled points with an empty label; they are excluded
  and counted like "unsure".
- **Tolerance as a distance**: "within 30 m" is the Euclidean distance between pixel
  centres (3 pixels along a row at 10 m; a diagonal neighbour 3 pixels away in both
  directions is 42 m and does not count). On the Ukraine tiles it is measured on the
  ground (about 4.6 pixels).
- **Extra modules**: `training/` (fetch, prepare, sample, train, evaluate_ukraine,
  scaling_check, run_aois, report, leakage, ukraine), `pipeline/features.py`,
  `pipeline/metrics.py`, `pipeline/models/rf.py`; model-comparison runs are named
  `<aoi>__<model>` and are left out of the stage 1 table.

## AI assistance

Significant AI-generated parts: the code in `ml/pipeline/`, `ml/training/`,
`ml/tools/` and `ml/validation/`, the tests in `ml/tests/`, this README and
`docs/validation.md` were generated with Claude Code
(Claude Opus 5.5) from the team's written brief, which fixed the method, the
stack, the steps and the output contract. The team reviews it and must be able to
explain every step listed above.
