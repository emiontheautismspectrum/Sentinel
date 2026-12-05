"""Per-date observations of an area: NDVI time series, preview and NDVI map images.

Input is the SceneStack the pipeline already used (cached downloads, no extra Copernicus
cost). For every acquisition date we compute
  * cloud_pct  - share of the area without a clear observation (SCL cloud/shadow/snow or no data);
  * ndvi_mean  - mean NDVI over the clear pixels of the area;
  * preview    - RGBA PNG (B04/B03/B02, fixed 0..0.3 reflectance stretch, clouds are NOT masked so the
                 user sees what the satellite saw), EPSG:3857, longest side <= PREVIEW_MAX_PX;
  * ndvi_map   - 8-bit grayscale PNG, value = round((NDVI + 1) / 2 * 254) in 0..254, 255 = no data
                 (cloud, shadow, outside the area). Decode: NDVI = value / 254 * 2 - 1.
Dates with fewer than MIN_CLEAR_SHARE clear pixels are skipped: their NDVI would say nothing.
"""
from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
from PIL import Image

from pipeline import config
from pipeline.layers import _to_web, web_grid
from pipeline.processing.cloud_mask import valid_observations

log = logging.getLogger("scenes")
MIN_CLEAR_SHARE = 0.30
PREVIEW_MAX_PX = 640
NDVI_NODATA_BYTE = 255
RGB_STRETCH_MAX = 0.3  # reflectance mapped to 255


def ndvi_to_byte(ndvi: np.ndarray, valid: np.ndarray) -> np.ndarray:
    out = np.full(ndvi.shape, NDVI_NODATA_BYTE, dtype=np.uint8)
    scaled = np.clip(np.round((ndvi + 1.0) / 2.0 * 254.0), 0, 254)
    out[valid] = scaled[valid].astype(np.uint8)
    return out


def _resize(img: Image.Image, resample) -> Image.Image:
    longest = max(img.size)
    if longest <= PREVIEW_MAX_PX:
        return img
    k = PREVIEW_MAX_PX / longest
    return img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), resample)


def analyze(stack, aoi_mask: np.ndarray, out_dir: Path, url_prefix: str) -> list[dict]:
    """Write PNGs of every usable date into out_dir; return one dict per written date.

    url_prefix is the public URL of out_dir, e.g. /layers/scenes/<aoi_id>.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    web = web_grid(stack.grid)
    bounds = web.bounds_latlon
    valid_all = valid_observations(stack)  # (T, H, W)
    n_area = int(aoi_mask.sum())
    scale = config.S2_DN_SCALE
    rows = []
    for t, day in enumerate(stack.dates):
        b04 = stack.bands["B04"][t].astype(np.float32)
        b08 = stack.bands["B08"][t].astype(np.float32)
        with np.errstate(invalid="ignore", divide="ignore"):
            ndvi = (b08 - b04) / (b08 + b04)
        # clear observation AND a defined NDVI (a zero denominator gives +-inf / NaN)
        valid = valid_all[t] & aoi_mask & np.isfinite(ndvi)
        clear = int(valid.sum())
        share = clear / n_area if n_area else 0.0
        if share < MIN_CLEAR_SHARE:
            log.info("scene %s skipped: %.0f%% clear", day, 100 * share)
            continue
        ndvi_mean = float(ndvi[valid].mean()) if clear else None

        rgb = np.zeros((*stack.grid.shape, 4), dtype=np.uint8)
        have = np.ones(stack.grid.shape, dtype=bool)
        for i, band in enumerate(("B04", "B03", "B02")):
            dn = stack.bands[band][t]
            have &= dn != config.S2_DN_NODATA
            refl = (dn.astype(np.float32) + config.S2_DN_OFFSET) * scale
            rgb[..., i] = (np.clip(refl / RGB_STRETCH_MAX, 0, 1) * 255).round().astype(np.uint8)
        rgb[..., 3] = np.where(have, 255, 0)
        rgb_web = np.stack([_to_web(rgb[..., i], stack.grid, web, 0) for i in range(4)], axis=-1)
        ndvi_web = _to_web(ndvi_to_byte(ndvi, valid), stack.grid, web, NDVI_NODATA_BYTE)

        pre = out_dir / f"{day.isoformat()}_preview.png"
        nd = out_dir / f"{day.isoformat()}_ndvi.png"
        _resize(Image.fromarray(rgb_web), Image.LANCZOS).save(pre, optimize=True)
        _resize(Image.fromarray(ndvi_web, mode="L"), Image.NEAREST).save(nd, optimize=True)
        rows.append({
            "date": day, "cloud_pct": round(100.0 * (1.0 - share), 1),
            "ndvi_mean": None if ndvi_mean is None else round(ndvi_mean, 4),
            "preview": f"{url_prefix}/{pre.name}", "ndvi_map": f"{url_prefix}/{nd.name}", "bounds": bounds,
        })
    log.info("%d of %d scenes usable", len(rows), len(stack.dates))
    return rows
