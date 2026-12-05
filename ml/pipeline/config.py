"""All thresholds, defaults, paths and dataset identifiers in one place.

Every other module imports its numbers from here. CLI flags may override some of
them for a single run; nothing else should hard-code these values.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# --------------------------------------------------------------------------- paths
ML_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = ML_DIR.parent
ENV_FILE = ML_DIR / ".env"
# Load ml/.env before any path is derived, so SENTINEL_DATA_DIR from the file takes
# effect. Variables already set in the environment win over the file.
load_dotenv(ENV_FILE, override=False)

DATA_DIR = Path(os.environ.get("SENTINEL_DATA_DIR") or REPO_ROOT / "data")
CACHE_DIR = DATA_DIR / "cache"
RESULTS_DIR = DATA_DIR / "results"
INPUTS_DIR = DATA_DIR / "inputs"
VALIDATION_DOC = REPO_ROOT / "docs" / "validation.md"
AOIS_DIR = ML_DIR / "aois"

# --------------------------------------------------------------------------- AOI / grid
AOI_MAX_AREA_KM2 = 100.0
# The download and all arrays are sized by the AOI's bounding box, so it is limited
# too (a long diagonal strip can have a small area but a huge bbox).
AOI_MAX_BBOX_KM2 = 2 * AOI_MAX_AREA_KM2
# Expected region of AOI centroids (Uzbekistan and neighbours, generous). Outside it
# the run is refused unless --allow-outside-region: the usual cause is swapped
# longitude/latitude.
AOI_EXPECTED_LAT = (30.0, 50.0)
AOI_EXPECTED_LON = (50.0, 90.0)
PIXEL_SIZE_M = 10.0  # pipeline grid resolution (Sentinel-2 10 m bands)

# --------------------------------------------------------------------------- Sentinel-2 L2A
OPENEO_URL = "https://openeo.dataspace.copernicus.eu"  # CDSE core openEO backend
S2_COLLECTION = "SENTINEL2_L2A"
S2_SPECTRAL_BANDS = ("B02", "B03", "B04", "B08", "B11", "B12")
S2_SCL_BAND = "SCL"
S2_ALL_BANDS = S2_SPECTRAL_BANDS + (S2_SCL_BAND,)
# Scene-level pre-filter on the eo:cloud_cover property (percent). Pixel-level
# masking with SCL happens afterwards; this only skips scenes that are mostly cloud.
S2_MAX_SCENE_CLOUD_COVER = 80
# Reflectance = (DN + offset) * scale. The CDSE openEO SENTINEL2_L2A collection
# metadata (summaries -> raster:bands) states scale 0.0001 and offset 0 for every
# spectral band, i.e. the backend already removes the processing-baseline >= 04.00
# BOA_ADD_OFFSET. Files for --source local must follow the same convention.
S2_DN_SCALE = 1.0 / 10000.0
S2_DN_OFFSET = 0.0
# No-data sentinel of DN stacks inside the pipeline (int16 minimum). Raw ESA files
# use DN 0 as no data ("DN=0 remains the NO_DATA value", SentiWiki S2 products);
# local_files.py maps that to this value on reading.
S2_DN_NODATA = -32768
# BOA_ADD_OFFSET of processing baseline >= 04.00 products (DN = reflectance*10000 + 1000).
S2_BOA_ADD_OFFSET = -1000
# Local inputs: --local-offset default. "auto" decides per file from evidence (below);
# 0 or -1000 applies that value to every local file.
LOCAL_OFFSET_CHOICES = ("auto", "0", "-1000")
LOCAL_OFFSET_DEFAULT = "auto"
# Evidence 1, visible values: share of clear B02-B04 values below DN 1000. With the
# offset it is ~0 (anything below would be negative reflectance). A share of ~0 alone
# is NOT proof of the offset (bright bare scenes have it too); it is only used to
# confirm a -1000 tag (share <= OFFSET_MAX_SHARE_BELOW) or to contradict one.
OFFSET_DETECT_BANDS = ("B02", "B03", "B04")
OFFSET_DETECT_DN = 1000
OFFSET_MAX_SHARE_BELOW = 0.001
# Positive evidence of NO offset (used only to confirm a 0 tag): at least this share
# of clear visible values below DN 1000 (vegetation, water, shadow without offset).
NO_OFFSET_MIN_SHARE_BELOW = 0.01
OFFSET_DETECT_MIN_PIXELS = 1000  # fewer clear visible values: the file cannot be judged
# Evidence 2, dark target: the 10th percentile of B12 over clear water (SCL 6). Water is
# near 0 in SWIR, so it is < 1000 without the offset and >= 1000 with it. B12, not B08:
# on the cached CDSE scenes (no offset) turbid Syr Darya water reached B08 p10 1543,
# while B12 p10 stayed <= 592 in all 71 scenes with water.
DARK_TARGET_BAND = "B12"
DARK_TARGET_PERCENTILE = 10
DARK_TARGET_DN = 1000
DARK_TARGET_MIN_PIXELS = 20  # clear water pixels in the 1:4 decimated read (~3 ha at 10 m)
# Float inputs are accepted only as reflectance: 1st-99th percentile of clear values
# within this range (slightly negative and >1 values occur in L2A), and a 99th
# percentile of at least FLOAT_MIN_P99 (rules out values divided by 10000 twice).
FLOAT_REFLECTANCE_RANGE = (-0.2, 1.5)
FLOAT_MIN_P99 = 0.05
FLOAT_CHECK_MIN_VALUES = 100  # fewer clear values: a float file cannot be verified
# Plausibility of the scaling after harmonization, per file: median B08 (NIR) DN of
# clear vegetation and bare-land pixels (SCL 4, 5). Real scenes are roughly 1500..4500.
# It catches gross errors (reflectance x 100, DN x 10); it cannot see a +-1000 offset
# error, which stays inside the window.
# Mostly cloudy scenes are not judged: their few "clear land" pixels are often cloud
# edges (two cached CDSE scenes had ~0.3 % such pixels with median B08 6000..8500).
# On the 357 judged cached scenes the medians were 1964..4768.
PLAUSIBLE_B08_MEDIAN_DN = (500, 8000)
PLAUSIBLE_MIN_PIXELS = 100
PLAUSIBLE_MIN_LAND_SHARE = 0.10  # of the file's pixels with data

# Scene Classification (SCL) classes treated as invalid observations.
# Source: SentiWiki, Sentinel-2 Processing, Level-2A "Table 3: Scene classification
# values" https://sentiwiki.copernicus.eu/web/s2-processing
#   0 NO_DATA, 1 SATURATED_OR_DEFECTIVE, 2 CAST_SHADOWS, 3 CLOUD_SHADOWS,
#   4 VEGETATION, 5 NOT_VEGETATED, 6 WATER, 7 UNCLASSIFIED,
#   8 CLOUD_MEDIUM_PROBABILITY, 9 CLOUD_HIGH_PROBABILITY, 10 THIN_CIRRUS, 11 SNOW or ICE
SCL_INVALID_CLASSES = (0, 1, 3, 8, 9, 10, 11)

# A period fails if more than this share of the AOI has zero valid observations.
MAX_NO_OBSERVATION_SHARE = 0.30

# --------------------------------------------------------------------------- baseline model
MODEL_VERSION = "threshold_v1"
DNDVI_THRESHOLD = -0.20  # loss if NDVI_after - NDVI_before <= this, inside the forest mask

# --------------------------------------------------------------------------- post-processing
MIN_PATCH_HA = 0.5
# Pixel connectivity for patches: 4 = edge neighbours only (GDAL polygonize default).
PATCH_CONNECTIVITY = 4
GEOJSON_COORD_DECIMALS = 6  # ~0.1 m in EPSG:4326

# --------------------------------------------------------------------------- reference data
# ESA WorldCover 10 m v200 (2021). Tiles are 3x3 degree COGs in EPSG:4326, named by
# the south-west corner. https://esa-worldcover.org/en/data-access
WORLDCOVER_URL = (
    "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/"
    "ESA_WorldCover_10m_2021_v200_{tile}_Map.tif"
)
WORLDCOVER_TILE_DEG = 3
WORLDCOVER_TREE_CLASS = 10  # "10 Tree cover" (product legend, embedded in every tile)
WORLDCOVER_NODATA = 0
WORLDCOVER_YEAR = 2021  # mask of pipeline.run (single pair); Challenge 4 picks the year by the rule below
# Both published WorldCover maps. v100 (2020) and v200 (2021) were made with different
# algorithm versions, so their difference is mostly algorithm change, not forest change
# (ESA WorldCover 2021 product user manual).
WORLDCOVER_URLS = {
    2020: "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v100/2020/map/ESA_WorldCover_10m_2020_v100_{tile}_Map.tif",
    2021: WORLDCOVER_URL,
}
WORLDCOVER_VERSIONS = {2020: "v100", 2021: "v200"}


# --- Challenge 4 forest mask, stage 4 (rule written on 2026-12-05 BEFORE any run with it) ---
# Pairs that start before 2021: UNION of WorldCover 2020 (v100) and 2021 (v200) tree cover.
# The two maps come from different algorithm versions; ESA states that differences
# between them are partly algorithm effects, not real change, so WorldCover 2021 tree
# pixels missing in 2020 are not evidence of new forest (ESA WorldCover 10 m 2021 v200
# Product User Manual v2.0, and the v200 release notes: "the ESA WorldCover 10m 2021 v200
# product ... is produced using an improved algorithm version (v200) compared to the 2020
# map"; https://zenodo.org/records/7254221). Pairs from 2021 on: WorldCover 2021 alone.
# Forest-context filter on that mask (same WorldCover year(s) for every class used):
#   a tree pixel stays only if (1) its 8-connected tree-cover patch, counted on the
#   unfiltered tree cover over the whole processing grid, is >= C4_FOREST_MIN_PATCH_HA, AND
#   (2) no cropland (40) or built-up (50) pixel of the same year(s) lies within
#   C4_FOREST_FARM_DIST_M (distance between pixel centres; a pixel that is tree in one map
#   and cropland/built-up in the other is at 0 m and is removed).
# The values are fixed here and are not changed after seeing results.
C4_MASK_UNION_BEFORE_2021 = True
C4_FOREST_FILTER = True
C4_FOREST_MIN_PATCH_HA = 5.0
C4_FOREST_CONNECTIVITY = 8
C4_FOREST_FARM_DIST_M = 30.0
C4_FOREST_FARM_CLASSES = (40, 50)  # WorldCover cropland, built-up


# --- Challenge 4 background normalisation of dNDVI (method change, pre-declared by the owner on
# 2026-12-05 BEFORE any run with it; motivated by the region-wide drop of stable-forest NDVI in 2021
# and 2025 found by validation.c4_radiometry, not by any labels; no threshold changed) ---
# Per pair: background = median of dNDVI (NDVI_after - NDVI_before) over the pair's stable forest =
# filtered forest mask & domain & NDVI valid in both years, EXCLUDING the pixels the unchanged
# threshold flags as loss on the raw dNDVI (one pass). Detection then uses
# dNDVI_rel = dNDVI - background with the unchanged DNDVI_THRESHOLD (-0.20) and minimum patch (0.5 ha).
# The median is taken from a histogram with C4_BACKGROUND_BIN wide bins (whole study area).
# python -m pipeline.challenge --raw-dndvi (with --out-name) keeps the raw variant for comparison.
# The presumed-cause rules see the same dNDVI_rel: mean_dndvi of a polygon and the unchanged logging
# rule (pipeline/cause.py, LOGGING_DNDVI_MAX = -0.30) are relative to the pair's background; the raw
# mean is mean_dndvi + the pair's background (run.json "dndvi_background").
C4_DNDVI_NORMALISE = True
C4_BACKGROUND_BIN = 0.0005


def baseline_mask_years(period_start_year: int) -> tuple[int, ...]:
    """WorldCover years whose tree cover forms the forest mask of a pair (stage-4 rule)."""
    if period_start_year < 2021:
        return (2020, 2021) if C4_MASK_UNION_BEFORE_2021 else (2020,)
    return (2021,)


def baseline_mask_label(period_start_year_or_key: int) -> str:
    years = baseline_mask_years(period_start_year_or_key)
    base = " + ".join(f"WorldCover {y} {WORLDCOVER_VERSIONS[y]}" for y in years) + " tree cover"
    if C4_FOREST_FILTER:
        base += (f", forest-context filter (patch >= {C4_FOREST_MIN_PATCH_HA:g} ha, "
                 f"> {C4_FOREST_FARM_DIST_M:g} m from cropland/built-up)")
    return base


def baseline_mask_year(period_start_year: int) -> int:
    """WorldCover year used as the forest-before mask of a pair (Challenge 4 rule).

    A mask newer than the start of the 'before' period misses forest cleared in
    between, so pairs that start before 2021 use WorldCover 2020 and later pairs use
    WorldCover 2021 (the newest map). There is no WorldCover map before 2020.
    """
    return 2020 if period_start_year < 2021 else 2021

# Hansen / UMD / GLAD Global Forest Change. Tiles are 10x10 degree GeoTIFFs named by
# the north-west (top-left) corner.
# https://storage.googleapis.com/earthenginepartners-hansen/GFC-2025-v1.13/download.html
HANSEN_VERSION = "GFC-2025-v1.13"
HANSEN_LAST_YEAR = 2025  # lossyear 1..25 = loss in 2001..2025, 0 = no loss
HANSEN_URL = (
    "https://storage.googleapis.com/earthenginepartners-hansen/{version}/"
    "Hansen_{version}_{layer}_{tile}.tif"
)
HANSEN_TILE_DEG = 10
HANSEN_PIXEL_DEG = 0.00025  # 1 arc-second, ~30 m
HANSEN_EE_ASSET = "UMD/hansen/global_forest_change_2025_v1_13"
# --evaluate refuses longer periods: Hansen labels are annual, and the label window
# is built from each period's midpoint year.
EVAL_MAX_PERIOD_MONTHS = 12
# Canopy cover threshold (percent) used only to report "Hansen forest 2000" area.
HANSEN_TREECOVER_MIN = 30

# --------------------------------------------------------------------------- map layers
LAYERS_URL_PREFIX = "/layers"
LAYER_CRS = "EPSG:3857"  # web-map CRS, so a plain image overlay lines up with polygons
RGB_STRETCH_PERCENTILES = (2.0, 98.0)
LOSS_RGBA = (230, 25, 75, 255)

# --------------------------------------------------------------------------- misc
RANDOM_SEED = 42  # every random choice (tile subset, pixel sampling, RF, label points)

# --------------------------------------------------------------------------- Ukraine dataset
# Training data: "Satellite Forest Change Detection" (Hugging Face dataset
# Moriae/ukraine-forest-change-detection, CC BY-NC-SA 4.0). See ml/README.md.
UKR_REPO = "Moriae/ukraine-forest-change-detection"
UKR_HF_URL = "https://huggingface.co/datasets/" + UKR_REPO + "/resolve/{revision}/{path}"
UKR_HF_TREE_URL = "https://huggingface.co/api/datasets/" + UKR_REPO + "/tree/{revision}/{path}"
# Release with the three tar.zst archives and metadata.csv (2026-05-18).
UKR_REVISION = "8ba43bafc179d342d323d2422ea491ac1816a4d8"
# Earlier, partial upload of loose GeoTIFFs (2026-05-17); used only for label files
# of the train and val splits, whose labels sit at the very end of the archives.
UKR_LOOSE_REVISION = "407685b3bc9863ebb43d7d55050dd5c648c5e088"
UKR_ARCHIVES = {s: f"dataset_{s}.tar.zst" for s in ("train", "val", "test")}
UKR_DIR = DATA_DIR / "ukraine"
# Only the 2017-2020 pair is used. In train and val its 2020 image is also the "A"
# image of the 2020-2024 pair of the same tile, so both images lie in the A part of
# the archive. See README.
UKR_PERIOD = "2017-2020"
UKR_SECOND_PERIOD = "2020-2024"
# Subset (the full dataset is 93 GB). Tiles per split, and hard caps on what is
# downloaded by training.fetch (network bytes) and what is stored.
UKR_MAX_TILES = {"train": 150, "val": 50, "test": 50}
UKR_MAX_DOWNLOAD_GB = 10.0
UKR_MAX_STORED_GB = 10.0
# Archives are read in windows from the middle (training/zstd_seek.py): bytes per
# window, calibration probes per archive part, windows per id bin at most.
UKR_WINDOW_MB = 30
UKR_PROBE_MB = 8
UKR_CALIBRATION_PROBES = 0  # windows themselves refine the member -> offset map
# Range requests in 1 MiB chunks over parallel connections; a chunk with no bytes for
# UKR_READ_TIMEOUT_S seconds is dropped and retried (the CDN link stalls at times).
UKR_RANGE_CHUNK_MB = 1
UKR_RANGE_WORKERS = 8
UKR_READ_TIMEOUT_S = 4.0
UKR_MAX_WINDOWS_PER_BIN = 5
# Tile ids are ordered by region (dataset card + metadata), so equal-width id bins
# stand in for regions; every bin gets the same tile quota.
UKR_ID_BINS = {"train": 10, "val": 4, "test": 5}
# Val tiles whose 2017-2020 "B" image is read to prove B(2017-2020) == A(2020-2024).
UKR_VERIFY_B_TILES = 5
# --reverify reads the labels (the last, small, very similar members) in one window that
# ends at the archive end and doubles from 8 MB up to this size: a window that starts
# inside the label part cannot be decoded without history.
UKR_LABEL_TAIL_MAX_MB = 64
UKR_HTTP_RETRIES = 30
# Per-file check against metadata.csv: mean of channel 7 (NDVI) and 8 (NBR) of an
# image must equal the NDVI_/NBR_start (A) or _end (B) columns within this.
UKR_METADATA_TOL = 1e-5
# Dataset bands (channels 1-6 of every A/B tile) and their pipeline names.
UKR_BANDS = ("B2", "B3", "B4", "B8", "B11", "B12")
UKR_TO_PIPELINE_BAND = dict(zip(UKR_BANDS, S2_SPECTRAL_BANDS))
# Forest-before mask for Ukraine tiles (no WorldCover before 2020): Hansen
# treecover2000 >= this and no Hansen loss before the first year of the pair.
UKR_FOREST_TREECOVER_MIN = 30
# Earth Engine project for Hansen on the Ukraine tiles (EE_PROJECT in the
# environment wins); the tiles are small, so EE avoids 10x10 degree downloads.
EE_PROJECT_DEFAULT = "sentinel-uzspace"

# --------------------------------------------------------------------------- Random Forest
ARTIFACTS_DIR = ML_DIR / "artifacts"  # rf_<version>.joblib (gitignored) + its card rf_<version>.json (tracked)
TRAINING_DIR = DATA_DIR / "training"  # sampled pixels (parquet) + manifests
RF_VERSION = "rf_v1"
MODEL_CHOICES = ("threshold", "rf")
MODEL_DEFAULT = "threshold"  # stays until RF beats the threshold on Level 1 and Level 2
# Pixel sampling: all positive train pixels + this many negatives per positive.
SAMPLE_NEG_PER_POS = 5
# Val keeps the natural class balance; a uniform share of its domain pixels is
# enough for the threshold choice and keeps prediction fast.
SAMPLE_VAL_FRACTION = 0.25
# Sized to train in about a minute on a 6-core laptop CPU: each tree sees a
# bootstrap sample of max_samples pixels.
RF_PARAMS = {
    "n_estimators": 150,
    "max_depth": 24,
    "min_samples_leaf": 5,
    "max_features": "sqrt",
    "max_samples": 300_000,
    "class_weight": "balanced",
    "n_jobs": -1,
}
# Candidate probability thresholds scanned on the val split (F1 maximum wins).
RF_THRESHOLD_GRID = tuple(round(0.05 + 0.01 * i, 2) for i in range(91))  # 0.05 .. 0.95
RF_PREDICT_BATCH = 2_000_000  # pixels per predict_proba call (memory bound)

# --------------------------------------------------------------------------- metrics
# Boundary-tolerant metrics: a pixel counts as matched if a pixel of the other
# mask lies within this distance (pixel centres, Euclidean). Fixed, never tuned:
# 30 m is one Hansen pixel, 3 pipeline pixels.
TOLERANCE_M = 30.0

# --------------------------------------------------------------------------- label sheets (Level 1)
# AOIs with manual reference points and their periods (the stage 1 runs).
LEVEL1_AOIS = {
    "uz_test_zaamin": ("2021-06-01/2021-08-31", "2022-06-01/2022-08-31"),
    "uz_demo_namangan": ("2023-06-01/2023-08-31", "2024-06-01/2024-08-31"),
}
LABEL_SHEET_DIR = DATA_DIR / "label_sheets"
LABEL_SHEET_N = 100
# Share of points per stratum; the "predicted loss" stratum is the union of both
# models' loss masks, so neither model is favoured.
LABEL_STRATA = {"predicted_loss": 0.5, "predicted_no_loss": 0.5}
LABEL_CHIP_M = 300  # chip side in metres
LABEL_CHIP_PX = 160  # chip side in screen pixels (PNG is upsampled with nearest)
LABEL_CHOICES = ("loss", "no_loss", "unsure")
CONFIDENCE_LEVEL = 0.95

# --------------------------------------------------------------------------- Challenge 4 (districts)
# Official brief: Zaamin (Jizzakh) and Bostanlyk (Tashkent) districts, forest loss
# 2018-2025, strictly July-August composites (snow until May-June, grass senescence
# later). pipeline.run keeps its own periods; LEVEL1_AOIS stay June-August.
C4_SEASON = ("07-01", "08-31")  # MM-DD, inclusive; --season overrides
C4_YEARS = (2018, 2025)
DISTRICTS_DIR = AOIS_DIR / "districts"
C4_DISTRICTS = ("zaamin", "bostanlyk")  # files ml/aois/districts/<name>.geojson
C4_RESULTS_DIR = RESULTS_DIR / "challenge4"
C4_CACHE_DIR = CACHE_DIR / "c4"
# Processing domain: district & (WorldCover 2020 OR 2021 tree cover, buffered by
# C4_DOMAIN_BUFFER_M), rounded up to whole C4_DOMAIN_CELL_M cells; imagery is
# requested per C4_TILE_M tile, only for the cells of the domain.
C4_DOMAIN_BUFFER_M = 100.0
C4_DOMAIN_CELL_M = 1000.0
C4_TILE_M = 10_000.0
# Minimum patch size. Rule written down on 2026-12-05 BEFORE any July-August run:
# run uz_control_ugam (no Hansen loss 2001-2025) through the whole Challenge 4 product
# (7 annual pairs + 2018->2025, July-August composites) with a 0.1 ha minimum patch;
# its false-positive area = all area the product maps as loss there (dated + undated).
# If that area is under C4_CONTROL_FP_LIMIT_HA, the default is 0.1 ha, otherwise 0.5 ha.
# The dNDVI threshold stays DNDVI_THRESHOLD (-0.20), not retuned.
C4_MIN_PATCH_CHOICES = (0.1, 0.5)
C4_CONTROL_AOI = "uz_control_ugam"
C4_CONTROL_FP_LIMIT_HA = 1.0
C4_MIN_PATCH_HA: float | None = 0.5  # rule applied 2026-12-05: control maps 2.11 ha at 0.1 ha (>= 1 ha) -> 0.5 ha
# Map layers of a district are downsampled so that the longer side has at most this
# many pixels (RGB: block mean; loss: block max, so small patches stay visible).
C4_LAYER_MAX_PX = 4096
# Loss-year raster codes (uint16; years are stored as they are, 2019..2025).
C4_LOSSYEAR_NONE = 0
C4_LOSSYEAR_UNDATED = 1  # detected only in the 2018->2025 pair, in no annual pair
C4_LOSSYEAR_NODATA = 255
# A district run is refused if its dry-run estimate exceeds this (owner's rule).
C4_MAX_DISTRICT_MINUTES = 60.0
# Composites are made on the backend, so the per-scene offset checks of the local
# path cannot run; instead the median over tree cover must be plausible. An
# un-removed BOA_ADD_OFFSET (+0.1) would push forest B02 above 0.1.
C4_PLAUSIBLE_FOREST_B02 = (0.0, 0.08)
C4_PLAUSIBLE_FOREST_B08 = (0.05, 0.8)
# Ancillary data for the presumed cause (pipeline/cause.py).
FIRMS_AREA_URL = "https://firms.modaps.eosdis.nasa.gov/api/area/csv/{key}/{source}/{area}/{days}/{date}"
FIRMS_SOURCES = ("MODIS_SP", "VIIRS_SNPP_SP", "VIIRS_NOAA20_SP")
FIRMS_MAX_DAYS = 5  # the area API accepts 1..5 days per request (answer of 2026-12-05: "Expects [1..5]")
FIRMS_WORKERS = 4  # parallel requests; the key allows 5000 transactions per 10 minutes
# One 5-day area request costs about 10 transactions (measured 2026-12-05: 515 requests = 4995), so a
# district (3 sources x ~524 requests) needs about three 10-minute windows. Requests go in batches that fit
# the free transactions of the key status (FIRMS_STATUS_URL); while none are free the fetch waits
# FIRMS_LIMIT_WAIT_S between status checks (no data requests), for at most FIRMS_LIMIT_MAX_WAIT_S.
# Retrying data requests while over the limit keeps the key over it (and FIRMS then answers "Invalid MAP_KEY").
FIRMS_STATUS_URL = "https://firms.modaps.eosdis.nasa.gov/mapserver/mapkey_status/?MAP_KEY={key}"
FIRMS_COST_PER_REQUEST = 10
FIRMS_MARGIN = 100
FIRMS_LIMIT_WAIT_S = 60.0
FIRMS_LIMIT_MAX_WAIT_S = 3 * 3600.0
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
OVERPASS_URLS = (OVERPASS_URL, "https://overpass.kumi.systems/api/interpreter")  # main instance, then a mirror
OVERPASS_ATTEMPTS = 3
OVERPASS_RETRY_S = 20.0
OVERPASS_TIMEOUT_S = 300

GDAL_REMOTE_ENV = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
    "GDAL_HTTP_MAX_RETRY": "3",
    "GDAL_HTTP_RETRY_DELAY": "2",
}
