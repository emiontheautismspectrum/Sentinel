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

Value types. Integer bands are DN. Float bands are accepted only as reflectance 0..1
(1st-99th percentile of clear values in FLOAT_REFLECTANCE_RANGE, 99th percentile at
least FLOAT_MIN_P99) and become DN = round(reflectance * 10000) before the offset.

Offset (--local-offset). Products from processing baseline 04.00 on store
DN = reflectance * 10000 + 1000 (BOA_ADD_OFFSET = -1000).
- "0" or "-1000": that offset is applied to every file. The evidence below is still
  collected and only produces a warning when it disagrees.
- "auto" (default): decided per file, never guessed:
  * a -1000 tag (BOA_ADD_OFFSET, PROCESSING_BASELINE >= 04.00, GDAL scale/offset) is
    accepted only if the values confirm it: at most OFFSET_MAX_SHARE_BELOW of the
    clear visible values below DN 1000, and clear water (if any) not dark in B12;
  * a 0 tag is accepted unless clear water says the offset is there;
  * without a tag, only a dark target decides: the 10th percentile of B12 over
    clear water (SCL 6) below DN 1000 means no offset, at or above means offset.
    "No visible values below 1000" alone never decides -1000 (bright bare scenes);
  * a file without a tag and with too few clear values is dropped (warning); a file
    without a tag and without clear water is refused (use --local-offset).
  Files of a period that disagree are refused; run.py refuses before/after pairs
  that disagree. If every file of a period is dropped the period is refused.
Fully cloudy files (and float files with too few clear values to verify) are dropped
with a warning in every mode, unless no file is left.

Plausibility. After harmonization the median B08 of clear vegetation and bare-land
pixels (SCL 4, 5) of each file must lie in PLAUSIBLE_B08_MEDIAN_DN, judged only when
such pixels are at least PLAUSIBLE_MIN_LAND_SHARE of the file's pixels with data
(mostly cloudy scenes are skipped). This catches gross scaling errors only; a
+-1000 offset error stays inside the window.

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
_HINT = "pass --local-offset 0 or --local-offset -1000 once the data product is known"


def date_from_name(name: str) -> date | None:
    for y, m, d in _DATE_RE.findall(name):
        try:
            return date(int(y), int(m), int(d))
        except ValueError:
            continue
    return None


def parse_local_offset(value: str | int | None) -> int | None:
    """None for auto, else the offset applied to every local file."""
    if value is None or str(value) == "auto":
        return None
    if str(value) not in config.LOCAL_OFFSET_CHOICES:
        raise PipelineError(f"--local-offset must be one of {', '.join(config.LOCAL_OFFSET_CHOICES)}, got {value!r}.")
    return int(value)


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


# --------------------------------------------------------------------------- evidence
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


@dataclass
class FileEvidence:
    path: Path
    kind: str  # "int" or "float" (float = reflectance 0..1)
    metadata: int | None  # offset declared in the file
    clear_values: int  # clear visible-band values in the decimated read
    share_below: float | None  # share of them below DN 1000 (None: too few to judge)
    dark_target: int | None  # offset said by clear water in B12 (None: not enough water)
    float_verified: bool  # float range checked on enough values (always True for int)


