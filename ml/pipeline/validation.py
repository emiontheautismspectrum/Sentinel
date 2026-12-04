"""Pixel-level agreement between the predicted loss mask and Hansen GFC loss.

Evaluation domain: pixels inside the AOI, inside the WorldCover forest-before mask,
with a valid NDVI in both periods (pixels the model could decide on). Cloud gaps are
excluded and reported separately instead of being counted as "no loss".
"""

from __future__ import annotations

import numpy as np

from .aoi import Grid
from .postprocess.area import mask_area_ha


def confusion(pred: np.ndarray, label: np.ndarray, domain: np.ndarray) -> dict[str, int]:
    p, y = pred[domain].astype(bool), label[domain].astype(bool)
    return {
        "tp": int(np.count_nonzero(p & y)),
        "fp": int(np.count_nonzero(p & ~y)),
        "fn": int(np.count_nonzero(~p & y)),
        "tn": int(np.count_nonzero(~p & ~y)),
    }


def _ratio(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def scores(cm: dict[str, int]) -> dict[str, float | None]:
    """Precision, recall, F1, IoU of the positive (loss) class; None when undefined."""
    tp, fp, fn = cm["tp"], cm["fp"], cm["fn"]
    return {
        "precision": _ratio(tp, tp + fp),
        "recall": _ratio(tp, tp + fn),
        "f1": _ratio(2 * tp, 2 * tp + fp + fn),
        "iou": _ratio(tp, tp + fp + fn),
    }


def evaluate(
    pred: np.ndarray,
    pred_raw: np.ndarray,
    label: np.ndarray,
    forest: np.ndarray,
    aoi_mask: np.ndarray,
    decidable: np.ndarray,
    grid: Grid,
    labels_available: bool = True,
    decidable_description: str = "NDVI valid in both periods",
) -> dict:
    """Metrics for the final mask (after the minimum-area filter) and the raw mask.

    With labels_available=False (label window entirely beyond the Hansen version)
    nothing is compared: the confusion matrix, scores and Hansen areas are None.
    """
    domain = decidable & forest & aoi_mask
    forest_aoi = forest & aoi_mask
    domain_info = {
        "description": f"AOI & WorldCover tree cover & {decidable_description}",
        "pixels": int(np.count_nonzero(domain)),
        "area_ha": round(mask_area_ha(domain, grid), 2),
        "forest_pixels_without_data": int(np.count_nonzero(forest_aoi & ~decidable)),
    }
    pipeline_ha = round(mask_area_ha(pred & domain, grid), 2)
    if not labels_available:
        none_scores = {"precision": None, "recall": None, "f1": None, "iou": None}
        return {
            "domain": domain_info,
            "confusion_matrix": None,
            **none_scores,
            "before_min_area_filter": None,
            "loss_area_ha": {"pipeline": pipeline_ha, "hansen_in_domain": None,
                             "hansen_in_forest_mask": None, "hansen_in_aoi": None},
        }
    cm = confusion(pred, label, domain)
    cm_raw = confusion(pred_raw, label, domain)
    return {
        "domain": domain_info,
        "confusion_matrix": cm,
        **scores(cm),
        "before_min_area_filter": {"confusion_matrix": cm_raw, **scores(cm_raw)},
        "loss_area_ha": {
            "pipeline": pipeline_ha,
            "hansen_in_domain": round(mask_area_ha(label & domain, grid), 2),
            "hansen_in_forest_mask": round(mask_area_ha(label & forest_aoi, grid), 2),
            "hansen_in_aoi": round(mask_area_ha(label & aoi_mask, grid), 2),
        },
    }
