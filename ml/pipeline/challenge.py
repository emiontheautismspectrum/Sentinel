r"""Challenge 4: forest loss 2018-2025 for the Zaamin and Bostanlyk districts.

    python -m pipeline.challenge --district zaamin|bostanlyk|all --years 2018-2025 \
        [--min-patch-ha X] [--no-firms] [--dry-run]

Produces, per district, in data/results/challenge4/<district>/: tree_cover_*.tif,
loss_year_*.tif, loss_*.geojson, loss_<first>_<last>_*.geojson, summary_*.csv,
layers/*.png, result.json (schema 1.1) and run.json (runtime, openEO credits,
fallbacks, skipped checks). Resumable: cached composites (per tile and year) and a
finished series with the same parameters are reused.

--dry-run runs one year for the uz_test_zaamin AOI and one tile of the district,
then prints the estimated time and openEO credits of the full district and stops.
A district whose estimate exceeds config.C4_MAX_DISTRICT_MINUTES is refused unless
--allow-long. Non-interactive by default: openEO uses client credentials or the
stored refresh token and never prompts; --interactive allows a browser login.
--aoi runs the same product on one AOI file instead of a district (used for the
minimum-patch comparison).
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import config
from .errors import PipelineError

log = logging.getLogger("pipeline.challenge")
ASSUMED_PARALLEL_JOBS = 2  # dry-run estimate only; CDSE runs more at once when it can


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m pipeline.challenge", description=__doc__.split("\n\n")[0])
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--district", choices=config.C4_DISTRICTS + ("all",))
    where.add_argument("--aoi", type=Path, help="run on one AOI GeoJSON instead of a district")
    p.add_argument("--years", default=f"{config.C4_YEARS[0]}-{config.C4_YEARS[1]}", help="first-last, e.g. 2018-2025")
    p.add_argument("--season", default="/".join(config.C4_SEASON), help="MM-DD/MM-DD composite window (default 07-01/08-31)")
    p.add_argument("--min-patch-ha", type=float, default=None,
                   help=f"minimum patch size (default {config.C4_MIN_PATCH_HA}, chosen by the rule in config.py)")
    p.add_argument("--no-firms", action="store_true", help="do not query NASA FIRMS (firms_checked = false)")
    p.add_argument("--no-osm", action="store_true", help="do not query OSM roads/protected areas (roads_checked = false)")
    p.add_argument("--pairs", choices=("all", "period"), default="all",
                   help="all = annual pairs + the long pair (default); period = only first->last (mandatory minimum)")
    p.add_argument("--dry-run", action="store_true", help="estimate time and openEO credits of the district, then stop")
    p.add_argument("--no-forest-filter", action="store_true",
                   help="skip the forest-context filter (for comparison only; use with --out-name)")
    p.add_argument("--raw-dndvi", action="store_true",
                   help="threshold the raw dNDVI, without background normalisation (comparison only; use with --out-name)")
    p.add_argument("--fetch-only", action="store_true",
                   help="only download (cache) the composites of the requested years, no post-processing")
    p.add_argument("--allow-long", action="store_true", help="run even if the dry-run estimate exceeds the time limit")
    p.add_argument("--out-name", default=None, help="results subfolder (default: district or AOI name)")
    p.add_argument("--interactive", action="store_true", help="allow an openEO browser login (default: never prompt)")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args(argv)
    try:
        y0, y1 = (int(x) for x in a.years.split("-"))
    except ValueError:
        p.error("--years must look like 2018-2025")
    if not (2017 <= y0 < y1 <= 2026):
        p.error("--years must lie in 2017-2026 with first < last")
    a.year_range = (y0, y1)
    s = a.season.split("/")
    if len(s) != 2 or not all(len(x) == 5 and x[2] == "-" for x in s):
        p.error("--season must look like 07-01/08-31")
    a.season_t = (s[0], s[1])
    if a.min_patch_ha is None:
        a.min_patch_ha = config.C4_MIN_PATCH_HA
    if a.min_patch_ha is None and not a.dry_run:
        p.error("no default minimum patch size yet (config.C4_MIN_PATCH_HA); pass --min-patch-ha")
    if a.dry_run and a.aoi is not None:
        p.error("--dry-run estimates a district; use it with --district")
    if a.no_forest_filter or a.raw_dndvi:
        defaults = set(config.C4_DISTRICTS) | ({f"aoi_{Path(a.aoi).stem}", Path(a.aoi).stem} if a.aoi else set())
        if not a.out_name or a.out_name in defaults:
            p.error("--no-forest-filter / --raw-dndvi need their own --out-name, not a default results folder "
                    "(they must not overwrite the main results)")
    if a.district == "all" and a.out_name:
        p.error("--out-name needs a single district (with 'all' both would write to one folder)")
    return a


# --------------------------------------------------------------------------- dry run
def _job_numbers(rec: dict) -> dict:
    u = (rec.get("job") or {}).get("usage") or {}
    return {"wall_s": rec.get("wall_seconds"), "duration_s": (u.get("duration") or {}).get("value"),
            "credits": (rec.get("job") or {}).get("costs"), "input_mp": (u.get("input_pixel") or {}).get("value"),
            "job_id": (rec.get("job") or {}).get("id"), "tiles": rec.get("tiles")}


def _record(folder: Path, label: str) -> dict | None:
    from .c4.composites import _manifest

    recs = [r for r in _manifest(folder)["jobs"] if r.get("label") == label]
    return recs[-1] if recs else None


def _linear(x0, y0, x1, y1, x):
    """y at x from two points; falls back to proportional scaling from the larger point."""
    if None in (x0, y0, x1, y1) or x1 <= x0 or y1 < y0:
        xs, ys = (x1, y1) if (x1 or 0) >= (x0 or 0) else (x0, y0)
        return ys * x / xs if xs else None
    slope = (y1 - y0) / (x1 - x0)
    return y0 + slope * (x - x0)


def _district_jobs(season, years, min_tiles: int = 5) -> list[dict]:
    """Job numbers of earlier whole-district composite jobs (any C4 district, these years)."""
    from .c4 import composites as C
    from .c4.area import load_area
    from .c4.prepare import area_path

    out = []
    for d in config.C4_DISTRICTS:
        try:
            area = load_area(*area_path(d))
        except PipelineError:
            continue
        for y in years:
            for rec in C._manifest(C.year_dir(area, y, season))["jobs"]:
                n = _job_numbers(rec)
                if (rec.get("tiles") or 0) >= min_tiles and n["input_mp"] and n["wall_s"]:
                    out.append({"district": d, "year": y, **n})
    return out


def dry_run(args, district: str) -> dict:
    import numpy as np

    from .c4 import composites as C
    from .c4.prepare import area_path, prepare
    from .c4.series import run_series  # noqa: F401  (import cost is part of the local timing below)
    from .processing.indices import compute_indices

    y = args.year_range[0]
    n_years = args.year_range[1] - args.year_range[0] + 1
    prep_d = prepare(*area_path(district))
    sample = prepare(config.AOIS_DIR / "uz_test_zaamin.geojson", "aoi")
    con = None

    def run(prep, fc, label):
        nonlocal con
        folder = C.year_dir(prep.area, y, args.season_t)
        if C.missing_features(folder, fc):
            con = con or C.connect(not args.interactive)
            C.fetch_year(con, prep.area, fc, y, args.season_t, folder, label=label)
        rec = _record(folder, label) or (C._manifest(folder)["jobs"] or [None])[-1]
        return folder, rec

    _, rec_a = run(sample, sample.features, "dry-run sample")
    k = int(round(config.C4_DOMAIN_CELL_M / prep_d.area.grid.pixel_size))
    cells_of = {}
    for t in prep_d.tiles:
        r0, c0 = t.row0 // k, t.col0 // k
        cells_of[t.tile_id] = int(prep_d.cells[r0:r0 + t.height // k, c0:c0 + t.width // k].sum())
    tile_b = max(prep_d.tiles, key=lambda t: cells_of[t.tile_id])
    fc_b = {"type": "FeatureCollection",
            "features": [f for f in prep_d.features["features"] if f["properties"]["tile_id"] == tile_b.tile_id]}
    folder_b, rec_b = run(prep_d, fc_b, "dry-run tile")
    a, b = _job_numbers(rec_a), _job_numbers(rec_b)
    cells_total = int(prep_d.cells.sum())
    mp_per_cell = b["input_mp"] / cells_of[tile_b.tile_id]
    mp_year = mp_per_cell * cells_total
    dur_job = _linear(a["input_mp"], a["duration_s"], b["input_mp"], b["duration_s"], mp_year)
    wall_job = _linear(a["input_mp"], a["wall_s"], b["input_mp"], b["wall_s"], mp_year)
    cred_job = _linear(a["input_mp"], a["credits"], b["input_mp"], b["credits"], mp_year)
    cred_prop = b["credits"] * mp_year / b["input_mp"]  # proportional upper bound from the tile
    # local processing: read + indices of the calibration tile, scaled to tiles x years
    res_b = C.load_year(folder_b, y)
    t0 = time.perf_counter()
    bands, _ = C.read_tile(res_b, tile_b, prep_d.area.grid)
    compute_indices(bands)
    t_tile = time.perf_counter() - t0
    def total(years_n):
        local = t_tile * len(prep_d.tiles) * years_n * 3 / 60  # x3: pairs, outputs, layers re-read
        rnd = math.ceil(years_n / ASSUMED_PARALLEL_JOBS)
        return rnd * (wall_job or 0) / 60, local

    oe_min, local_min = total(n_years)
    total_min = oe_min + local_min
    oe2, local2 = total(2)
    est = {
        "district": district, "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "years": n_years, "year_range": list(args.year_range), "season": list(args.season_t),
        "domain_km2": round(prep_d.domain_km2, 1), "domain_cells": cells_total, "tiles": len(prep_d.tiles),
        "sample_uz_test_zaamin": a, "calibration_tile": {"tile_id": tile_b.tile_id, "cells": cells_of[tile_b.tile_id], **b},
        "input_mp_per_year": round(mp_year, 1),
        "per_year_job": {"duration_s": round(dur_job or 0), "wall_s": round(wall_job or 0),
                         "credits": round(cred_job or 0, 1), "credits_proportional": round(cred_prop, 1)},
        "assumed_parallel_jobs": ASSUMED_PARALLEL_JOBS,
        "estimate": {"openeo_minutes": round(oe_min, 1), "local_minutes": round(local_min, 1),
                     "total_minutes": round(total_min, 1),
                     "credits": round(n_years * (cred_job or 0), 1),
                     "credits_upper": round(n_years * max(cred_job or 0, cred_prop), 1)},
        "estimate_period_only": {"years": 2, "openeo_minutes": round(oe2, 1), "local_minutes": round(local2, 1),
                                 "total_minutes": round(oe2 + local2, 1), "credits": round(2 * (cred_job or 0), 1),
                                 "credits_upper": round(2 * max(cred_job or 0, cred_prop), 1)},
        "limit_minutes": config.C4_MAX_DISTRICT_MINUTES,
        "method": "per-year job time and credits interpolated linearly in input megapixels between the "
                  "uz_test_zaamin job and one district tile; input megapixels scale with domain cells; "
                  f"{ASSUMED_PARALLEL_JOBS} jobs assumed at once; local time from reading one tile, x3.",
    }
    est["over_limit"] = total_min > config.C4_MAX_DISTRICT_MINUTES
    est["over_limit_period_only"] = oe2 + local2 > config.C4_MAX_DISTRICT_MINUTES
    # Second estimate from whole-district jobs already run (small calibration jobs are dominated by the
    # fixed start-up time of a batch job, so a linear extrapolation from them can be far off).
    jobs = _district_jobs(args.season_t, range(args.year_range[0], args.year_range[1] + 1))
    if jobs:
        # wall = c + r * MP through the uz_test_zaamin job; r = the slowest district job (conservative)
        r = max((j["wall_s"] - a["wall_s"]) / (j["input_mp"] - a["input_mp"]) for j in jobs)
        c = max(a["wall_s"] - r * a["input_mp"], 0.0)
        wall_m = c + r * mp_year
        cred_m = max(j["credits"] / j["input_mp"] for j in jobs if j["credits"] is not None) * mp_year

        def total_m(years_n):
            return math.ceil(years_n / ASSUMED_PARALLEL_JOBS) * wall_m / 60 + local_min * years_n / n_years

        est["measured"] = {
            "jobs": jobs, "per_year_job": {"wall_s": round(wall_m), "credits": round(cred_m, 1)},
            "estimate": {"total_minutes": round(total_m(n_years), 1), "credits": round(n_years * cred_m, 1)},
            "estimate_period_only": {"total_minutes": round(total_m(2), 1), "credits": round(2 * cred_m, 1)},
            "method": "wall = c + r * input MP, r from the slowest whole-district job (any district) against the "
                      "uz_test_zaamin job; credits proportional to input MP at the highest rate seen",
        }
        est["calibration_over_limit"] = {"all": est["over_limit"], "period": est["over_limit_period_only"]}
        est["over_limit"] = total_m(n_years) > config.C4_MAX_DISTRICT_MINUTES
        est["over_limit_period_only"] = total_m(2) > config.C4_MAX_DISTRICT_MINUTES
        est["estimate_used"] = "measured"
    else:
        est["estimate_used"] = "calibration"
    out = config.C4_RESULTS_DIR / district
    out.mkdir(parents=True, exist_ok=True)
    (out / "dry_run.json").write_text(json.dumps(est, indent=1), encoding="utf-8")
    e = est["estimate"]
    print(f"\nDry run for {district} ({n_years} years, domain {est['domain_km2']} km2 in {len(prep_d.tiles)} tiles)")
    print(f"  sample uz_test_zaamin {y}: {a['input_mp']} MP, {a['duration_s']} s on the backend, "
          f"{a['wall_s']} s wall, {a['credits']} credits")
    print(f"  district tile {tile_b.tile_id} {y}: {b['input_mp']} MP, {b['duration_s']} s on the backend, "
          f"{b['wall_s']} s wall, {b['credits']} credits")
    print(f"  per year: ~{mp_year:.0f} MP -> ~{(wall_job or 0) / 60:.1f} min wall, ~{cred_job or 0:.0f} credits "
          f"(proportional bound {cred_prop:.0f})")
    print(f"  estimate: openEO {e['openeo_minutes']} min + local {e['local_minutes']} min = {e['total_minutes']} min; "
          f"credits ~{e['credits']} (up to {e['credits_upper']})")
    e2 = est["estimate_period_only"]
    print(f"  only the {args.year_range[0]}->{args.year_range[1]} pair: {e2['total_minutes']} min, credits ~{e2['credits']}")
    if "measured" in est:
        m = est["measured"]
        print(f"  from {len(m['jobs'])} whole-district job(s) already run: ~{m['per_year_job']['wall_s'] / 60:.1f} min "
              f"and ~{m['per_year_job']['credits']} credits per year -> all pairs {m['estimate']['total_minutes']} min "
              f"(~{m['estimate']['credits']} credits), only {args.year_range[0]}->{args.year_range[1]} "
              f"{m['estimate_period_only']['total_minutes']} min (~{m['estimate_period_only']['credits']} credits)")
    lim = config.C4_MAX_DISTRICT_MINUTES
    print(f"  using the {est['estimate_used']} estimate: all pairs "
          + ("OVER" if est["over_limit"] else "within") + f" the limit of {lim:g} min; period only "
          + ("OVER" if est["over_limit_period_only"] else "within") + " the limit.")
    _ = np  # keep the import local to the dry run
    return est


# --------------------------------------------------------------------------- full run
def _code_version() -> dict:
    """Commit of the checkout and whether ml/pipeline has uncommitted changes (None when git is not available)."""
    import subprocess

    def git(*a):
        return subprocess.run(["git", "-C", str(config.ML_DIR.parent), *a], capture_output=True, text=True,
                              check=True, timeout=60).stdout.strip()

    try:
        return {"commit": git("rev-parse", "HEAD"), "pipeline_dirty": bool(git("status", "--porcelain", "--", "ml/pipeline"))}
    except (OSError, subprocess.SubprocessError):
        return {"commit": None, "pipeline_dirty": None}


def _series_key(args, comps, prep) -> dict:
    """Everything the cached pair masks depend on: parameters, area/grid and the exact composites
    (cache folder, which encodes area, collection, SCL classes, cloud limit, backend and cube version,
    plus the ids of the jobs that produced the files)."""
    comp = {}
    for y, r in comps.items():
        try:
            folder = r.folder.relative_to(config.C4_CACHE_DIR).as_posix()
        except ValueError:
            folder = r.folder.as_posix()
        comp[str(y)] = {"folder": folder, "files": sorted(f["file"] for f in r.meta["files"]),
                        "jobs": sorted(str((j.get("job") or {}).get("id")) for j in r.meta["jobs"])}
    return {"min_patch_ha": args.min_patch_ha, "threshold": config.DNDVI_THRESHOLD, "season": list(args.season_t),
            "years": list(args.year_range), "pairs": args.pairs, "composites": comp,
            "area_key": prep.area.key(), "grid": [prep.area.grid.width, prep.area.grid.height],
            "connectivity": config.PATCH_CONNECTIVITY, "domain_buffer_m": config.C4_DOMAIN_BUFFER_M,
            "domain_cell_m": config.C4_DOMAIN_CELL_M, "dndvi_normalise": config.C4_DNDVI_NORMALISE,
            "background_bin": config.C4_BACKGROUND_BIN,
            "forest_mask": {"union_before_2021": config.C4_MASK_UNION_BEFORE_2021, "filter": config.C4_FOREST_FILTER,
                            "min_patch_ha": config.C4_FOREST_MIN_PATCH_HA, "connectivity": config.C4_FOREST_CONNECTIVITY,
                            "farm_dist_m": config.C4_FOREST_FARM_DIST_M,
                            "farm_classes": list(config.C4_FOREST_FARM_CLASSES)},
            "version": 4}


def _load_series(out: Path, key: dict, pairs):
    import numpy as np
    import rasterio

    from .c4.series import Series

    meta = out / "series_meta.json"
    if not meta.exists():
        return None
    m = json.loads(meta.read_text(encoding="utf-8"))
    if m.get("key") != key:
        return None
    arrs = {}
    for name in ("raw", "decidable", "loss"):
        with rasterio.open(out / f"pairs_{name}.tif") as src:
            arrs[name] = src.read(1)
    npz = np.load(out / "series_values.npz")
    values = {p.idx: tuple(npz[f"{k}{p.idx}"] for k in "fdnb" if f"{k}{p.idx}" in npz.files) for p in pairs}
    return Series(pairs, arrs["raw"], arrs["decidable"], arrs["loss"], key["min_patch_ha"], key["threshold"], values,
                  {int(k): v for k, v in m["plausibility"].items()}, {int(k): v for k, v in m["clear_obs"].items()},
                  {int(k): v for k, v in (m.get("background") or {}).items()})


def _save_series(out: Path, key: dict, s, grid) -> None:
    import numpy as np

    from .raster_io import write_geotiff

    desc = "bit i = pair " + ", ".join(f"{p.idx}: {p.pair_id}" for p in s.pairs)
    (out / "series_meta.json").unlink(missing_ok=True)  # an interrupted save must not leave a matching key
    for name, arr in (("raw", s.raw), ("decidable", s.decidable), ("loss", s.loss)):
        write_geotiff(out / f"pairs_{name}.tif", [arr], grid, names=[f"pairs_{name}"], tags={"bits": desc})
    np.savez_compressed(out / "series_values.npz", **{f"{k}{p.idx}": v for p in s.pairs
                                                     for k, v in zip("fdnb", s.values[p.idx])})
    (out / "series_meta.json").write_text(json.dumps(
        {"key": key, "pairs": [p.__dict__ for p in s.pairs], "bits": desc,
         "plausibility": s.plausibility, "clear_obs": s.clear_obs, "background": s.background}, indent=1),
        encoding="utf-8")


def run_area(args, path: Path, kind: str, out_name: str) -> dict:
    import numpy as np

    from .c4 import ancillary
    from .c4.composites import fetch_years, season_period
    from .c4.dating import date_loss, make_pairs
    from .c4.outputs import (Context, dated_layer, feature_errors, period_layer, summary_rows, write_layers,
                             write_rasters, write_summary)
    from .c4.prepare import prepare
    from .c4.series import run_series
    from .result import build_result, shape_errors

    t_start = time.perf_counter()
    code = _code_version()  # at the start: the code this run loaded
    timings = {}
    out = config.C4_RESULTS_DIR / out_name
    old = out / "series_meta.json"
    if old.exists():
        ok = json.loads(old.read_text(encoding="utf-8"))["key"]
        fm = ok.get("forest_mask")
        if fm is not None and bool(fm.get("filter")) != bool(config.C4_FOREST_FILTER):
            raise PipelineError(f"{out} holds a run {'with' if fm.get('filter') else 'without'} the forest-context "
                                "filter; refusing to overwrite it with the other kind (use another --out-name)")
        if "dndvi_normalise" in ok and bool(ok["dndvi_normalise"]) != bool(config.C4_DNDVI_NORMALISE):
            raise PipelineError(f"{out} holds a run {'with' if ok['dndvi_normalise'] else 'without'} dNDVI "
                                "normalisation; refusing to overwrite it with the other kind (use another --out-name)")
    out.mkdir(parents=True, exist_ok=True)
    if kind == "district" and not args.allow_long:
        dr = config.C4_RESULTS_DIR / Path(path).stem / "dry_run.json"  # the dry run writes to <district>/
        if not dr.exists():
            raise PipelineError(f"No dry-run estimate for {Path(path).stem}; run with --dry-run first (or --allow-long).")
        est = json.loads(dr.read_text(encoding="utf-8"))
        if est.get("year_range") != list(args.year_range) or est.get("season") != list(args.season_t):
            raise PipelineError(f"The dry-run estimate in {dr} is for years {est.get('year_range')} and season "
                                f"{est.get('season')}, not {list(args.year_range)} / {list(args.season_t)}; "
                                "run --dry-run again with the same --years and --season (or pass --allow-long).")
        key = "estimate" if args.pairs == "all" else "estimate_period_only"
        if est.get("over_limit" if args.pairs == "all" else "over_limit_period_only", True):
            raise PipelineError(f"Dry-run estimate for {out_name} ({args.pairs} pairs) is "
                                f"{(est.get(key) or {}).get('total_minutes')} min, over "
                                f"{config.C4_MAX_DISTRICT_MINUTES:g} min; pass --allow-long to run anyway.")
    t = time.perf_counter()
    prep = prepare(path, kind)
    timings["prepare_s"] = round(time.perf_counter() - t, 1)
    y0, y1 = args.year_range
    years = list(range(y0, y1 + 1)) if args.pairs == "all" else [y0, y1]
    pairs = make_pairs(y0, y1, annual=args.pairs == "all")
    t = time.perf_counter()
    from .c4.composites import _manifest, year_dir

    jobs_before = {str((j.get("job") or {}).get("id")) for y in years
                   for j in _manifest(year_dir(prep.area, y, args.season_t))["jobs"]}
    comps = fetch_years(prep.area, prep.features, years, args.season_t, non_interactive=not args.interactive)
    timings["composites_s"] = round(time.perf_counter() - t, 1)
    if args.fetch_only:
        new = [j for r in comps.values() for j in r.meta["jobs"] if str((j.get("job") or {}).get("id")) not in jobs_before]
        cr = sum((j.get("job") or {}).get("costs") or 0 for j in new)
        log.info("%s: composites of %d years cached (%d new job(s), %s credits, %.1f min); --fetch-only: stopping",
                 out_name, len(comps), len(new), cr, timings["composites_s"] / 60)
        return {"fetch_only": True, "jobs_this_run": len(new), "credits_this_run": cr, "timings": timings}
    t = time.perf_counter()
    key = _series_key(args, comps, prep)
    series = _load_series(out, key, pairs)
    if series is None:
        series = run_series(prep, comps, pairs, args.min_patch_ha)
        _save_series(out, key, series, prep.area.grid)
    else:
        log.info("series: reusing the finished pairs in %s", out)
    timings["series_s"] = round(time.perf_counter() - t, 1)

    forest_any = prep.forest(2020) | prep.forest(2021)
    never = forest_any & prep.domain & (series.decidable == 0)
    lossyear = date_loss(series.loss, pairs, nodata=~prep.area_mask | never)
    name = prep.area.name if kind == "aoi" else out_name

    t = time.perf_counter()
    w, s, e, n = prep.area.geometry_wgs84.bounds
    pad = 0.02  # degrees, about 1.7-2.2 km: hotspots within 1 km and roads within 200 m of edge polygons
    bbox_wgs = (w - pad, s - pad, e + pad, n + pad)
    first, last = season_period(y0, args.season_t), season_period(y1, args.season_t)
    hotspots = ancillary.firms_hotspots(bbox_wgs, first.start, last.end, prep.area.epsg, enabled=not args.no_firms)
    roads = ancillary.osm_roads(bbox_wgs, prep.area.epsg, enabled=not args.no_osm)
    units, unit_note = ([], "OSM disabled") if args.no_osm else ancillary.osm_protected_areas(bbox_wgs, prep.area.epsg)
    units = [u for u in units if u.geometry_utm.intersects(prep.area.geometry_utm)]
    timings["ancillary_s"] = round(time.perf_counter() - t, 1)

    t = time.perf_counter()
    ctx = Context(prep, series, args.season_t, hotspots, roads)
    # the long pair; a run over two consecutive years has only one (annual) pair, which then plays its part
    long_pair = next((p for p in pairs if p.kind == "period"), None) or (pairs[0] if len(pairs) == 1 else None)
    dated = dated_layer(ctx, lossyear)
    for f in dated["features"]:
        f["properties"]["district"] = name
    long_fc = period_layer(ctx, lossyear, long_pair) if long_pair else {"type": "FeatureCollection", "features": []}
    for f in long_fc["features"]:
        f["properties"]["district"] = name
    bad = [e for f in dated["features"][:2000] + long_fc["features"][:2000] for e in feature_errors(f)]
    if bad:
        raise RuntimeError(f"loss GeoJSON does not match its schema: {bad[:5]}")
    (out / f"loss_{name}.geojson").write_text(json.dumps(dated), encoding="utf-8")
    long_name = f"loss_{y0}_{y1}_{name}.geojson"
    (out / long_name).write_text(json.dumps(long_fc), encoding="utf-8")
    periods_dir = out / "periods"
    periods_dir.mkdir(exist_ok=True)
    for p in pairs:
        if p.kind == "annual":
            fc = {"type": "FeatureCollection",
                  "features": [f for f in dated["features"] if f["properties"]["year"] == p.after]}
            (periods_dir / f"loss_{p.pair_id}.geojson").write_text(json.dumps(fc), encoding="utf-8")
    rows = summary_rows(dated, long_fc, long_pair, units, unit_note, prep.area.grid)
    write_summary(out / f"summary_{name}.csv", rows)
    rasters = write_rasters(out, prep, lossyear, name)
    url_prefix = f"challenge4/{out_name}"
    layers, bounds = write_layers(out, ctx, comps, lossyear, url_prefix)
    timings["outputs_s"] = round(time.perf_counter() - t, 1)

    g = prep.area.grid
    px_ha = g.pixel_area_m2 / 1e4
    base = f"{config.LAYERS_URL_PREFIX}/{url_prefix}"
    periods = []
    for p in pairs:
        forest_ha = float(prep.forest(p.mask_year).sum()) * px_ha
        if p.kind == "annual":
            loss_ha = float((lossyear == p.after).sum()) * px_ha
            purl = f"{base}/periods/loss_{p.pair_id}.geojson"
        else:
            loss_ha = float(((series.loss >> p.idx) & 1).sum()) * px_ha
            purl = f"{base}/{long_name}"
        pb, pa = season_period(p.before, args.season_t).label, season_period(p.after, args.season_t).label
        periods.append({
            "id": p.pair_id, "kind": p.kind, "year": p.after if p.kind == "annual" else None,
            "period_before": pb, "period_after": pa,
            "forest_mask": "ESA " + config.baseline_mask_label(p.mask_year),
            "stats": {"forest_area_ha": round(forest_ha, 2), "loss_area_ha": round(loss_ha, 2),
                      "loss_percent": round(loss_ha / forest_ha * 100, 3) if forest_ha else 0.0},
            "layers": {"before_rgb": layers["urls"][f"rgb_{p.before}"], "after_rgb": layers["urls"][f"rgb_{p.after}"],
                       "loss_mask": layers["urls"][f"loss_{p.pair_id}"], "bounds": bounds},
            "polygons_url": purl,
        })
    top = next(pp for pp in periods if pp["id"] == long_pair.pair_id) if long_pair else periods[-1]
    polys = {"type": "FeatureCollection", "features": [
        {**f, "properties": {"area_ha": f["properties"]["area_ha"], "cause": f["properties"]["presumed_cause"],
                             "became": None, "confidence": None, **f["properties"]}}
        for f in long_fc["features"]]}
    credits = sum((j.get("job") or {}).get("costs") or 0 for r in comps.values() for j in r.meta["jobs"])
    new_jobs = [j for r in comps.values() for j in r.meta["jobs"] if str((j.get("job") or {}).get("id")) not in jobs_before]
    credits_now = sum((j.get("job") or {}).get("costs") or 0 for j in new_jobs)
    warnings = []
    if not hotspots.checked:
        warnings.append(f"Fire hotspots not checked ({hotspots.note}): presumed causes rely on dNBR only.")
    if not roads.checked:
        warnings.append(f"Roads not checked ({roads.note}): the logging rule used the shape condition only, and "
                        "the construction signal is unknown (null) wherever NDBI rose by 0.10 or more.")
    notes = [
        "presumed_cause is a rule-based guess from spectral change, shape, roads and fire hotspots; no field data.",
        "Loss year = after-year of the first July-August pair with loss; month is not dated.",
        "Global tree-cover masks under-detect open juniper (archa) woodland; loss outside the mask is not mapped.",
        "Terrain shadows on steep north-facing slopes are not corrected.",
    ]
    if args.pairs == "period":
        msg = (f"Only the {y0}->{y1} pair was run (--pairs period): annual pairs were not computed, so no loss "
               "is dated (year null, dating 'undated', loss_year value 1).")
        notes.insert(1, msg)
        warnings.append(msg)
    summary = {"by_year": [r for r in rows if r["group"] == "district" and r["presumed_cause"] == "all"],
               "by_cause": [r for r in rows if r["group"] == "district" and r["year"] == "all"]}
    extra = {
        "periods": periods,
        "area": {"name": name, "kind": kind, "area_km2": round(prep.area.area_km2, 1),
                 "domain_km2": round(prep.domain_km2, 1), "epsg": g.epsg, "source": prep.area.properties.get("source")},
        "downloads": {"loss_geojson": f"{base}/loss_{name}.geojson", "loss_period_geojson": f"{base}/{long_name}",
                      "tree_cover_tif": f"{base}/{rasters['tree_cover'].name}",
                      "loss_year_tif": f"{base}/{rasters['loss_year'].name}",
                      "summary_csv": f"{base}/summary_{name}.csv", "loss_year_png": layers["urls"]["loss_year"]},
        "summary": summary, "legend": {"loss_year": layers["meta"]["legend_loss_year"]}, "notes": notes,
    }
    params = {"dndvi_threshold": config.DNDVI_THRESHOLD, "min_patch_ha": args.min_patch_ha,
              "patch_connectivity": config.PATCH_CONNECTIVITY, "season": "/".join(args.season_t),
              "forest_mask": {"before_2021": config.baseline_mask_label(2020), "from_2021": config.baseline_mask_label(2021)},
              "dndvi_normalise": config.C4_DNDVI_NORMALISE,
              "dndvi_background": {p.pair_id: (series.background.get(p.idx) or {}).get("median_dndvi") for p in pairs},
              "composite": "backend per-pixel median of SCL-clear observations (openEO CDSE)",
              "scl_invalid_classes": list(config.SCL_INVALID_CLASSES), "layer_pixel_m": layers["meta"]["pixel_m"]}
    result = build_result(run_id=url_prefix, aoi_id=name, period_before=top["period_before"],
                          period_after=top["period_after"], forest_area_ha=top["stats"]["forest_area_ha"],
                          loss_area_ha=top["stats"]["loss_area_ha"], polygons=polys, bounds=bounds,
                          model_version=config.MODEL_VERSION, model_params=params, warnings=warnings, extra=extra)
    result["job_id"] = f"challenge4_{out_name}"
    result["layers"] = top["layers"]
    if errs := shape_errors(result):
        raise RuntimeError(f"result.json does not match the contract: {errs[:5]}")
    (out / "result.json").write_text(json.dumps(result), encoding="utf-8")
    run_meta = {
        "area": name, "kind": kind, "years": [y0, y1], "pairs": args.pairs, "season": list(args.season_t), "min_patch_ha": args.min_patch_ha,
        "domain_km2": round(prep.domain_km2, 1), "tiles": len(prep.tiles),
        "openeo": {"jobs": sum(len(r.meta["jobs"]) for r in comps.values()), "credits": credits,
                   "jobs_this_run": len(new_jobs), "credits_this_run": credits_now,
                   "note": "jobs/credits = every job behind the composites used, also from earlier runs",
                   "per_year": {y: [_job_numbers(j) for j in r.meta["jobs"]] for y, r in comps.items()}},
        "timings": {**timings, "total_s": round(time.perf_counter() - t_start, 1)},
        "composite_plausibility": series.plausibility, "clear_observations": series.clear_obs,
        "dndvi_normalise": config.C4_DNDVI_NORMALISE,
        "dndvi_background": {p.pair_id: series.background.get(p.idx) for p in pairs},
        "firms_checked": hotspots.checked, "firms_note": hotspots.note, "roads_checked": roads.checked,
        "roads_note": roads.note, "forest_units": [u.name for u in units], "forest_units_note": unit_note,
        "undated_pixels": int((lossyear == config.C4_LOSSYEAR_UNDATED).sum()),
        "undated_ha": round(float((lossyear == config.C4_LOSSYEAR_UNDATED).sum()) * px_ha, 2),
        "polygons_dated_layer": len(dated["features"]), "polygons_period_layer": len(long_fc["features"]),
        "warnings": warnings, "code": code,
        "finished_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    (out / "run.json").write_text(json.dumps(run_meta, indent=1), encoding="utf-8")
    log.info("%s: %d dated polygons, %d in %d-%d, undated %.2f ha; %.1f min; openEO credits this run %s "
             "(all composites used: %s)", name, len(dated["features"]), len(long_fc["features"]), y0, y1,
             run_meta["undated_ha"], run_meta["timings"]["total_s"] / 60, credits_now, credits)
    _ = np
    return run_meta


def main(argv=None) -> int:
    args = parse_args(argv)
    saved = config.C4_FOREST_FILTER, config.C4_DNDVI_NORMALISE
    if args.no_forest_filter:
        config.C4_FOREST_FILTER = False
    if args.raw_dndvi:
        config.C4_DNDVI_NORMALISE = False
    try:
        return _main(args)
    finally:
        config.C4_FOREST_FILTER, config.C4_DNDVI_NORMALISE = saved


def _main(args) -> int:
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("openeo", "rasterio", "fiona", "pyogrio"):
        logging.getLogger(noisy).setLevel(logging.DEBUG if args.verbose else logging.WARNING)
    # never DEBUG: urllib3 logs every request path, and the FIRMS API carries its key in the path
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    from .c4.prepare import area_path

    try:
        if args.aoi is not None:
            path, kind = area_path(aoi=args.aoi)
            run_area(args, path, kind, args.out_name or f"aoi_{Path(args.aoi).stem}")
            return 0
        districts = config.C4_DISTRICTS if args.district == "all" else (args.district,)
        for d in districts:
            if args.dry_run:
                dry_run(args, d)
            else:
                run_area(args, *area_path(d), args.out_name or d)
    except PipelineError as exc:
        log.error("%s", exc)
        return 2
    except KeyboardInterrupt:
        log.error("interrupted")
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