def inspect_file(path: Path, step: int = 4) -> FileEvidence:
    """Collect the scaling evidence of one file from a 1:`step` decimated read."""
    from ..processing.cloud_mask import scl_valid  # local import: processing imports this package

    with rasterio.open(path) as src:
        idx = _band_indexes(src, path)
        kind = _value_kind(src, path, idx)
        meta = offset_from_metadata(src, path)
        shape = (max(1, src.height // step), max(1, src.width // step))
        scl = src.read(idx[config.S2_SCL_BAND], out_shape=shape, resampling=Resampling.nearest)
        scl = np.clip(np.nan_to_num(scl), 0, 255).astype(np.uint8)
        clear = scl_valid(scl) & (scl > 0)
        zero_is_nodata = src.nodata is None or bool(meta)
        bands = {b: src.read(idx[b], out_shape=shape, resampling=Resampling.nearest) for b in config.S2_SPECTRAL_BANDS}
        ok = clear.copy()
        for raw in bands.values():
            ok &= ~_nodata_mask(raw, src.nodata, zero_is_nodata)

    if kind == "float":
        values = np.concatenate([bands[b][ok] for b in config.S2_SPECTRAL_BANDS]).astype(np.float64)
        verified = values.size >= config.FLOAT_CHECK_MIN_VALUES
        if verified:
            lo, hi = np.percentile(values, [1, 99])
            rmin, rmax = config.FLOAT_REFLECTANCE_RANGE
            if not (rmin <= lo and hi <= rmax and hi >= config.FLOAT_MIN_P99):
                raise PipelineError(
                    f"{path.name}: float values are not reflectance 0..1 (1st-99th percentile {lo:.4g}..{hi:.4g}); "
                    "convert the file to integer DN or to reflectance 0..1."
                )
        dn = {b: v.astype(np.float64) / config.S2_DN_SCALE for b, v in bands.items()}
    else:
        verified = True
        dn = {b: v.astype(np.float64) for b, v in bands.items()}

    visible = np.concatenate([dn[b][ok] for b in config.OFFSET_DETECT_BANDS])
    share = float(np.mean(visible < config.OFFSET_DETECT_DN)) if visible.size >= config.OFFSET_DETECT_MIN_PIXELS else None
    water = ok & (scl == 6)
    dark = None
    if np.count_nonzero(water) >= config.DARK_TARGET_MIN_PIXELS:
        level = np.percentile(dn[config.DARK_TARGET_BAND][water], config.DARK_TARGET_PERCENTILE)
        dark = 0 if level < config.DARK_TARGET_DN else config.S2_BOA_ADD_OFFSET
    return FileEvidence(path, kind, meta, int(visible.size), share, dark, verified)


def _unusable(ev: FileEvidence) -> str | None:
    """Reason to drop a file in every mode, or None."""
    if ev.clear_values == 0:
        return "no clear pixels (fully cloudy)"
    if not ev.float_verified:
        return f"too few clear values ({ev.clear_values}) to verify its float reflectance"
    return None


def decide_auto(ev: FileEvidence) -> int | None:
    """Offset of one file in auto mode; None = drop the file. Raises on contradictions."""
    name, share = ev.path.name, ev.share_below
    if ev.metadata == config.S2_BOA_ADD_OFFSET:
        if ev.dark_target == 0:
            raise PipelineError(f"{name}: tagged with offset -1000, but clear water is dark in B12 (no offset); "
                                f"the tag contradicts the values (double offset?). Fix the metadata or {_HINT}.")
        if share is None:
            return None  # cannot confirm the tag
        if share > config.OFFSET_MAX_SHARE_BELOW:
            raise PipelineError(
                f"{name}: tagged with offset -1000, but {share:.2%} of clear visible values are below DN "
                f"{config.OFFSET_DETECT_DN} (at most {config.OFFSET_MAX_SHARE_BELOW:.1%} with the offset); the tag "
                f"contradicts the values (double offset?). Fix the metadata or {_HINT}."
            )
        return config.S2_BOA_ADD_OFFSET
    if ev.metadata == 0:
        if ev.dark_target == config.S2_BOA_ADD_OFFSET:
            raise PipelineError(f"{name}: tagged without offset, but clear water is bright in B12 (offset -1000); "
                                f"the tag contradicts the values. Fix the metadata or {_HINT}.")
        return 0
    if share is None:
        return None  # no tag and too few clear values: undecided, never inherited
    if ev.dark_target is None:
        raise PipelineError(f"{name}: no offset metadata and no clear water (SCL 6) to check the -1000 offset "
                            f"against; {_HINT}.")
    if ev.dark_target == config.S2_BOA_ADD_OFFSET and share > config.OFFSET_MAX_SHARE_BELOW:
        raise PipelineError(f"{name}: clear water says offset -1000 but {share:.2%} of clear visible values are "
                            f"below DN {config.OFFSET_DETECT_DN}; the evidence is inconsistent, {_HINT}.")
    return ev.dark_target


def is_confirmed(ev: FileEvidence, offset: int) -> bool:
    """Offset confirmed independently: metadata present AND (values or clear water agree).

    Values agree with -1000 when at most OFFSET_MAX_SHARE_BELOW of the clear visible
    values are below DN 1000, and with 0 when at least NO_OFFSET_MIN_SHARE_BELOW are.
    A file decided by clear water alone (no metadata) is not confirmed.
    """
    if ev.metadata is None or ev.metadata != offset:
        return False
    if ev.dark_target == offset:
        return True
    if ev.share_below is None:
        return False
    if offset == config.S2_BOA_ADD_OFFSET:
        return ev.share_below <= config.OFFSET_MAX_SHARE_BELOW
    return ev.share_below >= config.NO_OFFSET_MIN_SHARE_BELOW


def _disagreement(ev: FileEvidence, value: int) -> str | None:
    """Why the evidence of a file disagrees with an offset given on the command line."""
    if ev.metadata is not None and ev.metadata != value:
        return f"its metadata says {ev.metadata}"
    if ev.dark_target is not None and ev.dark_target != value:
        return f"clear water in {config.DARK_TARGET_BAND} says {ev.dark_target}"
    if value == config.S2_BOA_ADD_OFFSET and ev.share_below is not None and ev.share_below > config.OFFSET_MAX_SHARE_BELOW:
        return f"{ev.share_below:.2%} of clear visible values are below DN {config.OFFSET_DETECT_DN}"
    return None


@dataclass
class PeriodScaling:
    offset: int
    files: list[tuple[date, Path]]  # files kept
    warnings: list[str]
    confirmed: bool  # offset confirmed independently (see is_confirmed), or given explicitly
    basis: str  # how the offset was set, for metrics.json and error messages


def resolve_period(
    files: list[tuple[date, Path]],
    period: Period,
    local_offset: int | None = None,
    known_offset: int | None = None,
    offset_flag: str = "--local-offset",
) -> PeriodScaling:
    """Offset and usable files of a period.

    known_offset: CDSE output (collection metadata says 0); kept as is, but clear
    water must not contradict it. local_offset: --local-offset value (None = auto).
    """
    evidence = [(d, p, inspect_file(p)) for d, p in files]
    warnings: list[str] = []

    if known_offset is not None:
        for _, _, ev in evidence:
            if ev.dark_target is not None and ev.dark_target != known_offset:
                raise PipelineError(f"{ev.path.name}: clear water in {config.DARK_TARGET_BAND} contradicts the "
                                    f"backend's offset {known_offset}.")
        return PeriodScaling(known_offset, list(files), warnings, True, "backend collection metadata")

    kept, dropped = [], []
    for d, p, ev in evidence:
        reason = _unusable(ev)
        if reason is not None:
            dropped.append(f"{p.name} ({reason})")
        else:
            kept.append((d, p, ev))

    if local_offset is not None:
        disagree = [(ev.path.name, why) for _, _, ev in kept if (why := _disagreement(ev, local_offset))]
        if disagree:
            name, why = disagree[0]
            warnings.append(f"Period {period.label}: {offset_flag} {local_offset} disagrees with the evidence of "
                            f"{len(disagree)} of {len(kept)} file(s), e.g. {name}: {why}.")
        offset, confirmed, basis = local_offset, True, f"explicit {offset_flag}"
    else:
        decided = []
        for d, p, ev in kept:
            off = decide_auto(ev)
            if off is None:
                dropped.append(f"{p.name} (no usable offset evidence: no tag or unconfirmed tag, and "
                               f"{ev.clear_values} clear visible values)")
            else:
                decided.append((d, p, off))
        found = sorted({off for _, _, off in decided})
        if len(found) > 1:
            examples = {o: next(p.name for _, p, v in decided if v == o) for o in found}
            raise PipelineError(
                f"Period {period.label} mixes reflectance scalings ("
                + ", ".join(f"offset {o} e.g. {name}" for o, name in examples.items())
                + f"); harmonize the inputs or {_HINT}."
            )
        offset = found[0] if found else 0
        evidence_of = {p: ev for _, p, ev in kept}
        unconfirmed = [p.name for _, p, off in decided if not is_confirmed(evidence_of[p], off)]
        confirmed = bool(decided) and not unconfirmed
        basis = ("metadata confirmed by values or clear water" if confirmed else
                 f"auto, not confirmed for {len(unconfirmed)} of {len(decided)} file(s) (e.g. {unconfirmed[0]})"
                 if unconfirmed else "auto")
        kept = [(d, p, None) for d, p, _ in decided]

    if dropped:
        warnings.append(f"Period {period.label}: dropped {len(dropped)} file(s): " + "; ".join(dropped))
    if not kept:
        raise PipelineError(f"Period {period.label}: no usable file left ({'; '.join(dropped)}); {_HINT}, "
                            "or add clear scenes.")
    return PeriodScaling(offset, [(d, p) for d, p, _ in kept], warnings, confirmed, basis)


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
                if kind == "float":  # reflectance 0..1 -> DN
                    dn = np.round(np.nan_to_num(raw.astype(np.float64)) / config.S2_DN_SCALE)
                else:
                    dn = raw.astype(np.int64)
                arr = np.clip(dn + offset, _INT16_MIN + 1, 32767).astype(np.int32)  # harmonize to "no offset"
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


def check_plausible(bands: dict[str, np.ndarray], scl: np.ndarray, label: str) -> float | None:
    """Median harmonized B08 of clear vegetation / bare land of one scene must be plausible."""
    from ..processing.cloud_mask import scl_valid

    land = scl_valid(scl) & np.isin(scl, (4, 5))
    for arr in bands.values():
        land &= arr != config.S2_DN_NODATA
    values = bands["B08"][land]
    with_data = max(1, int(np.count_nonzero(scl > 0)))
    if values.size < config.PLAUSIBLE_MIN_PIXELS or values.size / with_data < config.PLAUSIBLE_MIN_LAND_SHARE:
        return None  # mostly cloudy: the few "land" pixels are often cloud edges
    median = float(np.median(values))
    lo, hi = config.PLAUSIBLE_B08_MEDIAN_DN
    if not lo <= median <= hi:
        raise PipelineError(
            f"{label}: median B08 of clear vegetation and bare land is {median:.0f} DN, outside the plausible range "
            f"{lo}..{hi}; the file is probably scaled differently (expected DN = reflectance x 10000, offset removed)."
        )
    return median


def stack_from_files(
    files: list[tuple[date, Path]],
    aoi: AOI,
    period: Period,
    known_offset: int | None = None,
    local_offset: int | None = None,
    offset_flag: str = "--local-offset",
) -> SceneStack:
    """Build a SceneStack from per-date GeoTIFFs (shared by both sources).

    known_offset: CDSE output; local_offset: explicit offset (None = auto), given by
    the command-line flag `offset_flag` (used in messages).
    """
    files = sorted(f for f in files if period.contains(f[0]))
    if not files:
        raise PipelineError(f"Period {period.label}: no Sentinel-2 scenes found.")
    scaling = resolve_period(files, period, local_offset=local_offset, known_offset=known_offset, offset_flag=offset_flag)
    for w in scaling.warnings:
        log.warning(w)
    grid = aoi.grid
    t = len(scaling.files)
    bands = {b: np.full((t, *grid.shape), config.S2_DN_NODATA, dtype=np.int16) for b in config.S2_SPECTRAL_BANDS}
    scl = np.zeros((t, *grid.shape), dtype=np.uint8)
    for k, (_, path) in enumerate(scaling.files):
        scene, scl[k] = read_scene(path, grid, scaling.offset)
        check_plausible(scene, scl[k], path.name)
        for b in config.S2_SPECTRAL_BANDS:
            bands[b][k] = scene[b]
    return SceneStack(
        period=period, grid=grid, dates=[d for d, _ in scaling.files], bands=bands, scl=scl,
        input_offset=scaling.offset, warnings=scaling.warnings,
        offset_confirmed=scaling.confirmed, offset_basis=scaling.basis,
    )


def fetch_scenes(
    aoi: AOI,
    period: Period,
    inputs_dir: Path = config.INPUTS_DIR,
    local_offset: int | None = None,
    offset_flag: str = "--local-offset",
) -> SceneStack:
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
    return stack_from_files(files, aoi, period, local_offset=local_offset, offset_flag=offset_flag)
