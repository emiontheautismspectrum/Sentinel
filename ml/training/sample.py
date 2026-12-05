"""Sample training and validation pixels from the Ukraine tiles into parquet.

- domain of a tile: forest before (Hansen, see `training.ukraine`) and every
  feature finite;
- train: all positive (label) pixels of the domain plus
  config.SAMPLE_NEG_PER_POS negatives per positive, drawn without replacement
  from the negative pixels of all train tiles together (each tile in proportion
  to its negatives: multivariate hypergeometric);
- val: a uniform share config.SAMPLE_VAL_FRACTION of each tile's domain pixels,
  so the natural class balance is kept;
- test is never sampled: it is evaluated tile by tile (`training.evaluate_ukraine`).

Seeds are fixed. Output: data/training/pixels_<split>.parquet and
pixels_<split>.json (manifest).

    python -m training.sample --split train
    python -m training.sample --split val
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline import config
from pipeline.errors import PipelineError
from pipeline.features import FEATURE_NAMES, FEATURE_SET, build_features, valid_rows

from . import leakage, ukraine

log = logging.getLogger("training.sample")
SAMPLED_SPLITS = ("train", "val")


def _tile_pixels(t: ukraine.Tile) -> tuple[np.ndarray, np.ndarray]:
    x = build_features(t.before, t.after)
    dom = t.forest & valid_rows(x)
    return x[dom], t.label[dom]


def sample_split(split: str, root: Path = config.UKR_DIR, out_dir: Path = config.TRAINING_DIR,
                 seed: int = config.RANDOM_SEED, neg_per_pos: int = config.SAMPLE_NEG_PER_POS,
                 val_fraction: float = config.SAMPLE_VAL_FRACTION) -> dict:
    if split not in SAMPLED_SPLITS:
        raise PipelineError(f"only {SAMPLED_SPLITS} are sampled; test is evaluated on whole tiles")
    man = ukraine.manifest(split, root)
    refs = man["tiles"]
    leakage.assert_split_clean(split, refs, root)
    rng = np.random.default_rng(seed)

    rows, labels, tile_ids = [], [], []
    if split == "train":
        # Two passes, so only one tile's features are in memory at a time.
        pos_counts, neg_counts = [], []
        for r in refs:
            _, y = _tile_pixels(ukraine.load_tile(r, root))
            pos_counts.append(int(y.sum()))
            neg_counts.append(int((~y).sum()))
        n_pos = sum(pos_counts)
        n_neg_want = min(sum(neg_counts), neg_per_pos * n_pos)
        neg_take = rng.multivariate_hypergeometric(np.array(neg_counts, dtype=np.int64), n_neg_want)
        for r, k in zip(refs, neg_take):
            x, y = _tile_pixels(ukraine.load_tile(r, root))
            pick = np.concatenate([np.flatnonzero(y), rng.choice(np.flatnonzero(~y), size=int(k), replace=False)])
            rows.append(x[pick])
            labels.append(y[pick])
            tile_ids += [r["tile"]] * len(pick)
    else:
        for r in refs:
            x, y = _tile_pixels(ukraine.load_tile(r, root))
            k = int(round(val_fraction * len(y)))
            pick = np.sort(rng.choice(len(y), size=k, replace=False))
            rows.append(x[pick])
            labels.append(y[pick])
            tile_ids += [r["tile"]] * k

    x_all = np.concatenate(rows) if rows else np.empty((0, len(FEATURE_NAMES)), np.float32)
    y_all = np.concatenate(labels) if labels else np.empty(0, bool)
    df = pd.DataFrame(x_all, columns=FEATURE_NAMES)
    df["label"] = y_all.astype(np.uint8)
    df["tile"] = pd.Categorical(tile_ids)
    out_dir.mkdir(parents=True, exist_ok=True)
    pq = out_dir / f"pixels_{split}.parquet"
    df.to_parquet(pq, index=False)

    man_path = root / f"manifest_{split}.json"
    info = {
        "split": split,
        "dataset": man["dataset"],
        "revision": man["revision"],
        "pair": man["pair"],
        "tile_manifest": man_path.name,
        "tile_manifest_sha256": hashlib.sha256(man_path.read_bytes()).hexdigest(),
        "tiles": len(refs),
        "feature_set": FEATURE_SET,
        "features": FEATURE_NAMES,
        "domain": f"Hansen treecover2000 >= {config.UKR_FOREST_TREECOVER_MIN}% with no loss before "
                  f"{ukraine.PAIR_FIRST_YEAR}, all features finite",
        "rule": (f"all positives + {neg_per_pos} negatives per positive (multivariate hypergeometric over tiles)"
                 if split == "train" else f"uniform {val_fraction:.0%} of domain pixels per tile (natural balance)"),
        "seed": seed,
        "pixels": int(len(df)),
        "positives": int(df["label"].sum()),
        "negatives": int(len(df) - df["label"].sum()),
        "parquet": pq.name,
    }
    (out_dir / f"pixels_{split}.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    log.info("%s: %d pixels (%d positive) from %d tiles -> %s", split, info["pixels"], info["positives"], len(refs), pq)
    return info


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Sample pixels from the Ukraine tiles.")
    p.add_argument("--split", choices=SAMPLED_SPLITS, required=True)
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    try:
        sample_split(args.split)
    except PipelineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
