"""PNG map layers + their EPSG:4326 bounds for a web-map image overlay.

Layers are warped from the UTM pipeline grid to Web Mercator (EPSG:3857) first: web
maps draw image overlays linearly in Mercator, so a UTM image would be slightly
rotated against the polygons. Bounds are [[south, west], [north, east]].
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from affine import Affine
from PIL import Image
from rasterio.warp import Resampling, calculate_default_transform, reproject, transform_bounds

from . import config
from .aoi import Grid
from .processing.composite import Composite

RGB_BANDS = ("B04", "B03", "B02")


@dataclass(frozen=True)
class WebGrid:
    transform: Affine
    width: int
    height: int

    @property
    def bounds_latlon(self) -> list[list[float]]:
        left, top = self.transform.c, self.transform.f
        right = left + self.width * self.transform.a
        bottom = top + self.height * self.transform.e
        west, south, east, north = transform_bounds(config.LAYER_CRS, "EPSG:4326", left, bottom, right, top)
        return [[round(south, 7), round(west, 7)], [round(north, 7), round(east, 7)]]


def web_grid(grid: Grid) -> WebGrid:
    transform, width, height = calculate_default_transform(
        grid.crs, config.LAYER_CRS, grid.width, grid.height, *grid.bounds
    )
    return WebGrid(transform, width, height)


def _to_web(arr: np.ndarray, grid: Grid, web: WebGrid, nodata: float) -> np.ndarray:
    out = np.full((web.height, web.width), nodata, dtype=arr.dtype)
    reproject(
        source=arr,
        destination=out,
        src_transform=grid.transform,
        src_crs=grid.crs,
        src_nodata=nodata,
        dst_transform=web.transform,
        dst_crs=config.LAYER_CRS,
        dst_nodata=nodata,
        resampling=Resampling.nearest,
    )
    return out


def stretch_limits(composites: list[Composite], percentiles=config.RGB_STRETCH_PERCENTILES) -> dict[str, tuple[float, float]]:
    """Per-channel percentile limits shared by all composites, so colours are comparable."""
    limits = {}
    for band in RGB_BANDS:
        values = np.concatenate([c.bands[band][np.isfinite(c.bands[band])] for c in composites])
        if values.size == 0:
            limits[band] = (0.0, 1.0)
            continue
        lo, hi = np.percentile(values, percentiles)
        limits[band] = (float(lo), float(hi) if hi > lo else float(lo) + 1e-6)
    return limits


def rgb_image(composite: Composite, limits: dict[str, tuple[float, float]], web: WebGrid) -> np.ndarray:
    """RGBA uint8 array; pixels without data are transparent."""
    channels = []
    for band in RGB_BANDS:
        channels.append(_to_web(composite.bands[band], composite.grid, web, nodata=np.nan))
    valid = np.all([np.isfinite(c) for c in channels], axis=0)
    rgba = np.zeros((web.height, web.width, 4), dtype=np.uint8)
    for i, (band, ch) in enumerate(zip(RGB_BANDS, channels)):
        lo, hi = limits[band]
        scaled = np.zeros(ch.shape, dtype=np.float32)
        np.divide(ch - lo, hi - lo, out=scaled, where=valid)
        rgba[..., i] = (np.clip(scaled, 0, 1) * 255).round().astype(np.uint8)
    rgba[..., 3] = np.where(valid, 255, 0)
    return rgba


def mask_image(mask: np.ndarray, grid: Grid, web: WebGrid, color=config.LOSS_RGBA) -> np.ndarray:
    warped = _to_web(mask.astype(np.uint8), grid, web, nodata=0)
    rgba = np.zeros((web.height, web.width, 4), dtype=np.uint8)
    rgba[warped == 1] = color
    return rgba


def write_layers(before: Composite, after: Composite, loss_mask: np.ndarray, out_dir: Path) -> tuple[dict[str, Path], list[list[float]]]:
    """Write before_rgb.png, after_rgb.png, loss_mask.png; return paths and bounds."""
    out_dir.mkdir(parents=True, exist_ok=True)
    web = web_grid(before.grid)
    limits = stretch_limits([before, after])
    images = {
        "before_rgb": rgb_image(before, limits, web),
        "after_rgb": rgb_image(after, limits, web),
        "loss_mask": mask_image(loss_mask, before.grid, web),
    }
    paths = {}
    for name, rgba in images.items():
        paths[name] = out_dir / f"{name}.png"
        Image.fromarray(rgba).save(paths[name], optimize=True)  # (H, W, 4) uint8 -> RGBA
    return paths, web.bounds_latlon
