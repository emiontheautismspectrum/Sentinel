"""Strict, boundary-tolerant and object-level agreement of two loss masks.

All functions take boolean masks on one grid and an evaluation domain (pixels
the model could decide on: forest before, valid data). Only pixels inside the
domain count, for both the prediction and the reference.

- strict: per-pixel confusion matrix, precision, recall, F1, IoU;
- tolerant (tolerance `tol_m`, fixed in config, never tuned):
    precision = share of predicted loss pixels with a reference loss pixel within tol_m,
    recall    = share of reference loss pixels with a predicted loss pixel within tol_m,
    F1 from the two;
- object: reference patches (connected components) hit by a prediction within
  tol_m, and predicted patches with no reference pixel within tol_m.

Distances are between pixel centres; `pixel_m` is the ground size of a pixel
(10 m on the pipeline grid, smaller on the Ukraine tiles, which are 10 m in Web
Mercator units).
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage

from . import config
from .validation import confusion, scores


def _ratio(num: float, den: float) -> float | None:
    return round(float(num) / float(den), 4) if den else None


def _f1(p: float | None, r: float | None) -> float | None:
    # As the strict F1 = 2TP / (2TP + FP + FN): undefined only when there is neither a
    # prediction nor a reference; with only one of them nothing can match, so F1 = 0.
    if p is None and r is None:
        return None
    if p is None or r is None:
        return 0.0
    return round(2 * p * r / (p + r), 4) if (p + r) > 0 else 0.0


def distance_to(mask: np.ndarray, pixel_m: float) -> np.ndarray:
    """Distance in metres from every pixel to the nearest True pixel of mask (inf if none)."""
    if not mask.any():
        return np.full(mask.shape, np.inf)
    return ndimage.distance_transform_edt(~mask, sampling=pixel_m)


def _structure(connectivity: int) -> np.ndarray:
    return ndimage.generate_binary_structure(2, 1 if connectivity == 4 else 2)


def strict(pred: np.ndarray, ref: np.ndarray, domain: np.ndarray) -> dict:
    cm = confusion(pred, ref, domain)
    return {"confusion_matrix": cm, **scores(cm)}


def tolerant(pred: np.ndarray, ref: np.ndarray, domain: np.ndarray, pixel_m: float,
             tol_m: float = config.TOLERANCE_M) -> dict:
    p, r = pred & domain, ref & domain
    near_ref = distance_to(r, pixel_m) <= tol_m + 1e-6
    near_pred = distance_to(p, pixel_m) <= tol_m + 1e-6
    return _tolerant_from_counts(tol_m, int(np.count_nonzero(p & near_ref)), int(p.sum()),
                                 int(np.count_nonzero(r & near_pred)), int(r.sum()))


def _tolerant_from_counts(tol_m: float, pred_matched: int, n_p: int, ref_matched: int, n_r: int) -> dict:
    prec, rec = _ratio(pred_matched, n_p), _ratio(ref_matched, n_r)
    return {"tolerance_m": tol_m, "precision": prec, "recall": rec, "f1": _f1(prec, rec),
            "pred_pixels": n_p, "pred_matched": pred_matched, "ref_pixels": n_r, "ref_matched": ref_matched}


def objects(pred: np.ndarray, ref: np.ndarray, domain: np.ndarray, pixel_m: float,
            tol_m: float = config.TOLERANCE_M, connectivity: int = config.PATCH_CONNECTIVITY) -> dict:
    p, r = pred & domain, ref & domain
    st = _structure(connectivity)
    ref_lab, n_ref = ndimage.label(r, structure=st)
    pred_lab, n_pred = ndimage.label(p, structure=st)
    near_pred = distance_to(p, pixel_m) <= tol_m + 1e-6
    near_ref = distance_to(r, pixel_m) <= tol_m + 1e-6
    hit = np.unique(ref_lab[near_pred & r])
    hit = hit[hit > 0]
    pred_ok = np.unique(pred_lab[near_ref & p])
    pred_ok = pred_ok[pred_ok > 0]
    return {
        "ref_patches": int(n_ref),
        "ref_patches_hit": int(hit.size),
        "hit_rate": _ratio(hit.size, n_ref),
        "pred_patches": int(n_pred),
        "pred_patches_without_ref": int(n_pred - pred_ok.size),
    }


def all_metrics(pred: np.ndarray, ref: np.ndarray, domain: np.ndarray, pixel_m: float,
                tol_m: float = config.TOLERANCE_M) -> dict:
    pred, ref, domain = pred.astype(bool), ref.astype(bool), domain.astype(bool)
    return {
        "strict": strict(pred, ref, domain),
        "tolerant": tolerant(pred, ref, domain, pixel_m, tol_m),
        "objects": objects(pred, ref, domain, pixel_m, tol_m),
    }


def sum_counts(parts: list[dict]) -> dict:
    """Pool per-tile results of `all_metrics` into one result (counts are summed,
    ratios recomputed from the sums), e.g. over all test tiles of a split."""
    cm = {k: sum(p["strict"]["confusion_matrix"][k] for p in parts) for k in ("tp", "fp", "fn", "tn")}
    t = {k: sum(p["tolerant"][k] for p in parts) for k in ("pred_matched", "pred_pixels", "ref_matched", "ref_pixels")}
    tol_m = parts[0]["tolerant"]["tolerance_m"] if parts else config.TOLERANCE_M
    o = {k: sum(p["objects"][k] for p in parts)
         for k in ("ref_patches", "ref_patches_hit", "pred_patches", "pred_patches_without_ref")}
    o["hit_rate"] = _ratio(o["ref_patches_hit"], o["ref_patches"])
    return {
        "strict": {"confusion_matrix": cm, **scores(cm)},
        "tolerant": _tolerant_from_counts(tol_m, t["pred_matched"], t["pred_pixels"], t["ref_matched"], t["ref_pixels"]),
        "objects": o,
    }
