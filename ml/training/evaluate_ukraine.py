"""Level 3: both models on the Ukraine dataset's own test split.

    python -m training.evaluate_ukraine

Every downloaded test tile (pair 2017-2020) is predicted whole:
- threshold_v1: dNDVI <= config.DNDVI_THRESHOLD;
- rf: P(loss) >= the threshold saved with the model (chosen on val).
Both are restricted to the same domain (Hansen forest before 2017 and all
features finite) and get the pipeline's minimum patch filter (config.MIN_PATCH_HA
on the ground, 4-connectivity), then are compared with the dataset label by
`pipeline.metrics` (strict, tolerant, objects). Counts are pooled over tiles.

Writes data/training/eval_l3.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage

from pipeline import config
from pipeline.errors import PipelineError
from pipeline.features import FEATURE_NAMES, build_features, valid_rows
from pipeline.metrics import all_metrics, sum_counts
from pipeline.models.rf import load_model, model_sha256, predict_proba

from . import leakage, ukraine

log = logging.getLogger("training.evaluate_ukraine")
DNDVI = FEATURE_NAMES.index("dNDVI")


def min_area_filter(mask: np.ndarray, pixel_m: float, min_ha: float = config.MIN_PATCH_HA,
                    connectivity: int = config.PATCH_CONNECTIVITY) -> np.ndarray:
    """Drop connected patches smaller than min_ha (ground area)."""
    st = ndimage.generate_binary_structure(2, 1 if connectivity == 4 else 2)
    lab, n = ndimage.label(mask, structure=st)
    if n == 0:
        return mask.copy()
    sizes = np.bincount(lab.ravel())
    keep = sizes * pixel_m ** 2 / 1e4 >= min_ha
    keep[0] = False
    return keep[lab]


def predict_tile(t: ukraine.Tile, rf, rf_threshold: float) -> dict:
    x = build_features(t.before, t.after)
    domain = t.forest & valid_rows(x)
    raw = {"threshold": np.zeros(domain.shape, bool), "rf": np.zeros(domain.shape, bool)}
    raw["threshold"][domain] = x[domain][:, DNDVI] <= config.DNDVI_THRESHOLD
    if domain.any():
        raw["rf"][domain] = predict_proba(rf, x[domain]) >= rf_threshold
    return {"domain": domain, "raw": raw}


def evaluate(root: Path = config.UKR_DIR, out_dir: Path = config.TRAINING_DIR, version: str = config.RF_VERSION) -> dict:
    test = ukraine.manifest("test", root)
    refs = test["tiles"]
    leakage.assert_split_clean("test", refs, root)
    train_refs = ukraine.manifest("train", root)["tiles"] + ukraine.manifest("val", root)["tiles"]
    leakage.assert_disjoint(train_refs, refs, root)
    model = load_model(version)
    # The model must have been trained on the tiles checked above, not on an older manifest.
    for split in ("train", "val"):
        now = hashlib.sha256((root / f"manifest_{split}.json").read_bytes()).hexdigest()
        if model.meta["data"][split]["tile_manifest_sha256"] != now:
            raise leakage.LeakageError(f"{model.version} was trained from another manifest_{split}.json than the one "
                                       "on disk; re-run sample and train before evaluating")
    parts = {m: {"filtered": [], "raw": []} for m in ("threshold", "rf")}
    n_domain = n_pos = 0
    for i, r in enumerate(refs, 1):
        t = ukraine.load_tile(r, root)
        pr = predict_tile(t, model.estimator, model.threshold)
        dom = pr["domain"]
        n_domain += int(dom.sum())
        n_pos += int((t.label & dom).sum())
        for m, raw in pr["raw"].items():
            parts[m]["raw"].append(all_metrics(raw, t.label, dom, t.pixel_m))
            parts[m]["filtered"].append(all_metrics(min_area_filter(raw, t.pixel_m), t.label, dom, t.pixel_m))
        if i % 50 == 0:
            log.info("%d / %d test tiles", i, len(refs))
    out = {
        "level": "L3 Ukraine test split",
        "dataset": test["dataset"],
        "revision": test["revision"],
        "pair": test["pair"],
        "tiles": len(refs),
        "tile_manifest_sha256": hashlib.sha256((root / "manifest_test.json").read_bytes()).hexdigest(),
        "domain": f"Hansen treecover2000 >= {config.UKR_FOREST_TREECOVER_MIN}% with no loss before "
                  f"{ukraine.PAIR_FIRST_YEAR}, all features finite",
        "domain_pixels": n_domain,
        "label_pixels_in_domain": n_pos,
        "min_patch_ha": config.MIN_PATCH_HA,
        "tolerance_m": config.TOLERANCE_M,
        "models": {
            "threshold_v1": {"params": {"dndvi_threshold": config.DNDVI_THRESHOLD},
                             **{k: sum_counts(v) for k, v in parts["threshold"].items()}},
            model.version: {"params": {"probability_threshold": model.threshold},
                            **{k: sum_counts(v) for k, v in parts["rf"].items()}},
        },
        "model_train_tile_manifest_sha256": model.meta["data"]["train"]["tile_manifest_sha256"],
        "model_sha256": model_sha256(model.path),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "eval_l3.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    for name, res in out["models"].items():
        s, tol, o = res["filtered"]["strict"], res["filtered"]["tolerant"], res["filtered"]["objects"]
        log.info("%-12s strict P %s R %s F1 %s IoU %s | tolerant P %s R %s F1 %s | hit rate %s",
                 name, s["precision"], s["recall"], s["f1"], s["iou"], tol["precision"], tol["recall"], tol["f1"],
                 o["hit_rate"])
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Level 3: evaluate both models on the Ukraine test tiles.")
    p.add_argument("--version", default=config.RF_VERSION)
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    try:
        evaluate(version=args.version)
    except PipelineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
