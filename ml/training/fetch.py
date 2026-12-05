"""Download a region-spread subset of the Ukraine forest change dataset (hard cap 10 GB).

The dataset (Hugging Face `Moriae/ukraine-forest-change-detection`) is three
`tar.zst` archives (train 64.7 GB, val 11.5 GB, test 14.9 GB). There are no
per-region shards: each archive stores all `A` images, then all `B` images, then
all labels, sorted by tile id, and tile ids are ordered by region. Instead of
reading an archive from its start, `training/zstd_seek.py` reads windows of a
few tens of MB from the middle (HTTP range requests) and cuts complete tar
members out of them; nothing else is downloaded and no archive is held in memory.

Per split (pair 2017-2020 only, sizes and caps in config.UKR_*):
- equal-width tile-id bins stand in for regions; every bin gets the same quota;
- train / val: before = `<tile>_2017-2020_A.tif`, after = `<tile>_2020-2024_A.tif`
  (the same 2020 image as `<tile>_2017-2020_B.tif`, checked pixel by pixel on val
  tiles); labels are the loose files of an earlier upload (`UKR_LOOSE_REVISION`);
- test: before = loose `<tile>_2017-2020_A.tif` (SHA-256 from the upload), after =
  `<tile>_2017-2020_B.tif` from the archive, label loose; loose labels are compared
  with the archive's own labels at its end;
- windows are anchored at random tiles of a bin (fixed seed) and every usable tile
  in a window is kept; a bin with more tiles than its quota is thinned at random;
- every image is checked against metadata.csv (channel means of NDVI and NBR equal
  the per-file statistics), every label against its changed-pixel count;
- files that already exist at their final path (from an earlier run) are reused
  after the same check.

    python -m training.fetch --split train      # also val, test
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import math
import shutil
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import requests
import urllib3

from pipeline import config
from pipeline.errors import PipelineError

from .zstd_seek import RemoteArchive, read_members

log = logging.getLogger("training.fetch")

SPLITS = ("train", "val", "test")
DOWNLOAD_LOG = "download_log.json"


@dataclass(frozen=True)
class TileRef:
    tile: str
    split: str
    before: str
    after: str
    label: str
    class_label: str
    change_frac: float
    id_bin: int


def hf_url(path: str, revision: str = config.UKR_REVISION) -> str:
    return config.UKR_HF_URL.format(revision=revision, path=path)


def tile_id(sample_id: str) -> str:
    return sample_id.rsplit("_", 1)[0]


def tile_num(tile: str) -> int:
    return int(tile.rsplit("_", 1)[1])


# --------------------------------------------------------------------------- download budget
class BudgetExceeded(PipelineError):
    pass


class Budget:
    """Network bytes of all fetch runs, persisted, with a hard cap."""

    def __init__(self, root: Path, cap_gb: float = config.UKR_MAX_DOWNLOAD_GB):
        self.path = root / DOWNLOAD_LOG
        self.cap = cap_gb * 1e9
        self.state = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {"bytes": 0}

    @property
    def used(self) -> int:
        return int(self.state["bytes"])

    def check(self, more: int) -> None:
        if self.used + more > self.cap:
            raise BudgetExceeded(f"download cap reached: {self.used / 1e9:.2f} GB used, next request "
                                f"{more / 1e6:.0f} MB, cap {self.cap / 1e9:.0f} GB (config.UKR_MAX_DOWNLOAD_GB)")

    def add(self, n: int, split: str) -> None:
        self.state["bytes"] = self.used + int(n)
        self.state[split] = int(self.state.get(split, 0)) + int(n)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.state, indent=1), encoding="utf-8")


def _get_small(url: str, session: requests.Session, budget: Budget, split: str) -> bytes:
    for attempt in range(config.UKR_HTTP_RETRIES):
        budget.check(1)  # refuse once the cap is reached, before any byte is asked for
        try:
            r = session.get(url, timeout=(30, 120))
            budget.add(len(r.content), split)  # error bodies count too
            if r.status_code == 404:
                raise PipelineError(f"not found on Hugging Face: {url}")
            r.raise_for_status()
            return r.content
        except (requests.RequestException, urllib3.exceptions.HTTPError, OSError) as exc:
            wait = min(60, 2 ** attempt)
            log.warning("download failed (%s), retry in %ss: %s", exc, wait, url)
            time.sleep(wait)
    raise PipelineError(f"download failed after {config.UKR_HTTP_RETRIES} attempts: {url}")


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(path)


# --------------------------------------------------------------------------- metadata and listings
def load_metadata(root: Path, session: requests.Session, budget: Budget) -> list[dict]:
    path = root / "metadata.csv"
    if not path.exists():
        _write(path, _get_small(hf_url("metadata.csv"), session, budget, "metadata"))
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def list_loose(path: str, session: requests.Session) -> dict[str, str | None]:
    """{file path: LFS sha256 or None} under `path` in the loose-file revision."""
    url = config.UKR_HF_TREE_URL.format(revision=config.UKR_LOOSE_REVISION, path=path)
    out: dict[str, str | None] = {}
    while url:
        r = session.get(url, timeout=(30, 120))
        r.raise_for_status()
        for x in r.json():
            if x.get("type") == "file":
                out[x["path"]] = (x.get("lfs") or {}).get("oid")
        url = r.links.get("next", {}).get("url")
    return out


def archive_order(meta: list[dict], split: str) -> list[str]:
    """Member order of the split's archive: A images, B images, labels, each sorted."""
    rows = [m for m in meta if m["split"] == split]
    return sorted(m["a_path"] for m in rows) + sorted(m["b_path"] for m in rows) + sorted(m["label_path"] for m in rows)


