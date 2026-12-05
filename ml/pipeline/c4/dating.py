"""Loss year of every pixel from the per-pair loss masks (Challenge 4 dating rule).

- A pixel's year is the 'after' year of the FIRST consecutive (annual) pair in which
  it is detected (after the minimum patch filter of that pair).
- A pixel detected in the long pair (2018->2025) but in no annual pair gets
  config.C4_LOSSYEAR_UNDATED (year = null, dating = "undated" in the GeoJSON).
- 0 = no loss (also tree cover removed by the forest-context filter);
  config.C4_LOSSYEAR_NODATA (255) = outside the study area, or a pixel of either forest
  mask (pairs before 2021 / from 2021) that no pair assessed: no clear observation in
  both periods, or in the from-2021 mask only when no pair starting in 2021 or later ran.
Month is not dated: one July-August composite per year cannot tell when inside the
year the loss happened.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .. import config


@dataclass(frozen=True)
class Pair:
    idx: int  # bit index in the per-pair masks
    before: int  # year of the 'before' composite
    after: int  # year of the 'after' composite
    kind: str  # "annual" (consecutive years) or "period" (the long mandatory pair)

    @property
    def pair_id(self) -> str:
        return f"{self.before}_{self.after}"

    @property
    def mask_year(self) -> int:
        return config.baseline_mask_year(self.before)


def make_pairs(first: int, last: int, annual: bool = True) -> list[Pair]:
    """Consecutive pairs first->first+1 ... last-1->last, then the long pair first->last.

    annual=False: only the long pair (the brief's mandatory minimum; nothing is dated).
    """
    if last <= first:
        raise ValueError("need at least two years")
    if not annual:
        return [Pair(0, first, last, "period")]
    pairs = [Pair(i, y, y + 1, "annual") for i, y in enumerate(range(first, last))]
    if last - first > 1:
        pairs.append(Pair(len(pairs), first, last, "period"))
    return pairs


def bit(masks: np.ndarray, idx: int) -> np.ndarray:
    return ((masks >> idx) & 1).astype(bool)


def date_loss(loss_bits: np.ndarray, pairs: list[Pair], nodata: np.ndarray | None = None) -> np.ndarray:
    """uint16 loss-year raster from per-pair bits (bit p.idx set = detected in pair p)."""
    out = np.full(loss_bits.shape, config.C4_LOSSYEAR_NONE, dtype=np.uint16)
    for p in sorted((p for p in pairs if p.kind == "annual"), key=lambda p: p.after):
        new = bit(loss_bits, p.idx) & (out == config.C4_LOSSYEAR_NONE)
        out[new] = p.after
    for p in pairs:
        if p.kind == "period":
            new = bit(loss_bits, p.idx) & (out == config.C4_LOSSYEAR_NONE)
            out[new] = config.C4_LOSSYEAR_UNDATED
    if nodata is not None:
        out[nodata & (out == config.C4_LOSSYEAR_NONE)] = config.C4_LOSSYEAR_NODATA
    return out
