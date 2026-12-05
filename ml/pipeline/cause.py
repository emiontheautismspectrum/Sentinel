"""Presumed cause of a loss polygon: fire, logging or degradation (rule-based).

Rules and thresholds were written down on 2026-12-05, before any Challenge 4 result
was looked at, and are not tuned on any AOI of ml/aois/HOLDOUT.md or on the Zaamin
labels. There is no field data behind them: the cause is PRESUMED, a reading of
spectral and contextual evidence, never a verified fact.

Inputs per polygon (all computed by the caller):
- mean_dndvi = mean of NDVI_after - NDVI_before over its pixels (negative = loss);
- mean_dnbr  = mean of NBR_before - NBR_after over its pixels (Key & Benson 2006 sign:
  positive = burn severity);
- polsby_popper = 4 pi A / P^2 of the polygon in UTM. Polygons follow pixel edges,
  so even smooth shapes score lower than their vector outline: a square scores
  0.785, a rasterized disc about 0.62, a 1 x 10 pixel strip 0.26;
- firms_count = NASA FIRMS (MODIS / VIIRS) hotspots within FIRE_HOTSPOT_RADIUS_M of
  the polygon dated between the start of the 'before' composite and the end of the
  'after' composite (the loss can have happened anywhere in that window), or None
  when FIRMS could not be checked;
- road_distance_m = distance to the nearest OSM highway (roads and tracks), or None
  when OSM could not be checked.

Rules (first match wins):
1. fire: mean_dnbr >= 0.27 (lower bound of "moderate-low severity", Key & Benson
   2006, FIREMON Landscape Assessment) OR firms_count >= 1.
2. logging: not fire, mean_dndvi <= -0.30, AND (polsby_popper >= 0.4 OR
   road_distance_m <= 200).
3. degradation: everything else (smaller or more gradual drops, irregular shapes
   far from roads).

cause_confidence (also pre-declared):
- fire: high if both the dNBR rule and a hotspot fire, or mean_dnbr >= 0.66 (high
  severity); medium if only mean_dnbr >= 0.27, or a hotspot with mean_dnbr >= 0.10;
  low if only a hotspot and mean_dnbr < 0.10 (a nearby fire, no burn signal).
- logging: high if both the shape and the road conditions hold; medium if one holds.
- degradation: low if FIRMS or OSM was not checked (a missed fire or road could have
  changed the class) or mean_dndvi <= -0.30 (a strong drop that just failed the
  logging conditions); medium otherwise.

Missing ancillary data never fails: firms_count None counts as "no hotspot" and
road_distance_m None as "no road", and both are stated in cause_evidence.

Stage 4 changes (written on 2026-12-05 before any stage-4 output; motivated by the
stage-3 look at the largest polygons, where trees replaced by buildings were labelled
fire; no threshold fitted to any data):
- mean_dndbi = mean of NDBI_after - NDBI_before, NDBI = (B11 - B08) / (B11 + B08)
  (Zha et al. 2003; positive = more bare soil / built surface).
- construction_signal = mean_dndbi >= CONSTRUCTION_DNDBI_MIN (0.10) AND an OSM road
  within LOGGING_ROAD_MAX_M (200 m). False when NDBI rose by less than 0.10 (whatever
  the roads); None (unknown) when NDBI is missing, or when it rose enough but OSM was
  not checked.
- Rule 0 (before rule 1): construction_signal and no FIRMS hotspot (none found, or
  FIRMS not checked) -> logging, evidence starts with "clearing/construction". It is
  not fire whatever dNBR says. Confidence medium when FIRMS was checked and found no
  hotspot, low when FIRMS was not checked (a missed hotspot would make it fire; same
  principle as degradation). [Confidence and the False case were set after the
  stage-4 code review, before any district output with these rules.]
- Note: NDBI = -NDMI, so a burn (dNBR >= 0.27, NIR down and SWIR up) usually also
  raises NDBI; without FIRMS a burned patch next to a road or track is labelled
  clearing/construction. The report counts these cases (dNBR >= 0.27 among them).
- fire confidence: medium or high needs a FIRMS hotspot. high = hotspot and
  (dNBR >= 0.27 or dNBR >= 0.66); medium = hotspot and dNBR >= 0.10; low = hotspot
  with weak dNBR, or dNBR >= 0.27 without any hotspot (FIRMS found none or was not
  checked).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from shapely.geometry.base import BaseGeometry

FIRE_DNBR_MIN = 0.27
FIRE_DNBR_HIGH = 0.66
FIRE_DNBR_WEAK = 0.10
FIRE_HOTSPOT_RADIUS_M = 1000.0
LOGGING_DNDVI_MAX = -0.30
LOGGING_PP_MIN = 0.4
LOGGING_ROAD_MAX_M = 200.0
CONSTRUCTION_DNDBI_MIN = 0.10

CAUSES = ("fire", "logging", "degradation")
CONFIDENCES = ("high", "medium", "low")


@dataclass(frozen=True)
class Cause:
    presumed_cause: str
    cause_confidence: str
    cause_evidence: str
    construction_signal: bool | None = None


def construction_signal(mean_dndbi: float | None, road_distance_m: float | None) -> bool | None:
    """NDBI rose by >= CONSTRUCTION_DNDBI_MIN and a road lies within LOGGING_ROAD_MAX_M; None if unknown."""
    if mean_dndbi is None or math.isnan(mean_dndbi):
        return None
    if mean_dndbi < CONSTRUCTION_DNDBI_MIN:
        return False
    if road_distance_m is None:
        return None
    return bool(road_distance_m <= LOGGING_ROAD_MAX_M)


def polsby_popper(geom: BaseGeometry) -> float:
    """4 pi A / P^2 (1 for a circle); geometry in a projected CRS."""
    p = geom.length
    return float(4.0 * math.pi * geom.area / (p * p)) if p > 0 else 0.0


def _fmt(v: float | None, digits: int = 2) -> str:
    return "n/a" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.{digits}f}"


def classify(
    mean_dndvi: float,
    mean_dnbr: float | None,
    polsby_popper_value: float,
    firms_count: int | None,
    road_distance_m: float | None,
    mean_dndbi: float | None = None,
) -> Cause:
    """Apply the rules of the module docstring to one polygon."""
    dnbr = mean_dnbr if mean_dnbr is not None and not math.isnan(mean_dnbr) else None
    dndbi = mean_dndbi if mean_dndbi is not None and not math.isnan(mean_dndbi) else None
    cs = construction_signal(dndbi, road_distance_m)
    firms_checked, roads_checked = firms_count is not None, road_distance_m is not None
    hot = firms_count or 0
    dnbr_fire = dnbr is not None and dnbr >= FIRE_DNBR_MIN
    firms_txt = f"FIRMS {hot} within {FIRE_HOTSPOT_RADIUS_M / 1000:g} km" if firms_checked else "FIRMS not checked"
    roads_txt = (f"road {road_distance_m:.0f} m" if roads_checked and math.isfinite(road_distance_m)
                 else "no road found" if roads_checked else "roads not checked")

    dndbi_txt = f"dNDBI {_fmt(dndbi)}" + ("" if dndbi is None else
                                          f">={CONSTRUCTION_DNDBI_MIN}" if dndbi >= CONSTRUCTION_DNDBI_MIN
                                          else f"<{CONSTRUCTION_DNDBI_MIN}")
    if cs and hot == 0:
        parts = ["clearing/construction", dndbi_txt, roads_txt + f"<={LOGGING_ROAD_MAX_M:.0f} m",
                 f"dNBR {_fmt(dnbr)}", f"dNDVI {_fmt(mean_dndvi)}", firms_txt]
        return Cause("logging", "medium" if firms_checked else "low", "; ".join(parts), cs)

    if dnbr_fire or hot >= 1:
        parts = [f"dNBR {_fmt(dnbr)}" + (f">={FIRE_DNBR_MIN}" if dnbr_fire else f"<{FIRE_DNBR_MIN}"), firms_txt,
                 dndbi_txt]
        if hot >= 1 and (dnbr_fire or (dnbr is not None and dnbr >= FIRE_DNBR_HIGH)):
            conf = "high"
        elif hot >= 1 and dnbr is not None and dnbr >= FIRE_DNBR_WEAK:
            conf = "medium"
        else:  # no hotspot (none found or FIRMS not checked), or a hotspot without a burn signal
            conf = "low"
        return Cause("fire", conf, "; ".join(parts), cs)

    strong = mean_dndvi <= LOGGING_DNDVI_MAX
    compact = polsby_popper_value >= LOGGING_PP_MIN
    near_road = roads_checked and road_distance_m <= LOGGING_ROAD_MAX_M
    base = [f"dNDVI {_fmt(mean_dndvi)}" + (f"<={LOGGING_DNDVI_MAX}" if strong else f">{LOGGING_DNDVI_MAX}"),
            f"dNBR {_fmt(dnbr)}<{FIRE_DNBR_MIN}",
            f"PP {_fmt(polsby_popper_value)}" + (f">={LOGGING_PP_MIN}" if compact else f"<{LOGGING_PP_MIN}"),
            roads_txt + (f"<={LOGGING_ROAD_MAX_M:.0f} m" if near_road else ""), firms_txt, dndbi_txt]
    if strong and (compact or near_road):
        return Cause("logging", "high" if compact and near_road else "medium", "; ".join(base), cs)
    conf = "low" if (not firms_checked or not roads_checked or strong) else "medium"
    return Cause("degradation", conf, "; ".join(base), cs)
