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

Schema versions. A document without "schema_version" is 1.0 (pipeline.run output,
exactly the keys above, feature properties exactly FEATURE_PROPERTIES). Version 1.1
(Challenge 4 district results) only ADDS optional members; every 1.0 member keeps
its meaning, so a 1.0 reader can read a 1.1 document by ignoring unknown keys:
- "schema_version": "1.1";
- feature properties: the four 1.0 properties plus optional extras (the Challenge 4
  loss attributes, e.g. year, dating, presumed_cause); "cause" carries the presumed
  cause (fire / logging / degradation) instead of null;
- "periods": list of selectable periods, each {"id", "kind": "annual"|"period",
  "year": int|null, "period_before", "period_after", "forest_mask", "stats" (as the
  top-level stats), "layers" (as the top-level layers, EPSG:3857 PNGs with
  [[S, W], [N, E]] bounds), "polygons_url" (GeoJSON of that period)};
- "area", "downloads", "summary", "legend", "notes": optional objects/lists for the
  map page (study area, file URLs, loss totals, colour legend, caveats).
"""

from __future__ import annotations

import re

from . import config

_PERIOD_RE = re.compile(r"^\d{4}-\d{2}-\d{2}/\d{4}-\d{2}-\d{2}$")
FEATURE_PROPERTIES = ("area_ha", "cause", "became", "confidence")
SCHEMA_VERSIONS = ("1.0", "1.1")
SCHEMA_VERSION = "1.1"  # newest; pipeline.run still writes 1.0 documents (no schema_version key)
OPTIONAL_KEYS = {"1.0": {"warnings"}, "1.1": {"warnings", "schema_version", "periods", "area", "downloads", "summary",
                                              "legend", "notes"}}
PERIOD_KINDS = ("annual", "period")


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
    extra: dict | None = None,
) -> dict:
    """1.0 document; with `extra` (schema 1.1 optional members) it becomes a 1.1 document."""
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
    if extra:
        unknown = set(extra) - OPTIONAL_KEYS[SCHEMA_VERSION] - {"schema_version"}
        if unknown:
            raise ValueError(f"not a schema {SCHEMA_VERSION} member: {sorted(unknown)}")
        result = {"schema_version": SCHEMA_VERSION, **result, **extra}
    return result


def _is_num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def shape_errors(r: dict) -> list[str]:
    """Return a list of contract violations (empty list = valid)."""
    errs: list[str] = []
    required = {"job_id", "aoi_id", "period_before", "period_after", "stats", "polygons", "layers", "model"}
    if not isinstance(r, dict):
        return ["result is not an object"]
    version = r.get("schema_version", "1.0")
    if version not in SCHEMA_VERSIONS:
        return [f"unknown schema_version {version!r} (known: {', '.join(SCHEMA_VERSIONS)})"]
    if "schema_version" in r and version == "1.0":
        errs.append("schema_version 1.0 is written by omitting the key")
    missing, extra = required - r.keys(), r.keys() - required - OPTIONAL_KEYS[version]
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
            if version == "1.0" and set(props) != set(FEATURE_PROPERTIES):
                errs.append(f"feature {i} properties must be exactly {FEATURE_PROPERTIES}")
            elif not set(FEATURE_PROPERTIES) <= set(props):
                errs.append(f"feature {i} properties must include {FEATURE_PROPERTIES}")
            elif not _is_num(props["area_ha"]):
                errs.append(f"feature {i} area_ha must be a number")
            elif version != "1.0" and not (props["cause"] is None or isinstance(props["cause"], str)):
                errs.append(f"feature {i} cause must be a string or null")
    errs += _layer_errors(r["layers"], "layers")
    if version != "1.0":
        errs += _v11_errors(r)
    model = r["model"]
    if not isinstance(model, dict) or not isinstance(model.get("version"), str) or not isinstance(model.get("params"), dict):
        errs.append("model must have a string version and a params object")
    if "warnings" in r and not (isinstance(r["warnings"], list) and all(isinstance(w, str) for w in r["warnings"])):
        errs.append("warnings must be a list of strings")
    return errs


def _layer_errors(layers, where: str) -> list[str]:
    errs = []
    if not isinstance(layers, dict) or set(layers) != {"before_rgb", "after_rgb", "loss_mask", "bounds"}:
        return [f"{where} must have exactly before_rgb, after_rgb, loss_mask, bounds"]
    for k in ("before_rgb", "after_rgb", "loss_mask"):
        if not isinstance(layers[k], str) or not layers[k].endswith(".png"):
            errs.append(f"{where}.{k} must be a .png path")
    b = layers["bounds"]
    ok = isinstance(b, list) and len(b) == 2 and all(
        isinstance(p, list) and len(p) == 2 and all(_is_num(v) for v in p) for p in b)
    if not ok:
        errs.append(f"{where}.bounds must be [[south, west], [north, east]]")
    elif not (b[0][0] < b[1][0] and b[0][1] < b[1][1]):
        errs.append(f"{where}.bounds must be ordered [[south, west], [north, east]]")
    return errs


def _v11_errors(r: dict) -> list[str]:
    errs = []
    if "periods" in r:
        if not isinstance(r["periods"], list):
            return ["periods must be a list"]
        for i, p in enumerate(r["periods"]):
            w = f"periods[{i}]"
            if not isinstance(p, dict):
                errs.append(f"{w} must be an object")
                continue
            for k in ("id", "kind", "period_before", "period_after", "stats", "layers"):
                if k not in p:
                    errs.append(f"{w} missing {k}")
            if any(k not in p for k in ("id", "kind", "period_before", "period_after", "stats", "layers")):
                continue
            if not isinstance(p["id"], str) or not p["id"]:
                errs.append(f"{w}.id must be a non-empty string")
            if p["kind"] not in PERIOD_KINDS:
                errs.append(f"{w}.kind must be one of {PERIOD_KINDS}")
            if not (p.get("year") is None or (isinstance(p.get("year"), int) and not isinstance(p.get("year"), bool))):
                errs.append(f"{w}.year must be an integer or null")
            for k in ("period_before", "period_after"):
                if not isinstance(p[k], str) or not _PERIOD_RE.match(p[k]):
                    errs.append(f"{w}.{k} must look like YYYY-MM-DD/YYYY-MM-DD")
            st = p["stats"]
            if not isinstance(st, dict) or set(st) != {"forest_area_ha", "loss_area_ha", "loss_percent"} or not all(
                    _is_num(v) for v in st.values()):
                errs.append(f"{w}.stats must have numeric forest_area_ha, loss_area_ha, loss_percent")
            errs += _layer_errors(p["layers"], f"{w}.layers")
            if "polygons_url" in p and not isinstance(p["polygons_url"], str):
                errs.append(f"{w}.polygons_url must be a string")
        ids = [p.get("id") for p in r["periods"] if isinstance(p, dict)]
        if len(ids) != len(set(ids)):
            errs.append("periods ids must be unique")
    for k in ("area", "downloads", "summary", "legend"):
        if k in r and not isinstance(r[k], dict):
            errs.append(f"{k} must be an object")
    if "notes" in r and not (isinstance(r["notes"], list) and all(isinstance(n, str) for n in r["notes"])):
        errs.append("notes must be a list of strings")
    return errs