def id_bins(meta: list[dict], split: str, n_bins: int) -> tuple[int, int, int]:
    ids = [tile_num(tile_id(m["sample_id"])) for m in meta if m["split"] == split]
    return min(ids), max(ids), n_bins


def bin_of(num: int, spec: tuple[int, int, int]) -> int:
    lo, hi, n = spec
    return min(n - 1, (num - lo) * n // (hi - lo + 1))


def candidates(meta: list[dict], split: str, loose_labels: set[str], loose_a: set[str] | None = None) -> list[TileRef]:
    """Usable 2017-2020 samples of a split (see module docstring)."""
    by_id = {m["sample_id"]: m for m in meta}
    spec = id_bins(meta, split, config.UKR_ID_BINS[split])
    p1, p2 = config.UKR_PERIOD, config.UKR_SECOND_PERIOD
    out = []
    for m in meta:
        if m["split"] != split or not m["sample_id"].endswith("_" + p1) or m["label_path"] not in loose_labels:
            continue
        t = tile_id(m["sample_id"])
        b = bin_of(tile_num(t), spec)
        if split == "test":
            if loose_a is not None and m["a_path"] not in loose_a:
                continue
            out.append(TileRef(t, split, m["a_path"], m["b_path"], m["label_path"], m["class_label"],
                               float(m["change_frac"]), b))
            continue
        second = by_id.get(f"{t}_{p2}")
        # The 2020 image is shared only if the metadata says so (identical NDVI and NBR
        # means of the 2020 image); the pixel-by-pixel check is in `verify_shared_2020`.
        if second is None or second["NDVI_start"] != m["NDVI_end"] or second["NBR_start"] != m["NBR_end"]:
            continue
        out.append(TileRef(t, split, m["a_path"], second["a_path"], m["label_path"], m["class_label"],
                           float(m["change_frac"]), b))
    return sorted(out, key=lambda r: r.tile)


# --------------------------------------------------------------------------- per-file checks
def check_image(data: bytes, row: dict, which: str) -> None:
    """The image must be 10 x 256 x 256 in EPSG:3857 and its NDVI / NBR channel means
    must equal metadata.csv's NDVI_<which> / NBR_<which> (which = start for A, end for B)."""
    from rasterio.errors import RasterioError
    from rasterio.io import MemoryFile

    try:
        with MemoryFile(data) as mem, mem.open() as src:
            if src.count != 10 or (src.height, src.width) != (256, 256) or src.crs is None or src.crs.to_epsg() != 3857:
                raise PipelineError(f"{row['sample_id']}: unexpected raster layout {src.count}x{src.height}x{src.width}")
            bands = src.read().astype(np.float64)  # every strip is decompressed: a damaged one fails here
    except RasterioError as exc:
        raise PipelineError(f"{row['sample_id']} ({which} image) does not decode: {exc}") from None
    ndvi, nbr = bands[6], bands[7]
    tol = config.UKR_METADATA_TOL
    if abs(np.nanmean(ndvi) - float(row[f"NDVI_{which}"])) > tol or abs(np.nanmean(nbr) - float(row[f"NBR_{which}"])) > tol:
        raise PipelineError(f"{row['sample_id']} ({which} image): channel means differ from metadata.csv")


def check_label(data: bytes, row: dict) -> None:
    from rasterio.errors import RasterioError
    from rasterio.io import MemoryFile

    try:
        with MemoryFile(data) as mem, mem.open() as src:
            n = int(np.count_nonzero(np.nan_to_num(src.read(1)) > 0))
    except RasterioError as exc:
        raise PipelineError(f"{row['sample_id']}: label does not decode: {exc}") from None
    if n != int(row["changed_pixels"]):
        raise PipelineError(f"{row['sample_id']}: label has {n} changed pixels, metadata.csv says {row['changed_pixels']}")


# --------------------------------------------------------------------------- locating members
class Locator:
    """Maps member index -> approximate compressed offset by interpolation between
    observed members (calibration probes and every window read)."""

    def __init__(self, arc: RemoteArchive, order: list[str], n_images: int):
        self.arc, self.order = arc, order
        self.index = {n: i for i, n in enumerate(order)}
        n_labels = len(order) - n_images
        self.points: dict[int, int] = {0: 0, n_images: arc.size - n_labels * 3000}

    def estimate(self, i: int) -> int:
        keys = sorted(self.points)
        below = [k for k in keys if k <= i]
        above = [k for k in keys if k >= i]
        lo = below[-1] if below else keys[0]
        hi = above[0] if above else keys[-1]
        if hi == lo:
            return self.points[lo]
        return int(self.points[lo] + (self.points[hi] - self.points[lo]) * (i - lo) / (hi - lo))

    def observe(self, members) -> list[int]:
        idx = []
        for name, _, off in members:
            if name in self.index:
                self.points[self.index[name]] = off
                idx.append(self.index[name])
        return idx

    def read(self, i: int, nbytes: int, budget: Budget, split: str, attempts: int = 6):
        """Members of a window that should contain member i (each miss refines the map)."""
        lead = 4 * self.arc.window_size + (1 << 20)
        members = []
        for _ in range(attempts):
            start = max(0, min(self.estimate(i) - lead, self.arc.size - nbytes))
            budget.check(nbytes)
            before = self.arc.bytes_downloaded
            try:
                members = read_members(self.arc, start, nbytes)
            finally:
                budget.add(self.arc.bytes_downloaded - before, split)
            got = self.observe(members)
            if got and min(got) <= i <= max(got):
                break
        return members


def calibrate(loc: Locator, first: int, last: int, budget: Budget, split: str) -> None:
    n = config.UKR_CALIBRATION_PROBES
    for k in range(n):
        i = first + (last - first) * k // max(1, n - 1)
        loc.read(i, config.UKR_PROBE_MB << 20, budget, split, attempts=1)  # any members found refine the map


# --------------------------------------------------------------------------- main logic
def fetch_split(split: str, root: Path = config.UKR_DIR, seed: int = config.RANDOM_SEED,
                until: float | None = None) -> dict:
    """Fetch one split; `until` (epoch seconds) stops reading windows after that time."""
    session = requests.Session()
    budget = Budget(root)
    meta = load_metadata(root, session, budget)
    meta_by_path = {}
    for m in meta:
        meta_by_path[m["a_path"]] = (m, "start")
        meta_by_path[m["b_path"]] = (m, "end")
    rows_by_label = {m["label_path"]: m for m in meta}
    loose_labels = list_loose(f"{split}/label", session)
    loose_a = list_loose(f"{split}/A", session) if split == "test" else None
    cands = candidates(meta, split, set(loose_labels), set(loose_a) if loose_a is not None else None)
    by_tile = {r.tile: r for r in cands}
    rng = np.random.default_rng(seed)
    n_target = config.UKR_MAX_TILES[split]
    bins = sorted({r.id_bin for r in cands})
    quota = math.ceil(n_target / max(1, len(bins)))
    from_archive = ("before", "after") if split != "test" else ("after",)

    staging = root / "_staging" / split
    usable: dict[str, dict[str, Path]] = {}  # tile -> {"before"/"after": path of the archive file}
    source: dict[str, str] = {}

    # 1. files already on disk from an earlier run
    for r in cands:
        paths = {k: root / getattr(r, k) for k in from_archive}
        if all(p.exists() for p in paths.values()):
            try:
                for k, p in paths.items():
                    check_image(p.read_bytes(), *meta_by_path[getattr(r, k)])
                usable[r.tile] = paths
                source[r.tile] = "on disk from an earlier run"
            except PipelineError as exc:
                log.warning("existing file rejected: %s", exc)
    log.info("%s: %d candidate tiles in %d id bins (quota %d per bin), %d already on disk and valid", split,
             len(cands), len(bins), quota, len(usable))

    # 2. windows from the archive, bin by bin
    order = archive_order(meta, split)
    n_images = sum(1 for n in order if "/label/" not in n)
    arc = RemoteArchive(hf_url(config.UKR_ARCHIVES[split]), retries=config.UKR_HTTP_RETRIES,
                        chunk=config.UKR_RANGE_CHUNK_MB << 20, workers=config.UKR_RANGE_WORKERS,
                        read_timeout=config.UKR_READ_TIMEOUT_S).open()
    loc = Locator(arc, order, n_images)
    part = [loc.index[getattr(r, from_archive[0])] for r in cands]
    windows = []
    stop = ""

    def have(b: int) -> int:
        return sum(1 for t in usable if by_tile[t].id_bin == b)

    tries = {b: 0 for b in bins}
    try:
        if any(have(b) < quota for b in bins) and config.UKR_CALIBRATION_PROBES:
            calibrate(loc, min(part), max(part), budget, split)
        # Round robin over the bins, one window per bin and round: if the run is cut
        # short (cap or deadline), every region still has some tiles.
        while not stop:
            need = [b for b in bins if have(b) < quota and tries[b] < config.UKR_MAX_WINDOWS_PER_BIN
                    and any(r.tile not in usable for r in cands if r.id_bin == b)]
            if not need:
                break
            for b in need:
                if until is not None and time.time() > until:
                    stop = "deadline"
                    break
                in_bin = [r for r in cands if r.id_bin == b]
                todo = [r for r in in_bin if r.tile not in usable]
                anchor = todo[int(rng.integers(len(todo)))]
                tries[b] += 1
                members = loc.read(loc.index[getattr(anchor, from_archive[0])], config.UKR_WINDOW_MB << 20, budget,
                                   split, attempts=1)
                got = {name: data for name, data, _ in members}
                windows.append({"bin": b, "anchor": anchor.tile, "members": len(members),
                                "first": members[0][0] if members else None,
                                "last": members[-1][0] if members else None})
                for r in cands:  # a window that missed its bin still yields tiles of another
                    if r.tile in usable or not all(getattr(r, k) in got for k in from_archive):
                        continue
                    try:
                        paths = {}
                        for k in from_archive:
                            check_image(got[getattr(r, k)], *meta_by_path[getattr(r, k)])
                            paths[k] = staging / getattr(r, k)
                            _write(paths[k], got[getattr(r, k)])
                        usable[r.tile] = paths
                        source[r.tile] = "archive window"
                    except PipelineError as exc:
                        log.warning("window member rejected: %s", exc)
                log.info("%s bin %d: %d usable tiles after %d windows (%.2f GB downloaded in all runs)", split, b,
                         have(b), tries[b], budget.used / 1e9)
    except BudgetExceeded as exc:
        log.warning("%s; keeping the tiles found so far", exc)
        stop = "download cap"
    if stop:
        log.warning("%s: windows stopped (%s); per bin: %s", split, stop, {b: have(b) for b in bins})

    # 3. equal quota per bin, then the overall cap
    chosen: list[TileRef] = []
    for b in bins:
        tiles = sorted(t for t in usable if by_tile[t].id_bin == b)
        if len(tiles) > quota:
            tiles = sorted(rng.choice(tiles, size=quota, replace=False).tolist())
        chosen += [by_tile[t] for t in tiles]
    if len(chosen) > n_target:
        keep = set(rng.choice(len(chosen), size=n_target, replace=False).tolist())
        chosen = [r for i, r in enumerate(chosen) if i in keep]
    chosen.sort(key=lambda r: r.tile)

    # 4. move chosen archive files into place, fetch loose files, check labels
    for r in chosen:
        for k in from_archive:
            src, dst = usable[r.tile][k], root / getattr(r, k)
            if src != dst:
                dst.parent.mkdir(parents=True, exist_ok=True)
                src.replace(dst)
        if split == "test":
            have = (root / r.before).exists()
            data = (root / r.before).read_bytes() if have else _get_small(
                hf_url(r.before, config.UKR_LOOSE_REVISION), session, budget, split)
            expected = (loose_a or {}).get(r.before)
            if not expected or hashlib.sha256(data).hexdigest() != expected:
                raise PipelineError(f"{r.before}: SHA-256 differs from the upload's LFS id")
            check_image(data, *meta_by_path[r.before])
            if not have:
                _write(root / r.before, data)
        lab = root / r.label
        data = lab.read_bytes() if lab.exists() else _get_small(
            hf_url(r.label, config.UKR_LOOSE_REVISION), session, budget, split)
        check_label(data, rows_by_label[r.label])
        if not lab.exists():
            _write(lab, data)
    if staging.exists():
        shutil.rmtree(staging)  # unchosen tiles of this run (temporary files of this tool only)

    checks: dict = {"metadata_means_and_label_counts": "every stored file passed"}
    if split == "val":
        checks["shared_2020_image"] = verify_shared_2020(loc, chosen, root, budget, split)
    if split == "test":
        checks["loose_labels_equal_archive"] = verify_loose_labels(arc, session, budget, split)

    stored = sum((root / getattr(r, k)).stat().st_size for r in chosen for k in ("before", "after", "label"))
    if stored > config.UKR_MAX_STORED_GB * 1e9:
        raise PipelineError(f"subset stores {stored / 1e9:.1f} GB > {config.UKR_MAX_STORED_GB} GB")
    manifest = {
        "dataset": config.UKR_REPO,
        "revision": config.UKR_REVISION,
        "loose_revision": config.UKR_LOOSE_REVISION,
        "split": split,
        "pair": config.UKR_PERIOD,
        "selection": (f"{config.UKR_ID_BINS[split]} equal-width tile-id bins (ids are ordered by region; "
                      f"{len(bins)} have usable tiles), quota {quota} tiles per bin; files already on disk from "
                      f"earlier runs reused after the same checks, the rest from {config.UKR_WINDOW_MB} MB windows read from the middle of the archive, anchored at "
                      "random tiles of the bin; all usable tiles of a window kept, bins thinned at random to the "
                      "quota"),
        "seed": seed,
        "n_candidates": len(cands),
        "n_selected": len(chosen),
        "tiles_per_bin": {str(b): sum(1 for r in chosen if r.id_bin == b) for b in bins},
        "id_bins": dict(zip(("lo", "hi", "n"), id_bins(meta, split, config.UKR_ID_BINS[split]))),
        "windows": windows,
        "windows_stopped_early": stop or None,
        "download_bytes_this_split": budget.state.get(split, 0),
        "download_bytes_all_runs": budget.used,
        "stored_bytes": stored,
        "checks": checks,
        "tiles": [dict(asdict(r), source=source[r.tile],
                       sha256={k: hashlib.sha256((root / getattr(r, k)).read_bytes()).hexdigest()
                               for k in ("before", "after", "label")}) for r in chosen],
    }
    (root / f"manifest_{split}.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    log.info("%s: %d tiles (%s per bin), %.2f GB stored, %.2f GB downloaded in all runs", split, len(chosen),
             manifest["tiles_per_bin"], stored / 1e9, budget.used / 1e9)
    return manifest


def verify_shared_2020(loc: Locator, chosen: list[TileRef], root: Path, budget: Budget, split: str) -> list[dict]:
    """Read the B images of a few chosen tiles and compare them with their A(2020-2024)."""
    from rasterio.io import MemoryFile

    out = []
    for r in chosen[: config.UKR_VERIFY_B_TILES]:
        b_name = f"{split}/B/{r.tile}_{config.UKR_PERIOD}_B.tif"
        members = {n: d for n, d, _ in loc.read(loc.index[b_name], 8 << 20, budget, split)}
        if b_name not in members:
            out.append({"tile": r.tile, "b_2017_2020_equals_a_2020_2024": None})
            continue
        with MemoryFile(members[b_name]) as m1, m1.open() as s1:
            b = s1.read()
        with MemoryFile((root / r.after).read_bytes()) as m2, m2.open() as s2:
            a = s2.read()
        same = bool(np.array_equal(a, b, equal_nan=True))
        out.append({"tile": r.tile, "b_2017_2020_equals_a_2020_2024": same})
        if not same:
            raise PipelineError(f"{r.tile}: B(2017-2020) differs from A(2020-2024); the 2020 image is not shared")
    if not any(c["b_2017_2020_equals_a_2020_2024"] for c in out):
        raise PipelineError("the shared 2020 image could not be checked on any val tile")
    return out


def verify_loose_labels(arc: RemoteArchive, session: requests.Session, budget: Budget, split: str) -> list[dict]:
    """Labels at the end of the archive vs the loose labels of the earlier upload."""
    from rasterio.io import MemoryFile

    nbytes = min(16 << 20, arc.size)
    budget.check(nbytes)
    before = arc.bytes_downloaded
    try:
        members = read_members(arc, arc.size - nbytes, nbytes)
    finally:
        budget.add(arc.bytes_downloaded - before, split)
    labels = [(n, d) for n, d, _ in members if "/label/" in n][-10:]
    out = []
    for name, data in labels:
        loose = _get_small(hf_url(name, config.UKR_LOOSE_REVISION), session, budget, split)
        with MemoryFile(data) as m1, m1.open() as s1, MemoryFile(loose) as m2, m2.open() as s2:
            equal = bool(np.array_equal(s1.read(), s2.read(), equal_nan=True))
        out.append({"label": name, "equal": equal})
        if not equal:
            raise PipelineError(f"{name}: loose label differs from the archive label")
    if not out:
        raise PipelineError("no labels found at the end of the archive")
    return out


def _deadline(hhmm: str) -> float:
    from datetime import datetime, timedelta

    now = datetime.now()
    h, m = (int(x) for x in hhmm.split(":"))
    t = now.replace(hour=h, minute=m, second=0, microsecond=0)
    return (t if t > now else t + timedelta(days=1)).timestamp()


def reverify_split(split: str, root: Path = config.UKR_DIR, until: float | None = None,
                   written_after: float | None = None, labels_only: bool = False) -> dict:
    """Read again, with the current decoder, every archive file of the split's manifest
    and compare it byte for byte with the file on disk; compare the label of every
    manifest tile with the archive's own label. Files written before `written_after`
    (epoch seconds) are skipped: they came from reading the archive from its start.
    Nothing on disk is changed; a differing archive file is saved under
    data/ukraine/_reverified/. Writes data/ukraine/reverify_<split>.json."""
    session = requests.Session()
    budget = Budget(root)
    meta = load_metadata(root, session, budget)
    man = json.loads((root / f"manifest_{split}.json").read_text(encoding="utf-8"))
    order = archive_order(meta, split)
    n_images = sum(1 for n in order if "/label/" not in n)
    arc = RemoteArchive(hf_url(config.UKR_ARCHIVES[split]), retries=config.UKR_HTTP_RETRIES,
                        chunk=config.UKR_RANGE_CHUNK_MB << 20, workers=config.UKR_RANGE_WORKERS,
                        read_timeout=config.UKR_READ_TIMEOUT_S).open()
    loc = Locator(arc, order, n_images)
    loc.points[len(order)] = arc.size
    keys = ("before", "after") if split != "test" else ("after",)
    images = [t[k] for t in man["tiles"] for k in keys]
    skipped = [n for n in images if written_after and (root / n).stat().st_mtime < written_after]
    result: dict[str, bool | None] = {n: None for n in images if n not in skipped}
    labels: dict[str, bool | None] = {t["label"]: None for t in man["tiles"]}
    stop = ""

    def scan(todo: dict, nbytes: int) -> None:
        nonlocal stop
        for name in sorted(todo, key=lambda n: loc.index[n]):
            if todo[name] is not None or stop:
                continue
            for _ in range(3):
                if until is not None and time.time() > until:
                    stop = "deadline"
                    return
                members = loc.read(loc.index[name], nbytes, budget, split, attempts=1)
                compare(todo, members)
                if todo[name] is not None:
                    break

    def compare(todo: dict, members) -> None:
        for n, data, _ in members:
            if n in todo and todo[n] is None:
                same = data == (root / n).read_bytes()
                if not same and "/label/" in n:  # compare pixels: the loose upload may differ in metadata
                    from rasterio.io import MemoryFile

                    with MemoryFile(data) as m1, m1.open() as s1, \
                            MemoryFile((root / n).read_bytes()) as m2, m2.open() as s2:
                        same = (bool(np.array_equal(s1.read(), s2.read(), equal_nan=True))
                                and s1.transform == s2.transform and s1.crs == s2.crs)
                todo[n] = same
                if not same:
                    _write(root / "_reverified" / n, data)
                    log.warning("%s differs from the archive", n)

    def scan_tail(todo: dict) -> None:
        """Labels are the last members of an archive, small and alike, so they are coded
        with references far back: a window that starts inside the label part cannot be
        decoded without history (none of its members is trusted). The window therefore
        always ends at the archive end and doubles until it starts among the images."""
        nonlocal stop
        n = 8 << 20
        while any(v is None for v in todo.values()) and not stop:
            if until is not None and time.time() > until:
                stop = "deadline"
                return
            start = max(0, arc.size - n)
            budget.check(arc.size - start)
            before = arc.bytes_downloaded
            try:
                members = read_members(arc, start, arc.size - start)
            finally:
                budget.add(arc.bytes_downloaded - before, split)
            compare(todo, members)
            if start == 0 or n >= config.UKR_LABEL_TAIL_MAX_MB << 20 or (members and "/label/" not in members[0][0]):
                return  # the window starts among the images: a bigger one finds no further label
            n *= 2

    try:
        if not labels_only:
            scan(result, (config.UKR_WINDOW_MB // 3) << 20)
        scan_tail(labels)
    except BudgetExceeded as exc:
        stop = str(exc)
    out = {
        "split": split,
        "decoder": "three decodings must agree (zstd_seek.decode_window)",
        "images_checked": sum(v is not None for v in result.values()),
        "images_equal": sum(v is True for v in result.values()),
        "images_different": sorted(n for n, v in result.items() if v is False),
        "images_not_reached": sorted(n for n, v in result.items() if v is None),
        "images_skipped_read_from_archive_start": len(skipped),
        "labels_checked": sum(v is not None for v in labels.values()),
        "labels_equal": sum(v is True for v in labels.values()),
        "labels_different": sorted(n for n, v in labels.items() if v is False),
        "labels_not_reached": sorted(n for n, v in labels.items() if v is None),
        "stopped": stop or None,
        "download_bytes_all_runs": budget.used,
    }
    prev_path = root / f"reverify_{split}.json"
    if labels_only and prev_path.exists():  # keep the image results of the earlier full run
        prev = json.loads(prev_path.read_text(encoding="utf-8"))
        out.update({k: v for k, v in prev.items() if k.startswith("images_")})
    prev_path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    log.info("%s reverify: images %d/%d equal (%d skipped), labels %d/%d equal%s", split, out["images_equal"],
             out["images_checked"], out["images_skipped_read_from_archive_start"], out["labels_equal"], out["labels_checked"],
             f"; stopped: {stop}" if stop else "")
    return out


SUBSET_START, SUBSET_END = "<!-- SUBSET:START -->", "<!-- SUBSET:END -->"


def subset_table(root: Path = config.UKR_DIR) -> str:
    """Markdown table of the subset actually on disk, from the manifests."""
    rows = ["| Split | Tiles | Tiles per id bin (bin: tiles) | Ids | Windows read | Stored | Downloaded |",
            "|---|---|---|---|---|---|---|"]
    for split in SPLITS:
        path = root / f"manifest_{split}.json"
        if not path.exists():
            rows.append(f"| {split} | not fetched | | | | | |")
            continue
        m = json.loads(path.read_text(encoding="utf-8"))
        bins = ", ".join(f"{b}: {n}" for b, n in m["tiles_per_bin"].items())
        ids = m["id_bins"]
        rows.append(f"| {split} | {m['n_selected']} of {m['n_candidates']:,} usable | {bins} | "
                    f"{ids['lo']}..{ids['hi']} in {ids['n']} bins | {len(m['windows'])} | "
                    f"{m['stored_bytes'] / 1e9:.2f} GB | {m['download_bytes_this_split'] / 1e9:.2f} GB |")
    log_path = root / DOWNLOAD_LOG
    used = json.loads(log_path.read_text(encoding="utf-8"))["bytes"] if log_path.exists() else 0
    return "\n".join(rows) + (f"\n\nDownloaded by `training.fetch` in all runs: {used / 1e9:.2f} GB of the "
                              f"{config.UKR_MAX_DOWNLOAD_GB:g} GB cap (table written by "
                              "`python -m training.fetch --readme`).")


def update_readme(readme: Path = config.ML_DIR / "README.md", root: Path = config.UKR_DIR) -> None:
    from pipeline.report import _replace_block

    text = readme.read_text(encoding="utf-8")
    readme.write_text(_replace_block(text, SUBSET_START, SUBSET_END, subset_table(root), readme), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--split", choices=SPLITS)
    g.add_argument("--readme", action="store_true", help="write the subset table into ml/README.md")
    g.add_argument("--reverify", choices=SPLITS, help="re-read a fetched split's archive files and compare")
    p.add_argument("--written-after", metavar="YYYY-MM-DD", help="with --reverify: skip files written before this day")
    p.add_argument("--labels-only", action="store_true", help="with --reverify: compare only the labels")
    p.add_argument("--until", metavar="HH:MM", help="stop reading windows after this local time (next occurrence)")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    if args.readme:
        update_readme()
        return 0
    if args.reverify:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
        logging.getLogger("urllib3").setLevel(logging.WARNING)
        from datetime import datetime

        after = datetime.fromisoformat(args.written_after).timestamp() if args.written_after else None
        res = reverify_split(args.reverify, until=_deadline(args.until) if args.until else None, written_after=after,
                             labels_only=args.labels_only)
        if res["images_different"] or res["labels_different"]:
            return 3
        return 4 if res["images_not_reached"] or res["labels_not_reached"] or res["stopped"] else 0
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    for noisy in ("urllib3", "rasterio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    try:
        fetch_split(args.split, until=_deadline(args.until) if args.until else None)
    except PipelineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
