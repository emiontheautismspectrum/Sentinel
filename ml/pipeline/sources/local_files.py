"""Read pre-downloaded Sentinel-2 L2A scenes from GeoTIFFs (offline source).

Same output contract as `copernicus` (see `sources/__init__.py`). Input layout:

    data/inputs/                    (or --inputs-dir)
      <anything>_2023-06-14_<anything>.tif   one acquisition per file; the date is
      <anything>_20230619_<anything>.tif     taken from YYYY-MM-DD or YYYYMMDD in the name

Each file holds B02, B03, B04, B08, B11, B12 (DN) and SCL. Bands are matched by
their band description; files without descriptions must have exactly these 7 bands
in this order. Any CRS/resolution is accepted: bands are resampled onto the 10 m
pipeline grid with nearest neighbour. Only files whose date falls inside the period
are used.

Scaling. Products from processing baseline 04.00 on store DN = reflectance * 10000
+ 1000 (BOA_ADD_OFFSET = -1000); older products and CDSE openEO output have no
offset. The offset of each file is taken from its metadata when present
(BOA_ADD_OFFSET tag, PROCESSING_BASELINE tag, or GDAL band scale/offset), otherwise
from the value distribution of clear visible-band pixels of the whole period (see
detect_offset_from_values). DN are harmonized to "no offset" on reading. A period
that mixes scalings is refused, and run.py refuses before/after pairs that differ.

No data. -32768 is always no data, and so is the file's declared nodata value. DN 0
is no data only when the file declares no nodata value or carries the offset (the
ESA L2A convention "DN=0 remains NO_DATA"); in files that declare another nodata
value (e.g. CDSE output, -32768) 0 is a valid value. Inside the stack no data is
config.S2_DN_NODATA (-32768) for spectral bands and SCL class 0.
"""

from __future__ import annotations

import logging
import re
from datetime import date
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import Resampling, reproject

from .. import config
from ..aoi import AOI, Grid
from ..errors import PipelineError
from ..period import Period
from . import SceneStack

log = logging.getLogger(__name__)

_DATE_RE = re.compile(r"(?<!\d)(\d{4})-?(\d{2})-?(\d{2})(?!\d)")
_INT16_MIN = -32768


def date_from_name(name: str) -> date | None:
    for y, m, d in _DATE_RE.findall(name):
        try:
            return date(int(y), int(m), int(d))
        except ValueError:
            continue
    return None


def _band_indexes(src: rasterio.DatasetReader, path: Path) -> dict[str, int]:
    desc = [(d or "").strip().upper() for d in src.descriptions]
    if all(b in desc for b in config.S2_ALL_BANDS):
        return {b: desc.index(b) + 1 for b in config.S2_ALL_BANDS}
    if src.count == len(config.S2_ALL_BANDS) and not any(desc):
        return {b: i + 1 for i, b in enumerate(config.S2_ALL_BANDS)}
    raise PipelineError(
        f"{path.name}: cannot identify bands {', '.join(config.S2_ALL_BANDS)} "
        f"(descriptions: {src.descriptions}, count: {src.count})."
    )


# --------------------------------------------------------------------------- scaling
def _check_offset(value: float, path: Path, source: str) -> int:
    offset = int(round(value))
    if offset not in (0, config.S2_BOA_ADD_OFFSET):
        raise PipelineError(f"{path.name}: unsupported reflectance offset {value} (from {source}); expected 0 or -1000.")
    return offset


