"""Read pre-downloaded Sentinel-2 L2A scenes from GeoTIFFs (offline source).

Same output contract as `copernicus` (see `sources/__init__.py`). Input layout:

    data/inputs/                    (or --inputs-dir)
      <anything>_2023-06-14_<anything>.tif   one acquisition per file; the date is
      <anything>_20230619_<anything>.tif     taken from YYYY-MM-DD or YYYYMMDD in the name

Each file holds B02, B03, B04, B08, B11, B12 and SCL. Bands are matched by their
band description; files without descriptions must have exactly these 7 bands in
this order. Any CRS/resolution is accepted: bands are resampled onto the 10 m
pipeline grid with nearest neighbour. Only files whose date falls inside the period
are used.

Value types. Integer files hold digital numbers (DN = reflectance * 10000, possibly
+ 1000, see below). Float files are accepted only when they hold reflectance 0..1
(checked on the clear pixels); they are converted to DN = round(reflectance * 10000)
with no offset. Other float files are refused.

Scaling. Products from processing baseline 04.00 on store DN = reflectance * 10000
+ 1000 (BOA_ADD_OFFSET = -1000); older products and CDSE openEO output have no
offset. For every file both sources of evidence are used:
- metadata: BOA_ADD_OFFSET tag, PROCESSING_BASELINE tag or GDAL band scale/offset;
- the value distribution of its clear visible-band pixels (detect_offset_from_values),
  when the file has enough clear pixels.
Metadata that contradicts the values is refused (e.g. a double offset: data already
harmonized but still tagged -1000). Files that disagree with each other within a
period are refused, and run.py refuses before/after pairs that differ. A file
without metadata and with too few clear pixels takes the offset of the other files
of its period. DN are harmonized to "no offset" on reading.
Known risk: a scene of only very bright bare ground (desert, snow) has almost no
visible values below DN 1000 even without the offset and can look offset; then the
run is refused rather than silently mis-scaled (add correct metadata to proceed).

Plausibility. After harmonization the median B08 of clear vegetation and bare-land
pixels (SCL 4, 5) of a period must lie in config.PLAUSIBLE_B08_MEDIAN_DN; otherwise
the scaling is wrong and the period is refused.

No data. -32768 (and NaN in float files) is always no data, and so is the file's
declared nodata value. DN 0 is no data only when the file declares no nodata value
or carries the offset (the ESA L2A convention "DN=0 remains NO_DATA"); in files that
declare another nodata value (e.g. CDSE output, -32768) 0 is a valid value. Inside
the stack no data is config.S2_DN_NODATA (-32768) for spectral bands and SCL class 0.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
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


def _value_kind(src: rasterio.DatasetReader, path: Path, idx: dict[str, int]) -> str:
    """'int' or 'float' for the spectral bands; anything else is refused."""
    kinds = {np.dtype(src.dtypes[idx[b] - 1]).kind for b in config.S2_SPECTRAL_BANDS}
    if kinds <= {"i", "u"}:
        return "int"
    if kinds == {"f"}:
        return "float"
    raise PipelineError(
        f"{path.name}: unsupported band data types {sorted(set(src.dtypes))}; expected integer DN "
        "or float reflectance 0..1."
    )


# --------------------------------------------------------------------------- scaling
def _check_offset(value: str | float, path: Path, source: str) -> int:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise PipelineError(f"{path.name}: {source} is not a number ({value!r}); expected 0 or -1000.") from None
    if not np.isfinite(number) or int(round(number)) not in (0, config.S2_BOA_ADD_OFFSET):
        raise PipelineError(f"{path.name}: unsupported reflectance offset {value!r} (from {source}); expected 0 or -1000.")
    return int(round(number))


def offset_from_metadata(src: rasterio.DatasetReader, path: Path) -> int | None:
    """DN offset (0 or -1000) declared in the file, or None if it says nothing."""
    idx = _band_indexes(src, path)
    tags = {k.upper(): v for k, v in src.tags().items()}
    band_tags = [{k.upper(): v for k, v in src.tags(idx[b]).items()} for b in config.S2_SPECTRAL_BANDS]
    for t in [tags, *band_tags]:
        for key, value in t.items():
            if key.startswith("BOA_ADD_OFFSET"):
                return _check_offset(value, path, f"tag {key}")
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
    if raw.dtype.kind == "f":
        nod |= ~np.isfinite(raw)
    if declared is not None and np.isfinite(declared):
        nod |= raw == declared
    if zero_is_nodata:
        nod |= raw == 0
    return nod


def offset_share_decision(share: float) -> int | None:
    """-1000, 0, or None (ambiguous) from the share of clear visible DN below 1000."""
    if share <= config.OFFSET_MAX_SHARE_BELOW:
        return config.S2_BOA_ADD_OFFSET
    if share >= config.NO_OFFSET_MIN_SHARE_BELOW:
        return 0
    return None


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
    decision = offset_share_decision(share)
    if decision is None:
        raise PipelineError(
            f"{label}: cannot tell whether the -1000 offset is applied ({share:.2%} of clear visible pixels are "
            f"below DN {config.OFFSET_DETECT_DN}); add a BOA_ADD_OFFSET or PROCESSING_BASELINE tag to the GeoTIFFs."
        )
    return decision


@dataclass
class FileScaling:
    path: Path
    kind: str  # "int" or "float" (float = reflectance 0..1)
    metadata: int | None  # offset declared in the file
    from_values: int | None  # offset suggested by its own values (None: too few pixels or ambiguous)
    sample: np.ndarray  # clear visible-band DN (float files already * 10000)

    @property
    def decided(self) -> int | None:
        return self.metadata if self.metadata is not None else self.from_values


def inspect_file(path: Path, step: int = 4, known_offset: int | None = None) -> FileScaling:
    """Value type, declared offset and value-based offset of one file (decimated read)."""
    from ..processing.cloud_mask import scl_valid  # local import: processing imports this package

    with rasterio.open(path) as src:
        idx = _band_indexes(src, path)
        kind = _value_kind(src, path, idx)
        meta = known_offset if known_offset is not None else offset_from_metadata(src, path)
        shape = (max(1, src.height // step), max(1, src.width // step))
        scl = src.read(idx[config.S2_SCL_BAND], out_shape=shape, resampling=Resampling.nearest)
        clear = scl_valid(np.clip(np.nan_to_num(scl), 0, 255).astype(np.uint8)) & (scl > 0)
        zero_is_nodata = src.nodata is None or bool(meta)
        bands = {b: src.read(idx[b], out_shape=shape, resampling=Resampling.nearest) for b in config.S2_SPECTRAL_BANDS}
        ok = clear.copy()
        for raw in bands.values():
            ok &= ~_nodata_mask(raw, src.nodata, zero_is_nodata)

    if kind == "float":
        values = np.concatenate([bands[b][ok] for b in config.S2_SPECTRAL_BANDS]).astype(np.float64)
        if values.size < config.OFFSET_DETECT_MIN_PIXELS:
            raise PipelineError(f"{path.name}: too few clear pixels ({values.size}) to check float reflectance values.")
        lo, hi = np.percentile(values, [1, 99])
        if not (config.FLOAT_REFLECTANCE_RANGE[0] <= lo and hi <= config.FLOAT_REFLECTANCE_RANGE[1]):
            raise PipelineError(
                f"{path.name}: float values are not reflectance 0..1 (1st-99th percentile {lo:.4g}..{hi:.4g}); "
                "convert the file to integer DN or to reflectance 0..1."
            )
        if meta not in (None, 0):
            raise PipelineError(f"{path.name}: float reflectance cannot carry the -1000 DN offset declared in its metadata.")
        meta = 0  # physical reflectance has no BOA offset
        scale = 1.0 / config.S2_DN_SCALE
    else:
        scale = 1.0
    sample = np.concatenate([bands[b][ok] for b in config.OFFSET_DETECT_BANDS]).astype(np.float64) * scale
    from_values = None
    if sample.size >= config.OFFSET_DETECT_MIN_PIXELS:
        from_values = offset_share_decision(float(np.mean(sample < config.OFFSET_DETECT_DN)))
    info = FileScaling(path=path, kind=kind, metadata=meta, from_values=from_values, sample=sample)
    if meta is not None and from_values is not None and meta != from_values:
        raise PipelineError(
            f"{path.name}: the declared offset ({meta}) contradicts the values, which look like offset {from_values} "
            "(a double offset, or a scene of only very bright bare ground); fix the metadata or harmonize the file."
        )
    return info


def detect_period_offset(files: list[tuple[date, Path]], period: Period, known_offset: int | None = None) -> int:
    """One offset for all files of a period, checked file by file; disagreement is refused."""
    infos = [inspect_file(path, known_offset=known_offset) for _, path in files]
    decided = {i.path: i.decided for i in infos if i.decided is not None}
    found = sorted(set(decided.values()))
    if len(found) > 1:
        examples = {o: next(p.name for p, v in decided.items() if v == o) for o in found}
        raise PipelineError(
            f"Period {period.label} mixes reflectance scalings ("
            + ", ".join(f"offset {o} e.g. {name}" for o, name in examples.items())
            + "); harmonize the inputs first."
        )
    undecided = [i for i in infos if i.decided is None]
    if found:
        if undecided:
            log.info("period %s: %d file(s) with too few clear pixels take offset %d", period.label, len(undecided), found[0])
        return found[0]
    pooled = detect_offset_from_values(np.concatenate([i.sample for i in undecided]), f"Period {period.label}")
    log.info("period %s: offset %d detected from the pooled values of %d file(s)", period.label, pooled, len(undecided))
    return pooled


def check_plausible(stack: SceneStack) -> float | None:
    """Median harmonized B08 of clear vegetation / bare land must be plausible."""
    from ..processing.cloud_mask import valid_observations

    land = valid_observations(stack) & np.isin(stack.scl, (4, 5))
    values = stack.bands["B08"][land]
    if values.size < config.PLAUSIBLE_MIN_PIXELS:
        log.debug("period %s: too few clear land pixels for the B08 plausibility check", stack.period.label)
        return None
    median = float(np.median(values))
    lo, hi = config.PLAUSIBLE_B08_MEDIAN_DN
    if not lo <= median <= hi:
        raise PipelineError(
            f"Period {stack.period.label}: median B08 of clear vegetation and bare land is {median:.0f} DN, outside "
            f"the plausible range {lo}..{hi}; the inputs are probably scaled differently (expected DN = reflectance "
            "x 10000, offset removed)."
        )
    return median


# --------------------------------------------------------------------------- reading
def read_scene(path: Path, grid: Grid, offset: int = 0) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """One scene file -> (harmonized int16 DN bands, uint8 SCL) on the pipeline grid."""
    with rasterio.open(path) as src:
        idx = _band_indexes(src, path)
        kind = _value_kind(src, path, idx)
        zero_is_nodata = src.nodata is None or offset != 0
        out: dict[str, np.ndarray] = {}
        for band, i in idx.items():
            raw = src.read(i)
            nod = _nodata_mask(raw, src.nodata, zero_is_nodata)
            if band == config.S2_SCL_BAND:
                bad = nod | (raw < 0) | (raw > 255)
                arr = np.where(bad, 0, np.nan_to_num(raw)).astype(np.uint8)
                nodata, dtype = 0, np.uint8
            else:
                if kind == "float":  # reflectance 0..1 -> DN, no offset
                    arr = np.round(np.nan_to_num(raw.astype(np.float64)) / config.S2_DN_SCALE)
                else:
                    arr = raw.astype(np.int64) + offset  # harmonize to "no offset"
                arr = np.clip(arr, _INT16_MIN + 1, 32767).astype(np.int32)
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

    `known_offset` replaces the file metadata (the CDSE backend states offset 0 for
    its collection); the value check still runs and must agree.
    """
    files = sorted(f for f in files if period.contains(f[0]))
    if not files:
        raise PipelineError(f"Period {period.label}: no Sentinel-2 scenes found.")
    offset = detect_period_offset(files, period, known_offset)
    grid = aoi.grid
    t = len(files)
    bands = {b: np.full((t, *grid.shape), config.S2_DN_NODATA, dtype=np.int16) for b in config.S2_SPECTRAL_BANDS}
    scl = np.zeros((t, *grid.shape), dtype=np.uint8)
    for k, (_, path) in enumerate(files):
        scene, scl[k] = read_scene(path, grid, offset)
        for b in config.S2_SPECTRAL_BANDS:
            bands[b][k] = scene[b]
    stack = SceneStack(
        period=period, grid=grid, dates=[d for d, _ in files], bands=bands, scl=scl, input_offset=offset
    )
    check_plausible(stack)
    return stack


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
