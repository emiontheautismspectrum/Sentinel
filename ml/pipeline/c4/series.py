"""Detection on every pair of the annual series, minimum patch filter, per-pair stats.

Per tile and year: indices from the cached composite. Per pair: the threshold
detector of pipeline.run (models/threshold.py: loss = forest before AND
NDVI_after - NDVI_before <= -0.20 where NDVI exists in both years), with the
forest mask of the pair (Prepared.forest: config.baseline_mask_years + forest.py). The raw
masks of all pairs are kept as bits of one array over the whole study area, so the
minimum patch filter sees patches that cross tile edges. The filter keeps
4-connected patches of at least min_patch_ha; a patch's area is its pixel count
times the pixel area, which equals the area of its pixel-edged polygon in UTM
(the rule of postprocess/vectorize.py).

dNDVI, dNBR (NBR_before - NBR_after) and dNDBI (NDBI_after - NDBI_before, NDBI =
(B11 - B08) / (B11 + B08)) of raw loss pixels are kept sparsely (flat index + values)
for the polygon attributes.

Background normalisation (config.C4_DNDVI_NORMALISE, stage 4): a first pass over the
tiles takes, per pair, the median dNDVI of its stable forest (forest mask & domain &
NDVI valid in both years, minus the pixels the threshold flags on the raw dNDVI); the
detection pass then thresholds dNDVI_rel = dNDVI - that median. The stored dNDVI
values (polygon mean_dndvi) are then dNDVI_rel; dNBR and dNDBI are not normalised.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np
from scipy import ndimage

from .. import config
from ..errors import PipelineError
from ..models.threshold import detect_loss
from ..processing.indices import compute_indices, normalized_difference
from .composites import YearResult, read_tile
from .dating import Pair
from .prepare import Prepared

log = logging.getLogger(__name__)


@dataclass
class Series:
    pairs: list[Pair]
    raw: np.ndarray  # uint16 bits: raw loss per pair
    decidable: np.ndarray  # uint16 bits: forest & domain & NDVI valid in both years
    loss: np.ndarray  # uint16 bits: loss after the minimum patch filter
    min_patch_ha: float
    threshold: float
    values: dict[int, tuple[np.ndarray, ...]]  # pair idx -> (sorted flat idx, dndvi, dnbr[, dndbi])
    plausibility: dict[int, dict] = field(default_factory=dict)  # year -> forest medians
    clear_obs: dict[int, dict] = field(default_factory=dict)  # year -> clear-observation stats over the domain
    background: dict[int, dict] = field(default_factory=dict)  # pair idx -> {"median_dndvi", "pixels"}


def _bits_dtype(n: int):
    if n > 16:
        raise ValueError("at most 16 pairs")
    return np.uint16


def patch_filter(mask: np.ndarray, min_patch_ha: float, pixel_area_m2: float,
                 connectivity: int = config.PATCH_CONNECTIVITY) -> np.ndarray:
    """Keep connected patches of at least min_patch_ha (area = pixels x pixel area)."""
    if not mask.any():
        return mask.copy()
    st = ndimage.generate_binary_structure(2, 1 if connectivity == 4 else 2)
    lab, n = ndimage.label(mask, structure=st)
    sizes = np.bincount(lab.ravel(), minlength=n + 1)
    keep = sizes * pixel_area_m2 / 1e4 >= min_patch_ha - 1e-9
    keep[0] = False
    return keep[lab]


def _hist_median(hist: np.ndarray, edges: np.ndarray) -> float | None:
    n = int(hist.sum())
    if n == 0:
        return None
    cum = np.cumsum(hist)
    k = int(np.searchsorted(cum, n / 2.0))
    below = cum[k - 1] if k else 0
    frac = (n / 2.0 - below) / hist[k] if hist[k] else 0.5
    return float(edges[k] + frac * (edges[k + 1] - edges[k]))


def background(prep: Prepared, comps: dict[int, YearResult], pairs: list[Pair],
               threshold: float = config.DNDVI_THRESHOLD) -> dict[int, dict]:
    """Per pair: median dNDVI over stable forest (forest & domain & valid, minus raw threshold loss)."""
    g = prep.area.grid
    years = sorted({p.before for p in pairs} | {p.after for p in pairs})
    w = config.C4_BACKGROUND_BIN
    edges = np.arange(-2.0, 2.0 + w / 2, w)
    hists = {p.idx: np.zeros(edges.size - 1, np.int64) for p in pairs}
    for tile in prep.tiles:
        win = tile.window
        dom = prep.domain[win]
        if not dom.any():
            continue
        ndvi = {}
        for y in years:
            bands, _ = read_tile(comps[y], tile, g)
            ndvi[y] = normalized_difference(bands["B08"], bands["B04"])
        for p in pairs:
            d = ndvi[p.after] - ndvi[p.before]
            ok = prep.forest(p.mask_year)[win] & dom & np.isfinite(d)
            ok &= ~(d <= threshold)
            hists[p.idx] += np.histogram(np.clip(d[ok], -2.0, 2.0 - 1e-6), bins=edges)[0]
    out = {}
    for p in pairs:
        m = _hist_median(hists[p.idx], edges)
        out[p.idx] = {"median_dndvi": None if m is None else round(m, 4), "pixels": int(hists[p.idx].sum())}
        log.info("pair %s: background dNDVI (median over stable forest) %s from %d pixels", p.pair_id,
                 "n/a" if m is None else f"{m:+.4f}", out[p.idx]["pixels"])
    return out


def run_series(prep: Prepared, comps: dict[int, YearResult], pairs: list[Pair], min_patch_ha: float,
               threshold: float = config.DNDVI_THRESHOLD, normalise: bool | None = None) -> Series:
    normalise = config.C4_DNDVI_NORMALISE if normalise is None else normalise
    bg = background(prep, comps, pairs, threshold) if normalise else {}
    shift = {p.idx: (bg.get(p.idx) or {}).get("median_dndvi") or 0.0 for p in pairs}
    g = prep.area.grid
    dt = _bits_dtype(len(pairs))
    raw = np.zeros(g.shape, dtype=dt)
    dec = np.zeros(g.shape, dtype=dt)
    years = sorted({p.before for p in pairs} | {p.after for p in pairs})
    sparse: dict[int, list] = {p.idx: [] for p in pairs}
    samples: dict[int, dict[str, list]] = {y: {"B02": [], "B08": []} for y in years}
    obs: dict[int, list] = {y: [0, 0, 0] for y in years}  # domain-forest pixels, without clear obs, sum of counts
    rng = np.random.default_rng(config.RANDOM_SEED)
    forest_any = prep.forest(2020) | prep.forest(2021)
    for n_t, tile in enumerate(prep.tiles, 1):
        win = tile.window
        dom = prep.domain[win]
        if not dom.any():
            continue
        fa = forest_any[win] & dom
        ndvi, nbr, ndbi = {}, {}, {}
        for y in years:
            bands, count = read_tile(comps[y], tile, g)
            idx = compute_indices(bands)
            ndvi[y], nbr[y] = idx["NDVI"], idx["NBR"]
            ndbi[y] = normalized_difference(bands["B11"], bands["B08"])
            obs[y][0] += int(fa.sum())
            obs[y][1] += int((fa & (count == 0)).sum())
            obs[y][2] += int(count[fa].sum())
            for b in ("B02", "B08"):
                v = bands[b][fa]
                v = v[np.isfinite(v)]
                if v.size > 2000:
                    v = rng.choice(v, 2000, replace=False)
                samples[y][b].append(v)
        rows, cols = np.mgrid[win[0], win[1]]
        for p in pairs:
            forest = prep.forest(p.mask_year)[win] & dom
            res = detect_loss(ndvi[p.before], ndvi[p.after] - np.float32(shift[p.idx]), forest, None, threshold)
            raw[win] |= (res.loss.astype(dt) << p.idx)
            dec[win] |= (res.decidable.astype(dt) << p.idx)
            if res.loss.any():
                dnbr = nbr[p.before] - nbr[p.after]
                dndbi = ndbi[p.after] - ndbi[p.before]
                sel = res.loss
                flat = np.ravel_multi_index((rows[sel], cols[sel]), g.shape)
                sparse[p.idx].append((flat, res.dndvi[sel].astype(np.float32), dnbr[sel].astype(np.float32),
                                      dndbi[sel].astype(np.float32)))
        if n_t % 10 == 0 or n_t == len(prep.tiles):
            log.info("series: %d/%d tiles", n_t, len(prep.tiles))
    plaus = {}
    for y in years:
        med = {b: (float(np.median(np.concatenate(samples[y][b]))) if samples[y][b] and
                   sum(a.size for a in samples[y][b]) else None) for b in ("B02", "B08")}
        plaus[y] = med
        lo2, hi2 = config.C4_PLAUSIBLE_FOREST_B02
        lo8, hi8 = config.C4_PLAUSIBLE_FOREST_B08
        if med["B02"] is not None and not (lo2 <= med["B02"] <= hi2 and lo8 <= med["B08"] <= hi8):
            raise PipelineError(
                f"{prep.area.name} {y}: implausible composite over tree cover (median B02 {med['B02']:.3f}, "
                f"B08 {med['B08']:.3f}; expected B02 in {config.C4_PLAUSIBLE_FOREST_B02}, B08 in "
                f"{config.C4_PLAUSIBLE_FOREST_B08}); check the reflectance scaling of the backend."
            )
    clear = {y: {"forest_pixels": o[0], "share_without_clear_obs": round(o[1] / o[0], 4) if o[0] else None,
                 "mean_clear_obs": round(o[2] / o[0], 2) if o[0] else None} for y, o in obs.items()}
    loss = np.zeros_like(raw)
    for p in pairs:
        m = ((raw >> p.idx) & 1).astype(bool)
        loss |= (patch_filter(m, min_patch_ha, g.pixel_area_m2).astype(dt) << p.idx)
        log.info("pair %s: raw %.1f ha, after the %.2f ha filter %.1f ha", p.pair_id, m.sum() * g.pixel_area_m2 / 1e4,
                 min_patch_ha, ((loss >> p.idx) & 1).sum() * g.pixel_area_m2 / 1e4)
    values = {}
    for p in pairs:
        parts = sparse[p.idx]
        if parts:
            cols_ = [np.concatenate([part[k] for part in parts]) for k in range(4)]
            order = np.argsort(cols_[0], kind="stable")
            values[p.idx] = tuple(c[order] for c in cols_)
        else:
            values[p.idx] = (np.zeros(0, np.int64),) + tuple(np.zeros(0, np.float32) for _ in range(3))
    return Series(pairs, raw, dec, loss, min_patch_ha, threshold, values, plaus, clear, bg)


def lookup(values: tuple[np.ndarray, ...], flat: np.ndarray) -> tuple[np.ndarray, ...]:
    """The stored values (dNDVI, dNBR[, dNDBI]) at flat indices (all must be raw loss pixels of the pair)."""
    idx = values[0]
    pos = np.searchsorted(idx, flat)
    if flat.size and (pos.max() >= idx.size or not np.array_equal(idx[pos], flat)):
        raise RuntimeError("lookup of a pixel that is not raw loss of the pair")
    return tuple(v[pos] for v in values[1:])
