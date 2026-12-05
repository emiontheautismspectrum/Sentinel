"""Fetch Hansen for every downloaded tile of a split and check the label definition.

    python -m training.prepare --split train

Fills the Hansen cache (Earth Engine, parallel) so sampling and evaluation run
offline, then compares the dataset labels with Hansen loss-year windows and
writes data/training/label_check_<split>.json.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys

from pipeline import config

from . import ukraine


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--split", choices=("train", "val", "test"), required=True)
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    for noisy in ("googleapiclient", "urllib3", "rasterio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    n = ukraine.prefetch_hansen(args.split)
    res = ukraine.label_window_check(args.split)
    config.TRAINING_DIR.mkdir(parents=True, exist_ok=True)
    (config.TRAINING_DIR / f"label_check_{args.split}.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(f"{args.split}: Hansen ready for {n} tiles; best label window {res['best_window']} "
          f"(IoU {res['hansen_window_iou'][res['best_window']]}), {res['share_in_forest_mask']} of label pixels "
          "inside the forest mask")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
