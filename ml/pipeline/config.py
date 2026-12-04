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
# Offset detection for local files without metadata: share of clear B02-B04 pixels
# below DN 1000. With the offset that share is ~0 (it would mean negative reflectance).
OFFSET_DETECT_BANDS = ("B02", "B03", "B04")
OFFSET_DETECT_DN = 1000
OFFSET_MAX_SHARE_BELOW = 0.001  # at most this share below 1000 -> offset present
NO_OFFSET_MIN_SHARE_BELOW = 0.01  # at least this share below 1000 -> no offset
OFFSET_DETECT_MIN_PIXELS = 1000
# Float inputs are accepted only as reflectance: 1st-99th percentile of clear values
# within this range (slightly negative and >1 values occur in L2A).
FLOAT_REFLECTANCE_RANGE = (-0.2, 1.5)
# Plausibility of the scaling after harmonization: median B08 (NIR) DN of clear
# vegetation and bare-land pixels (SCL 4, 5) of a period. Real scenes are roughly
# 1500..4500; values far outside mean wrong scaling (e.g. reflectance x 100, double
# offset of a dark scene, DN x 10).
PLAUSIBLE_B08_MEDIAN_DN = (500, 8000)
PLAUSIBLE_MIN_PIXELS = 100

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
WORLDCOVER_YEAR = 2021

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
RANDOM_SEED = 42  # no randomness in this stage; kept for later models
GDAL_REMOTE_ENV = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
    "GDAL_HTTP_MAX_RETRY": "3",
    "GDAL_HTTP_RETRY_DELAY": "2",
}
