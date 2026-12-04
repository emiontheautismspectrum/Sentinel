"""Per-pixel median composite over all valid observations of a period."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .. import config
from ..aoi import Grid
from ..errors import PipelineError
from ..raster_io import write_geotiff
from ..sources import SceneStack


@dataclass
class Composite:
    period_label: str
    grid: Grid
    bands: dict[str, np.ndarray]  # band -> (H, W) float32 surface reflectance, NaN = no valid obs
    count: np.ndarray  # (H, W) uint16 number of valid observations

    @property
    def has_data(self) -> np.ndarray:
        return self.count > 0


def median_composite(stack: SceneStack, valid: np.ndarray) -> Composite:
    """Median of every band over the observations flagged valid, pixel by pixel.

    Only pixels with at least one valid observation are reduced, so numpy never
    sees an all-NaN slice and emits no warnings.
    """
    count = valid.sum(axis=0).astype(np.uint16)
    has = count > 0
    out: dict[str, np.ndarray] = {}
    for name, dn in stack.bands.items():
        series = dn[:, has].astype(np.float32)  # (T, N) for pixels with data
        series[~valid[:, has]] = np.nan
        band = np.full(stack.grid.shape, np.nan, dtype=np.float32)
        if series.shape[1]:
            band[has] = (np.nanmedian(series, axis=0) + config.S2_DN_OFFSET) * config.S2_DN_SCALE
        out[name] = band
    return Composite(period_label=stack.period.label, grid=stack.grid, bands=out, count=count)


def check_coverage(
    composite: Composite,
    aoi_mask: np.ndarray,
    max_share: float = config.MAX_NO_OBSERVATION_SHARE,
) -> float:
    """Share of AOI pixels without any valid observation; fail if above `max_share`."""
    total = int(aoi_mask.sum())
    empty = int((~composite.has_data & aoi_mask).sum())
    share = empty / total if total else 1.0
    if share > max_share:
        raise PipelineError(
            f"Period {composite.period_label}: {share:.0%} of the AOI has no cloud-free observation "
            f"(limit {max_share:.0%}). Use a longer or different period."
        )
    return share


def write_composite(composite: Composite, out_dir: Path, name: str) -> tuple[Path, Path]:
    """Write `<name>.tif` (float32 reflectance bands) and `<name>_count.tif`."""
    names = list(composite.bands)
    bands_path = write_geotiff(
        out_dir / f"{name}.tif", [composite.bands[n] for n in names], composite.grid, names=names, nodata=float("nan")
    )
    count_path = write_geotiff(out_dir / f"{name}_count.tif", [composite.count], composite.grid, names=["valid_obs"])
    return bands_path, count_path