def offset_from_metadata(src: rasterio.DatasetReader, path: Path) -> int | None:
    """DN offset (0 or -1000) declared in the file, or None if it says nothing."""
    idx = _band_indexes(src, path)
    tags = {k.upper(): v for k, v in src.tags().items()}
    band_tags = [{k.upper(): v for k, v in src.tags(idx[b]).items()} for b in config.S2_SPECTRAL_BANDS]
    for t in [tags, *band_tags]:
        for key, value in t.items():
            if key.startswith("BOA_ADD_OFFSET"):
                return _check_offset(float(value), path, key)
    if "PROCESSING_BASELINE" in tags:
        try:
            baseline = float(tags["PROCESSING_BASELINE"])
        except ValueError:
            raise PipelineError(f"{path.name}: cannot read PROCESSING_BASELINE {tags['PROCESSING_BASELINE']!r}.") from None
        return config.S2_BOA_ADD_OFFSET if baseline >= 4.0 else 0
    i = idx[config.S2_SPECTRAL_BANDS[0]] - 1
    scale, offset = src.scales[i], src.offsets[i]
    if scale and abs(scale - config.S2_DN_SCALE) < 1e-9:  # GDAL: physical = DN * scale + offset
        return _check_offset(offset / scale, path, "GDAL band scale/offset")
    return None


def _nodata_mask(raw: np.ndarray, declared: float | None, zero_is_nodata: bool) -> np.ndarray:
    nod = raw == _INT16_MIN
    if declared is not None and np.isfinite(declared):
        nod |= raw == declared
    if zero_is_nodata:
        nod |= raw == 0
    return nod


