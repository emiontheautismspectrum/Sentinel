"""Check that dataset tiles and our CDSE composites share one reflectance scale.

    python -m training.scaling_check

Compares the 5th percentile, median and 95th percentile of all six bands and of
NDVI (recomputed from the bands for both sources) on forest pixels:
- Ukraine: the "before" (2017) image of every downloaded val tile, inside the
  Hansen forest-before mask;
- CDSE: the "before" composite of stage 1 runs (data/results/<run>/), inside
  the WorldCover forest mask.
Also measures how far the dataset's own index channels (7-9) are from indices
recomputed from its bands (the reason they are not used).

A gross scale mismatch would show as a factor (x 10000 for DN, x 100 for percent)
or an offset of about 0.1 in the dark visible bands (BOA_ADD_OFFSET). The check
cannot see a smaller factor: forest in different regions and seasons already
differs by up to about 3x between the medians of one band. Writes
data/training/scaling_check.json.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import rasterio

from pipeline import config
from pipeline.processing.indices import normalized_difference

from . import ukraine

CDSE_RUNS = ("uz_test_zaamin", "uz_control_ugam", "uz_demo_namangan")
STATS = config.S2_SPECTRAL_BANDS + ("NDVI",)


def _stats(values: dict[str, np.ndarray]) -> dict:
    out = {}
    for k, v in values.items():
        v = v[np.isfinite(v)]
        p5, p50, p95 = np.percentile(v, [5, 50, 95]) if v.size else (np.nan,) * 3
        out[k] = {"p5": round(float(p5), 4), "median": round(float(p50), 4), "p95": round(float(p95), 4),
                  "pixels": int(v.size)}
    return out


def dataset_values(split: str = "val", root: Path = config.UKR_DIR) -> tuple[dict, dict]:
    vals = {k: [] for k in STATS}
    idx_diff = {"NDVI": 0.0, "NBR": 0.0, "NDMI": 0.0}
    idx_med = {k: [] for k in idx_diff}
    for ref in ukraine.manifest(split, root)["tiles"]:
        t = ukraine.load_tile(ref, root)
        m = t.forest
        b = t.before
        for k in config.S2_SPECTRAL_BANDS:
            vals[k].append(b[k][m])
        vals["NDVI"].append(normalized_difference(b["B08"], b["B04"])[m])
        with rasterio.open(root / ref["before"]) as src:
            own = src.read([7, 8, 9])
        mine = {"NDVI": normalized_difference(b["B08"], b["B04"]), "NBR": normalized_difference(b["B08"], b["B12"]),
                "NDMI": normalized_difference(b["B08"], b["B11"])}
        for i, k in enumerate(idx_diff):
            d = np.abs(own[i] - mine[k])
            d = d[np.isfinite(d)]
            if d.size:
                idx_diff[k] = max(idx_diff[k], float(d.max()))
                idx_med[k].append(d[::16])
    idx = {k: {"max_abs_diff": round(idx_diff[k], 4),
               "median_abs_diff": round(float(np.median(np.concatenate(idx_med[k]))), 5) if idx_med[k] else None}
           for k in idx_diff}
    return _stats({k: np.concatenate(v) for k, v in vals.items()}), idx


def find_run(aoi: str, results: Path = config.RESULTS_DIR) -> Path | None:
    """Latest CDSE run of an AOI (by result.json, not by folder name)."""
    found = []
    for d in results.iterdir() if results.exists() else []:
        rj = d / "result.json"
        if not rj.exists() or not (d / "composite_before.tif").exists():
            continue
        r = json.loads(rj.read_text(encoding="utf-8"))
        if r.get("aoi_id") == aoi and r.get("model", {}).get("params", {}).get("source") == "copernicus":
            found.append((rj.stat().st_mtime, d))
    return max(found)[1] if found else None


def cdse_values(aoi: str, results: Path = config.RESULTS_DIR) -> dict | None:
    d = find_run(aoi, results)
    if d is None:
        return None
    with rasterio.open(d / "composite_before.tif") as src:
        names = list(src.descriptions)
        bands = {n: src.read(i + 1) for i, n in enumerate(names)}
    with rasterio.open(d / "forest_before.tif") as src:
        m = src.read(1).astype(bool)
    period = json.loads((d / "result.json").read_text(encoding="utf-8"))["period_before"]
    vals = {k: bands[k][m] for k in config.S2_SPECTRAL_BANDS}
    vals["NDVI"] = normalized_difference(bands["B08"], bands["B04"])[m]
    return {"run": d.name, "period_before": period, **_stats(vals)}


def median_ratios(ds: dict, cdse: dict) -> dict:
    """CDSE median / dataset median, per run and band (6 significant digits, so a DN-scale
    mismatch of x10000 does not round to 0)."""
    return {run: {k: float(f"{c[k]['median'] / ds[k]['median']:.6g}") if ds[k]["median"] else None
                  for k in config.S2_SPECTRAL_BANDS} for run, c in cdse.items()}


def verdict(ds: dict, cdse: dict) -> str:
    """No gross scaling error if every band's median ratio is within 1/3..3 (a DN or percent
    mismatch is x100 or more) and the dark visible bands' medians differ by less than the
    0.1 BOA offset. A smaller scaling error would pass: this is all the check can show."""
    if not cdse:
        return "not checked (no CDSE composite found)"
    ok = True
    for run, ratios in median_ratios(ds, cdse).items():
        ok &= all(r is not None and 1 / 3 <= r <= 3 for r in ratios.values())
        ok &= all(abs(cdse[run][k]["median"] - ds[k]["median"]) < 0.1 for k in config.OFFSET_DETECT_BANDS)
    return "no gross scaling error" if ok else "scale mismatch suspected"


def run(out_dir: Path = config.TRAINING_DIR) -> dict:
    ds, idx = dataset_values()
    cdse = {r: v for r in CDSE_RUNS if (v := cdse_values(r)) is not None}
    res = {"dataset": {"source": f"{config.UKR_REPO} val split, 'before' (2017) image, Hansen forest mask", **ds},
           "cdse": cdse, "median_ratio_cdse_to_dataset": median_ratios(ds, cdse),
           "dataset_index_channels_vs_recomputed": idx, "verdict": verdict(ds, cdse)}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "scaling_check.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    return res


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(description="Compare reflectance scaling of dataset tiles and CDSE composites.").parse_args(argv)
    res = run()
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
