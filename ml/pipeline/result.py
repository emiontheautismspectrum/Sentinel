"""The result.json contract shared with the backend and frontend.

Shape (all keys required; "warnings" is optional and only present when non-empty):
{
  "job_id": str, "aoi_id": str,
  "period_before": "YYYY-MM-DD/YYYY-MM-DD", "period_after": "YYYY-MM-DD/YYYY-MM-DD",
  "stats": {"forest_area_ha": float, "loss_area_ha": float, "loss_percent": float},
  "polygons": GeoJSON FeatureCollection (EPSG:4326),
  "layers": {"before_rgb": str, "after_rgb": str, "loss_mask": str,
             "bounds": [[south, west], [north, east]]},
  "model": {"version": str, "params": dict}
}
"""

from __future__ import annotations

import re

from . import config

_PERIOD_RE = re.compile(r"^\d{4}-\d{2}-\d{2}/\d{4}-\d{2}-\d{2}$")
FEATURE_PROPERTIES = ("area_ha", "cause", "became", "confidence")


def layer_url(run_id: str, name: str) -> str:
    return f"{config.LAYERS_URL_PREFIX}/{run_id}/{name}.png"


def build_result(
    run_id: str,
    aoi_id: str,
    period_before: str,
    period_after: str,
    forest_area_ha: float,
    loss_area_ha: float,
    polygons: dict,
    bounds: list[list[float]],
    model_version: str,
    model_params: dict,
    warnings: list[str] | None = None,
) -> dict:
    warnings = list(warnings or [])
    if forest_area_ha > 0:
        loss_percent = loss_area_ha / forest_area_ha * 100.0
    else:
        loss_percent = 0.0
        warnings.append("Forest area before is zero, so loss_percent is set to 0.")
    result = {
        "job_id": run_id,
        "aoi_id": aoi_id,
        "period_before": period_before,
        "period_after": period_after,
        "stats": {
            "forest_area_ha": round(float(forest_area_ha), 2),
            "loss_area_ha": round(float(loss_area_ha), 2),
            "loss_percent": round(float(loss_percent), 3),
        },
        "polygons": polygons,
        "layers": {
            "before_rgb": layer_url(run_id, "before_rgb"),
            "after_rgb": layer_url(run_id, "after_rgb"),
            "loss_mask": layer_url(run_id, "loss_mask"),
            "bounds": bounds,
        },
        "model": {"version": model_version, "params": model_params},
    }
    if warnings:
        result["warnings"] = warnings
    return result


def _is_num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def shape_errors(r: dict) -> list[str]:
    """Return a list of contract violations (empty list = valid)."""
    errs: list[str] = []
    required = {"job_id", "aoi_id", "period_before", "period_after", "stats", "polygons", "layers", "model"}
    if not isinstance(r, dict):
        return ["result is not an object"]
    missing, extra = required - r.keys(), r.keys() - required - {"warnings"}
    errs += [f"missing key: {k}" for k in sorted(missing)] + [f"unexpected key: {k}" for k in sorted(extra)]
    if missing:
        return errs
    for k in ("job_id", "aoi_id"):
        if not isinstance(r[k], str) or not r[k]:
            errs.append(f"{k} must be a non-empty string")
    for k in ("period_before", "period_after"):
        if not isinstance(r[k], str) or not _PERIOD_RE.match(r[k]):
            errs.append(f"{k} must look like YYYY-MM-DD/YYYY-MM-DD")
    stats = r["stats"]
    if not isinstance(stats, dict) or set(stats) != {"forest_area_ha", "loss_area_ha", "loss_percent"}:
        errs.append("stats must have exactly forest_area_ha, loss_area_ha, loss_percent")
    elif not all(_is_num(v) for v in stats.values()):
        errs.append("stats values must be numbers")
    fc = r["polygons"]
    if not isinstance(fc, dict) or fc.get("type") != "FeatureCollection" or not isinstance(fc.get("features"), list):
        errs.append("polygons must be a GeoJSON FeatureCollection")
    else:
        for i, f in enumerate(fc["features"]):
            props = f.get("properties") if isinstance(f, dict) else None
            if not isinstance(f, dict) or f.get("type") != "Feature" or not isinstance(props, dict):
                errs.append(f"feature {i} is not a GeoJSON Feature")
                continue
            if (f.get("geometry") or {}).get("type") not in ("Polygon", "MultiPolygon"):
                errs.append(f"feature {i} geometry must be a Polygon")
            if set(props) != set(FEATURE_PROPERTIES):
                errs.append(f"feature {i} properties must be exactly {FEATURE_PROPERTIES}")
            elif not _is_num(props["area_ha"]):
                errs.append(f"feature {i} area_ha must be a number")
    layers = r["layers"]
    if not isinstance(layers, dict) or set(layers) != {"before_rgb", "after_rgb", "loss_mask", "bounds"}:
        errs.append("layers must have exactly before_rgb, after_rgb, loss_mask, bounds")
    else:
        for k in ("before_rgb", "after_rgb", "loss_mask"):
            if not isinstance(layers[k], str) or not layers[k].endswith(".png"):
                errs.append(f"layers.{k} must be a .png path")
        b = layers["bounds"]
        ok = (
            isinstance(b, list)
            and len(b) == 2
            and all(isinstance(p, list) and len(p) == 2 and all(_is_num(v) for v in p) for p in b)
        )
        if not ok:
            errs.append("layers.bounds must be [[south, west], [north, east]]")
        elif not (b[0][0] < b[1][0] and b[0][1] < b[1][1]):
            errs.append("layers.bounds must be ordered [[south, west], [north, east]]")
    model = r["model"]
    if not isinstance(model, dict) or not isinstance(model.get("version"), str) or not isinstance(model.get("params"), dict):
        errs.append("model must have a string version and a params object")
    if "warnings" in r and not (isinstance(r["warnings"], list) and all(isinstance(w, str) for w in r["warnings"])):
        errs.append("warnings must be a list of strings")
    return errs