def _clear_visible_sample(src: rasterio.DatasetReader, path: Path, step: int = 4) -> np.ndarray:
    """Clear-sky visible-band DN of one file (every `step`-th pixel), no-data removed."""
    from ..processing.cloud_mask import scl_valid  # local import: processing imports this package

    idx = _band_indexes(src, path)
    shape = (max(1, src.height // step), max(1, src.width // step))
    scl = src.read(idx[config.S2_SCL_BAND], out_shape=shape, resampling=Resampling.nearest)
    clear = scl_valid(np.clip(scl, 0, 255).astype(np.uint8)) & (scl > 0)
    zero_is_nodata = src.nodata is None  # raw files here: no offset known yet
    values = []
    for b in config.OFFSET_DETECT_BANDS:
        raw = src.read(idx[b], out_shape=shape, resampling=Resampling.nearest)
        ok = clear & ~_nodata_mask(raw, src.nodata, zero_is_nodata)
        values.append(raw[ok].astype(np.int32))
    return np.concatenate(values)


def detect_offset_from_values(values: np.ndarray, label: str) -> int:
    """Offset from the distribution of clear visible-band DN.

    With the -1000 offset, clear pixels almost never fall below DN 1000 (that would be
    negative reflectance). Without it, vegetation, water and shadows in B02-B04 put
    a clear share of pixels below 1000. In between the data are ambiguous.
    """
    if values.size < config.OFFSET_DETECT_MIN_PIXELS:
        raise PipelineError(
            f"{label}: too few clear pixels ({values.size}) to tell whether the -1000 offset is applied; "
            "add a BOA_ADD_OFFSET or PROCESSING_BASELINE tag to the GeoTIFFs."
        )
    share = float(np.mean(values < config.OFFSET_DETECT_DN))
    if share <= config.OFFSET_MAX_SHARE_BELOW:
        return config.S2_BOA_ADD_OFFSET
    if share >= config.NO_OFFSET_MIN_SHARE_BELOW:
        return 0
    raise PipelineError(
        f"{label}: cannot tell whether the -1000 offset is applied ({share:.2%} of clear visible pixels are "
        f"below DN {config.OFFSET_DETECT_DN}); add a BOA_ADD_OFFSET or PROCESSING_BASELINE tag to the GeoTIFFs."
    )


def detect_period_offset(files: list[tuple[date, Path]], period: Period) -> int:
    """One offset for all files of a period; mixed scaling is refused."""
    per_file: dict[Path, int] = {}
    unknown: list[Path] = []
    samples = []
    for _, path in files:
        with rasterio.open(path) as src:
            meta = offset_from_metadata(src, path)
            if meta is None:
                unknown.append(path)
                samples.append(_clear_visible_sample(src, path))
            else:
                per_file[path] = meta
    if unknown:
        guessed = detect_offset_from_values(np.concatenate(samples), f"Period {period.label}")
        log.info("period %s: offset %d detected from values of %d file(s)", period.label, guessed, len(unknown))
        per_file.update({p: guessed for p in unknown})
    found = sorted(set(per_file.values()))
    if len(found) > 1:
        examples = {o: next(p.name for p, v in per_file.items() if v == o) for o in found}
        raise PipelineError(
            f"Period {period.label} mixes reflectance scalings ("
            + ", ".join(f"offset {o} e.g. {name}" for o, name in examples.items())
            + "); harmonize the inputs first."
        )
    return found[0]


# --------------------------------------------------------------------------- reading
def read_scene(path: Path, grid: Grid, offset: int = 0) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """One scene file -> (harmonized int16 DN bands, uint8 SCL) on the pipeline grid."""
    with rasterio.open(path) as src:
        idx = _band_indexes(src, path)
        zero_is_nodata = src.nodata is None or offset != 0
        out: dict[str, np.ndarray] = {}
        for band, i in idx.items():
            raw = src.read(i)
            nod = _nodata_mask(raw, src.nodata, zero_is_nodata)
            if band == config.S2_SCL_BAND:
                arr = np.where(nod | (raw < 0) | (raw > 255), 0, raw).astype(np.uint8)
                nodata, dtype = 0, np.uint8
            else:
                arr = raw.astype(np.int32) + offset  # harmonize to "no offset"
                arr = np.clip(arr, _INT16_MIN + 1, 32767)
                arr[nod] = config.S2_DN_NODATA
                arr = arr.astype(np.int16)
                nodata, dtype = config.S2_DN_NODATA, np.int16
            dst = np.full(grid.shape, nodata, dtype=dtype)
            reproject(
                source=arr,
                destination=dst,
                src_transform=src.transform,
                src_crs=src.crs,
                src_nodata=nodata,
                dst_transform=grid.transform,
                dst_crs=grid.crs,
                dst_nodata=nodata,
                resampling=Resampling.nearest,
            )
            out[band] = dst
    scl = out.pop(config.S2_SCL_BAND)
    return out, scl


def stack_from_files(
    files: list[tuple[date, Path]], aoi: AOI, period: Period, known_offset: int | None = None
) -> SceneStack:
    """Build a SceneStack from per-date GeoTIFFs (shared by both sources).

    `known_offset` skips detection (the CDSE backend states offset 0 in its metadata).
    """
    files = sorted(f for f in files if period.contains(f[0]))
    if not files:
        raise PipelineError(f"Period {period.label}: no Sentinel-2 scenes found.")
    offset = known_offset if known_offset is not None else detect_period_offset(files, period)
    grid = aoi.grid
    t = len(files)
    bands = {b: np.full((t, *grid.shape), config.S2_DN_NODATA, dtype=np.int16) for b in config.S2_SPECTRAL_BANDS}
    scl = np.zeros((t, *grid.shape), dtype=np.uint8)
    for k, (_, path) in enumerate(files):
        scene, scl[k] = read_scene(path, grid, offset)
        for b in config.S2_SPECTRAL_BANDS:
            bands[b][k] = scene[b]
    return SceneStack(
        period=period, grid=grid, dates=[d for d, _ in files], bands=bands, scl=scl, input_offset=offset
    )


def fetch_scenes(aoi: AOI, period: Period, inputs_dir: Path = config.INPUTS_DIR) -> SceneStack:
    inputs_dir = Path(inputs_dir)
    if not inputs_dir.is_dir():
        raise PipelineError(f"Local inputs folder not found: {inputs_dir}")
    files = []
    for path in sorted(inputs_dir.rglob("*")):
        if path.suffix.lower() not in (".tif", ".tiff"):
            continue
        day = date_from_name(path.name)
        if day is None:
            log.warning("skipping %s: no date in the file name", path.name)
            continue
        files.append((day, path))
    return stack_from_files(files, aoi, period)
