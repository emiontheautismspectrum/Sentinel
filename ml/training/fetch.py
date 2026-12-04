"""Download a stratified subset of the Ukraine forest change dataset.

The dataset (Hugging Face `Moriae/ukraine-forest-change-detection`) is published
as three `tar.zst` archives (train 64.7 GB, val 11.5 GB, test 14.9 GB). A zstd
stream cannot be entered in the middle, and each archive stores all `A` images
first, then all `B` images, then all labels. So the archive is streamed from the
start, decompressed on the fly and only the selected members are written to disk;
everything else is discarded. Nothing but the subset is stored.

Per split:
- train / val: pair 2017-2020. Its "before" image is `<tile>_2017-2020_A.tif`; its
  "after" (2020) image is `<tile>_2020-2024_A.tif`, which is the same 2020 image as
  `<tile>_2017-2020_B.tif` (checked on val tiles, see `verify`). Both are in the
  first half of the archive, so the stream stops early. Labels come from the loose
  files of an earlier upload of the same dataset (`config.UKR_LOOSE_REVISION`).
- test: pair 2017-2020 with its own A, B and label from the archive (full stream).

Usage (from the repository root):
    python -m training.fetch --split val
    python -m training.fetch --split test
    python -m training.fetch --split train
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import logging
import queue
import sys
import tarfile
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import requests
import zstandard

from pipeline import config
from pipeline.errors import PipelineError

log = logging.getLogger("training.fetch")

SPLITS = ("train", "val", "test")


# --------------------------------------------------------------------------- metadata
@dataclass(frozen=True)
class TileRef:
    """One 2017-2020 sample: paths are relative to the dataset root (= archive root)."""

    tile: str  # e.g. UA_FOREST_CHANGE_TRAIN_00000
    split: str
    before: str
    after: str
    label: str
    label_source: str  # "archive" or "loose"
    class_label: str
    change_frac: float


def hf_url(path: str, revision: str = config.UKR_REVISION) -> str:
    return config.UKR_HF_URL.format(revision=revision, path=path)


def _download_small(url: str, dest: Path, session: requests.Session) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(config.UKR_HTTP_RETRIES):
        try:
            r = session.get(url, timeout=(30, 120))
            if r.status_code == 404:
                raise PipelineError(f"not found on Hugging Face: {url}")
            r.raise_for_status()
            tmp = dest.with_suffix(dest.suffix + ".part")
            tmp.write_bytes(r.content)
            tmp.replace(dest)
            return dest
        except requests.RequestException as exc:
            wait = min(60, 2 ** attempt)
            log.warning("download failed (%s), retry in %ss: %s", exc, wait, url)
            time.sleep(wait)
    raise PipelineError(f"download failed after {config.UKR_HTTP_RETRIES} attempts: {url}")


def load_metadata(root: Path, session: requests.Session) -> list[dict]:
    path = root / "metadata.csv"
    if not path.exists():
        _download_small(hf_url("metadata.csv"), path, session)
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def list_loose(path: str, session: requests.Session) -> set[str]:
    """File paths under `path` in the loose-file revision (paginated tree API)."""
    url = config.UKR_HF_TREE_URL.format(revision=config.UKR_LOOSE_REVISION, path=path)
    names: set[str] = set()
    while url:
        r = session.get(url, timeout=(30, 120))
        r.raise_for_status()
        names |= {x["path"] for x in r.json() if x.get("type") == "file"}
        url = r.links.get("next", {}).get("url")
    return names


def tile_id(sample_id: str) -> str:
    return sample_id.rsplit("_", 1)[0]


def candidates(meta: list[dict], split: str, loose_labels: set[str] | None) -> list[TileRef]:
    """All usable 2017-2020 samples of a split (see module docstring)."""
    by_id = {m["sample_id"]: m for m in meta}
    p1, p2 = config.UKR_PERIOD, config.UKR_SECOND_PERIOD
    out = []
    for m in meta:
        if m["split"] != split or not m["sample_id"].endswith("_" + p1):
            continue
        t = tile_id(m["sample_id"])
        if split == "test":
            out.append(TileRef(t, split, m["a_path"], m["b_path"], m["label_path"], "archive",
                               m["class_label"], float(m["change_frac"])))
            continue
        second = by_id.get(f"{t}_{p2}")
        # The 2020 image is shared only if the metadata says so (identical mean NDVI
        # and NBR of the 2020 image); the bitwise check is in `verify`.
        if second is None or second["NDVI_start"] != m["NDVI_end"] or second["NBR_start"] != m["NBR_end"]:
            continue
        if loose_labels is not None and m["label_path"] not in loose_labels:
            continue
        out.append(TileRef(t, split, m["a_path"], second["a_path"], m["label_path"], "loose",
                           m["class_label"], float(m["change_frac"])))
    return sorted(out, key=lambda r: r.tile)


def _largest_remainder(sizes: dict, total: int) -> dict:
    n = sum(sizes.values())
    if total >= n:
        return dict(sizes)
    exact = {k: total * v / n for k, v in sizes.items()}
    alloc = {k: int(np.floor(x)) for k, x in exact.items()}
    left = total - sum(alloc.values())
    for k in sorted(exact, key=lambda k: (-(exact[k] - alloc[k]), str(k)))[:left]:
        alloc[k] += 1
    return alloc


def select(cands: list[TileRef], split: str, n: int, seed: int = config.RANDOM_SEED) -> list[TileRef]:
    """Train: stratified by change class x tile-id bin (proportional allocation).
    Val/test: simple random sample, so the natural class balance is kept."""
    rng = np.random.default_rng(seed)
    if split != "train":
        if n >= len(cands):
            return list(cands)
        idx = rng.choice(len(cands), size=n, replace=False)
        return sorted((cands[i] for i in idx), key=lambda r: r.tile)
    order = {r.tile: i for i, r in enumerate(cands)}  # cands are sorted by tile id
    bins = config.UKR_TRAIN_ID_BINS
    strata: dict[tuple, list[TileRef]] = {}
    for r in cands:
        strata.setdefault((r.class_label, order[r.tile] * bins // len(cands)), []).append(r)
    alloc = _largest_remainder({k: len(v) for k, v in strata.items()}, n)
    chosen = []
    for k in sorted(strata, key=str):
        members = strata[k]
        idx = rng.choice(len(members), size=alloc[k], replace=False)
        chosen.extend(members[i] for i in idx)
    return sorted(chosen, key=lambda r: r.tile)


# --------------------------------------------------------------------------- streaming
class PrefetchingHTTPReader(io.RawIOBase):
    """Sequential reader over an HTTP file, fetched as parallel range requests.

    Chunks are fetched by worker threads a few chunks ahead and handed out in
    order. Every chunk is retried on its own, so a dropped connection costs one
    chunk, not the whole stream.
    """

    def __init__(self, url: str, chunk_bytes: int, workers: int, retries: int):
        self.url = url
        self.chunk = chunk_bytes
        self.retries = retries
        self._local = threading.local()
        r = requests.head(url, allow_redirects=True, timeout=(30, 120))
        r.raise_for_status()
        self.size = int(r.headers["content-length"])
        self._final_url = r.url
        self._lock = threading.Lock()
        self._next_chunk = 0
        self._results: dict[int, bytes] = {}
        self._cond = threading.Condition()
        self._stop = False
        self._error: Exception | None = None
        self._ahead = workers * 2
        self._want = 0  # chunk index the consumer waits for
        self._buf = memoryview(b"")
        self.pos = 0
        self._threads = [threading.Thread(target=self._work, daemon=True) for _ in range(workers)]
        for t in self._threads:
            t.start()

    def readable(self) -> bool:
        return True

    def _fetch(self, k: int) -> bytes:
        start = k * self.chunk
        end = min(self.size, start + self.chunk) - 1
        for attempt in range(self.retries):
            try:
                if not hasattr(self._local, "session"):
                    self._local.session = requests.Session()
                r = self._local.session.get(self._final_url, headers={"Range": f"bytes={start}-{end}"}, timeout=(30, 120))
                if r.status_code in (401, 403, 410):  # signed CDN url expired: resolve again
                    h = requests.head(self.url, allow_redirects=True, timeout=(30, 120))
                    self._final_url = h.url
                    raise requests.HTTPError(f"HTTP {r.status_code}, url refreshed")
                r.raise_for_status()
                if r.status_code != 206 or len(r.content) != end - start + 1:
                    raise requests.HTTPError(f"bad range reply {r.status_code}, {len(r.content)} bytes")
                return r.content
            except requests.RequestException as exc:
                wait = min(60, 2 ** attempt)
                log.warning("chunk %d failed (%s), retry in %ss", k, exc, wait)
                time.sleep(wait)
        raise PipelineError(f"chunk {k} of {self.url} failed {self.retries} times")

    def _work(self) -> None:
        nchunks = -(-self.size // self.chunk)
        while True:
            with self._cond:
                while not self._stop and self._next_chunk < nchunks and self._next_chunk >= self._want + self._ahead:
                    self._cond.wait()
                if self._stop or self._next_chunk >= nchunks:
                    return
                k = self._next_chunk
                self._next_chunk += 1
            try:
                data = self._fetch(k)
            except Exception as exc:  # handed to the consumer
                with self._cond:
                    self._error = exc
                    self._cond.notify_all()
                return
            with self._cond:
                self._results[k] = data
                self._cond.notify_all()

    def readinto(self, b) -> int:
        if not self._buf:
            if self.pos >= self.size:
                return 0
            with self._cond:
                while self._want not in self._results:
                    if self._error:
                        raise self._error
                    self._cond.wait()
                data = self._results.pop(self._want)
                self._want += 1
                self._cond.notify_all()
            self._buf = memoryview(data)
        n = min(len(b), len(self._buf))
        b[:n] = self._buf[:n]
        self._buf = self._buf[n:]
        self.pos += n
        return n

    def close(self) -> None:
        with self._cond:
            self._stop = True
            self._cond.notify_all()
        super().close()


def stream_members(split: str, wanted: set[str], dest_root: Path, workers: int = config.UKR_STREAM_WORKERS) -> dict:
    """Stream the split's archive and write every member in `wanted` under dest_root.
    Stops as soon as all wanted members are written. Returns stream statistics."""
    url = hf_url(config.UKR_ARCHIVES[split])
    todo = {w for w in wanted if not (dest_root / w).exists()}
    stats = {"archive": config.UKR_ARCHIVES[split], "wanted": len(wanted), "already_present": len(wanted) - len(todo)}
    if not todo:
        stats.update(bytes_streamed=0, complete=True)
        return stats
    raw = PrefetchingHTTPReader(url, config.UKR_STREAM_CHUNK_MB << 20, workers, config.UKR_HTTP_RETRIES)
    stats["archive_bytes"] = raw.size
    t0 = time.time()
    last_report = 0
    reader = zstandard.ZstdDecompressor().stream_reader(io.BufferedReader(raw, 1 << 20))
    try:
        with tarfile.open(fileobj=reader, mode="r|") as tf:
            for member in tf:
                if raw.pos - last_report > 500e6:
                    last_report = raw.pos
                    rate = raw.pos / max(1e-9, time.time() - t0) / 1e6
                    log.info("%s: %.1f / %.1f GB streamed (%.1f MB/s), at %s, %d files to go",
                             split, raw.pos / 1e9, raw.size / 1e9, rate, member.name, len(todo))
                if member.name not in todo or not member.isfile():
                    continue
                data = tf.extractfile(member).read()
                out = dest_root / member.name
                out.parent.mkdir(parents=True, exist_ok=True)
                tmp = out.with_suffix(out.suffix + ".part")
                tmp.write_bytes(data)
                tmp.replace(out)
                todo.discard(member.name)
                if not todo:
                    break
    finally:
        raw.close()
    stats.update(bytes_streamed=raw.pos, seconds=round(time.time() - t0), complete=not todo,
                 missing=sorted(todo))
    if todo:
        raise PipelineError(f"{len(todo)} wanted files are not in {url}, e.g. {sorted(todo)[:3]}")
    return stats


# --------------------------------------------------------------------------- checks
def _read(path: Path) -> np.ndarray:
    import rasterio

    with rasterio.open(path) as src:
        return src.read()


def verify_shared_2020(root: Path, split: str, tiles: list[str]) -> list[dict]:
    """B(2017-2020) must equal A(2020-2024) for the same tile, pixel for pixel."""
    out = []
    for t in tiles:
        b = root / split / "B" / f"{t}_{config.UKR_PERIOD}_B.tif"
        a = root / split / "A" / f"{t}_{config.UKR_SECOND_PERIOD}_A.tif"
        same = bool(np.array_equal(_read(b), _read(a), equal_nan=True))
        out.append({"tile": t, "b_2017_2020_equals_a_2020_2024": same})
    return out


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --------------------------------------------------------------------------- main
def fetch_split(split: str, root: Path = config.UKR_DIR, workers: int = config.UKR_STREAM_WORKERS) -> dict:
    session = requests.Session()
    meta = load_metadata(root, session)
    loose = None
    if split in ("train", "val"):
        loose = list_loose(f"{split}/label", session)
    cands = candidates(meta, split, loose)
    chosen = select(cands, split, config.UKR_MAX_TILES[split])
    est_gb = len(chosen) * 2 * 2.5e6 / 1e9
    if est_gb > config.UKR_MAX_STORED_GB:
        raise PipelineError(f"subset would store about {est_gb:.1f} GB > {config.UKR_MAX_STORED_GB} GB")
    log.info("%s: %d candidate tiles, %d selected (about %.1f GB to store)", split, len(cands), len(chosen), est_gb)

    wanted = {r.before for r in chosen} | {r.after for r in chosen}
    verify_tiles: list[str] = []
    if split == "test":
        wanted |= {r.label for r in chosen}
    if split == "val":
        all_ids = sorted({r.tile for r in cands})
        verify_tiles = all_ids[: config.UKR_VERIFY_B_TILES]
        wanted |= {f"{split}/B/{t}_{config.UKR_PERIOD}_B.tif" for t in verify_tiles}
        wanted |= {f"{split}/A/{t}_{config.UKR_SECOND_PERIOD}_A.tif" for t in verify_tiles}
    stats = stream_members(split, wanted, root, workers)

    for r in chosen:
        if r.label_source == "loose" and not (root / r.label).exists():
            _download_small(hf_url(r.label, config.UKR_LOOSE_REVISION), root / r.label, session)

    checks: dict = {}
    if verify_tiles:
        checks["shared_2020_image"] = verify_shared_2020(root, split, verify_tiles)
        if not all(c["b_2017_2020_equals_a_2020_2024"] for c in checks["shared_2020_image"]):
            raise PipelineError("B(2017-2020) differs from A(2020-2024): the 2020 image is not shared")
    if split == "test":
        # The loose labels of the earlier upload must equal the released ones,
        # otherwise the loose train/val labels could not be trusted.
        cmp = []
        for r in chosen[:20]:
            loose_path = root / "_loose_check" / r.label
            _download_small(hf_url(r.label, config.UKR_LOOSE_REVISION), loose_path, session)
            cmp.append({"tile": r.tile, "equal": bool(np.array_equal(_read(loose_path), _read(root / r.label)))})
        checks["loose_labels_equal_archive"] = cmp
        if not all(c["equal"] for c in cmp):
            raise PipelineError("loose labels differ from the archive labels")

    manifest = {
        "dataset": config.UKR_REPO,
        "revision": config.UKR_REVISION,
        "loose_label_revision": config.UKR_LOOSE_REVISION if split != "test" else None,
        "split": split,
        "pair": config.UKR_PERIOD,
        "selection": "stratified: change class x tile-id bin" if split == "train" else "simple random",
        "seed": config.RANDOM_SEED,
        "n_candidates": len(cands),
        "n_selected": len(chosen),
        "stream": stats,
        "checks": checks,
        "tiles": [dict(asdict(r), sha256={k: sha256(root / getattr(r, k)) for k in ("before", "after", "label")})
                  for r in chosen],
    }
    out = root / f"manifest_{split}.json"
    out.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    log.info("%s: done, manifest %s", split, out)
    return manifest


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--split", choices=SPLITS, required=True)
    p.add_argument("--workers", type=int, default=config.UKR_STREAM_WORKERS, help="parallel HTTP range requests")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    try:
        fetch_split(args.split, workers=args.workers)
    except PipelineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
