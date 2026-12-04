"""Command-line entry point.

    python -m pipeline.run --aoi ml/aois/uz_demo_namangan.geojson \
        --before 2023-06-01/2023-08-31 --after 2024-06-01/2024-08-31 \
        --source copernicus --evaluate
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import config
from .aoi import load_aoi
from .errors import PipelineError
from .period import check_order, parse_period, season_warning

log = logging.getLogger("pipeline")


@contextmanager
def staged_output(target: Path, overwrite: bool):
    """Yield a temporary folder next to `target`; move it into place only on success.

    Previous results in `target` are replaced only after the new run finished, so a
    failed run never destroys them. The temporary folder is removed on failure.
    """
    if target.exists() and not overwrite:
        raise PipelineError(f"Output folder {target} already exists; use another --run-id or --overwrite.")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f".{target.name}.partial-{os.getpid()}"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    try:
        yield tmp
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    _publish(tmp, target)


def _publish(tmp: Path, target: Path) -> None:
    """Move the finished staging folder to `target` (keeping the old one until then).

    On Windows a rename fails with PermissionError while another program (Explorer,
    an editor, antivirus) holds a file in the folder. Then the new results stay in
    the staging folder and the error says where they are.
    """
    backup = target.parent / f".{target.name}.old-{os.getpid()}" if target.exists() else None
    try:
        if backup is not None:
            os.replace(target, backup)
    except OSError as exc:
        raise PipelineError(
            f"Could not replace {target} ({exc.__class__.__name__}: {exc.strerror or exc}); previous results are "
            f"unchanged, the new results are in {tmp}. Close programs using the folder and rerun, or move it by hand."
        ) from None
    try:
        os.replace(tmp, target)
    except OSError as exc:
        restored = False
        if backup is not None:
            try:
                os.replace(backup, target)
                restored = True
            except OSError:
                pass
        old = "previous results are unchanged" if restored or backup is None else f"previous results are in {backup}"
        raise PipelineError(
            f"Could not publish results to {target} ({exc.__class__.__name__}: {exc.strerror or exc}); {old}, "
            f"the new results are in {tmp}. Close programs using the folder and rerun, or move it by hand."
        ) from None
    if backup is not None:
        shutil.rmtree(backup, ignore_errors=True)


@contextmanager
def step(name: str):
    t0 = time.perf_counter()
    yield
    log.info("%-34s %7.1f s", name, time.perf_counter() - t0)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m pipeline.run", description="Forest loss detection for one AOI.")
    p.add_argument("--aoi", required=True, help="GeoJSON file with one Polygon in EPSG:4326")
    p.add_argument("--before", required=True, help="period before, YYYY-MM-DD/YYYY-MM-DD")
    p.add_argument("--after", required=True, help="period after, YYYY-MM-DD/YYYY-MM-DD")
    p.add_argument("--source", choices=("copernicus", "local"), default="copernicus")
    p.add_argument("--inputs-dir", type=Path, default=config.INPUTS_DIR, help="folder with GeoTIFFs for --source local")
    p.add_argument(
        "--local-offset", choices=config.LOCAL_OFFSET_CHOICES, default=config.LOCAL_OFFSET_DEFAULT,
        help="--source local: BOA_ADD_OFFSET of the files (0 or -1000), or auto = decide per file from tags and "
             "clear water (default auto)",
    )
    for key in ("before", "after"):
        p.add_argument(
            f"--local-offset-{key}", choices=config.LOCAL_OFFSET_CHOICES, default=None,
            help=f"--source local: like --local-offset, for the '{key}' period only (overrides --local-offset)",
        )
    p.add_argument("--evaluate", action="store_true", help="compare with Hansen GFC and write metrics.json")
    p.add_argument(
        "--allow-old-mask", action="store_true",
        help=f"with --evaluate: accept a 'before' period that starts before the forest mask year ({config.WORLDCOVER_YEAR})",
    )
    p.add_argument(
        "--allow-outside-region", action="store_true",
        help="accept an AOI centroid outside lat 30..50 / lon 50..90 (otherwise refused as likely swapped coordinates)",
    )
    p.add_argument("--update-docs", action="store_true", help="with --evaluate: refresh the table in docs/validation.md")
    p.add_argument(
        "--model", choices=config.MODEL_CHOICES, default=config.MODEL_DEFAULT,
        help=f"threshold = dNDVI baseline; rf = Random Forest from ml/artifacts (default {config.MODEL_DEFAULT})",
    )
    p.add_argument("--rf-version", default=config.RF_VERSION, help="with --model rf: model file ml/artifacts/<version>")
    p.add_argument("--threshold", type=float, default=config.DNDVI_THRESHOLD, help="dNDVI loss threshold (threshold model)")
    p.add_argument("--min-area-ha", type=float, default=config.MIN_PATCH_HA, help="drop patches smaller than this")
    p.add_argument("--run-id", default=None, help="output folder name, letters/digits/_/- (default: <aoi>_<UTC time>)")
    p.add_argument("--overwrite", action="store_true", help="replace an existing output folder with the same run id")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument(
        "--non-interactive", dest="non_interactive", action="store_true", default=None,
        help="never start a browser login; openEO needs OPENEO_AUTH_CLIENT_ID/SECRET (default when stdin is not a TTY)",
    )
    mode.add_argument("--interactive", dest="non_interactive", action="store_false", help="allow the browser login")
    p.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    args = p.parse_args(argv)
    if args.non_interactive is None:
        args.non_interactive = not _stdin_is_tty()
    if args.model != "threshold" and args.threshold != config.DNDVI_THRESHOLD:
        p.error("--threshold applies only to --model threshold")
    if args.update_docs and not args.evaluate:
        p.error("--update-docs needs --evaluate")
    if args.run_id is not None and not _RUN_ID_RE.match(args.run_id):
        p.error("--run-id may contain only letters, digits, '_' and '-' (it becomes a folder name and a URL part)")
    return args


_RUN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,100}$")


def _stdin_is_tty() -> bool:
    """True only for an interactive terminal on stdin.

    On Windows isatty() is also True for NUL (any character device), so there the
    stdin handle must also have a console mode (GetConsoleMode succeeds only for a
    real console).
    """
    try:
        if sys.stdin is None or not sys.stdin.isatty():
            return False
        if os.name == "nt":
            return _windows_console(sys.stdin.fileno())
        return True
    except (AttributeError, ValueError, OSError):  # closed, replaced or detached stdin
        return False


def _windows_console(fd: int) -> bool:
    import ctypes
    import msvcrt
    from ctypes import wintypes

    handle = msvcrt.get_osfhandle(fd)
    mode = wintypes.DWORD()
    return bool(ctypes.windll.kernel32.GetConsoleMode(wintypes.HANDLE(handle), ctypes.byref(mode)))


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9_-]+", "-", text.lower()).strip("-") or "aoi"


def run(args: argparse.Namespace) -> Path:
    """Validate inputs, run all steps into a staging folder, publish it on success.

    Heavy imports live in _run_steps so `--help` and argument errors are instant.
    """
    before_p, after_p = parse_period(args.before, "before"), parse_period(args.after, "after")
    check_order(before_p, after_p)
    if args.evaluate:
        for name, period in (("before", before_p), ("after", after_p)):
            if period.longer_than_months(config.EVAL_MAX_PERIOD_MONTHS):
                raise PipelineError(
                    f"--evaluate needs periods of at most {config.EVAL_MAX_PERIOD_MONTHS} months; "
                    f"--{name} {period.label} is longer (Hansen labels are annual)."
                )
    warnings: list[str] = []
    if msg := season_warning(before_p, after_p):
        log.warning(msg)
        warnings.append(msg)
    from .reference.worldcover import mask_age_warning

    if args.allow_old_mask and not args.evaluate:
        log.warning("--allow-old-mask has no effect without --evaluate (the mask age is only a warning then).")
    if msg := mask_age_warning(before_p):
        if args.evaluate and not args.allow_old_mask:
            raise PipelineError(f"{msg} Refusing --evaluate; pass --allow-old-mask to evaluate anyway.")
        log.warning(msg)
        warnings.append(msg)

    with step("load AOI"):
        aoi = load_aoi(args.aoi, allow_outside_region=args.allow_outside_region)
        aoi_mask = aoi.mask()
    log.info(
        "AOI %s: %.2f km2, EPSG:%d, grid %dx%d px", aoi.name, aoi.area_km2, aoi.epsg, aoi.grid.width, aoi.grid.height
    )
    for msg in aoi.warnings:
        log.warning(msg)
        warnings.append(msg)
    run_id = args.run_id or f"{_slug(aoi.name)}_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    final_dir = config.RESULTS_DIR / run_id
    with staged_output(final_dir, args.overwrite) as out_dir:
        _run_steps(args, aoi, aoi_mask, before_p, after_p, run_id, out_dir, warnings)

    if args.evaluate and args.update_docs:
        from .report import collect_metrics, update_validation_doc

        all_runs = collect_metrics(config.RESULTS_DIR)
        update_validation_doc(all_runs)
        log.info("updated %s with %d run(s)", config.VALIDATION_DOC, len(all_runs))
    log.info("results in %s", final_dir)
    return final_dir


def _run_steps(args, aoi, aoi_mask, before_p, after_p, run_id: str, out_dir: Path, warnings: list[str]) -> None:
    """All processing steps; every file goes to `out_dir` (a staging folder)."""
    import numpy as np

    from .layers import write_layers
    from .models.threshold import detect_loss
    from .postprocess.area import mask_area_ha
    from .postprocess.vectorize import polygonize, to_feature_collection
    from .processing.cloud_mask import valid_observations
    from .processing.composite import check_coverage, median_composite, write_composite
    from .processing.indices import compute_indices
    from .raster_io import write_geotiff
    from .reference.worldcover import landcover
    from .result import build_result, shape_errors

    if args.source == "copernicus":
        from .sources.copernicus import fetch_scenes

        def fetch(period, key):
            return fetch_scenes(aoi, period, non_interactive=args.non_interactive)
    else:
        from .sources.local_files import fetch_scenes as fetch_local
        from .sources.local_files import parse_local_offset

        def fetch(period, key):
            per_period = getattr(args, f"local_offset_{key}")
            flag = f"--local-offset-{key}" if per_period is not None else "--local-offset"
            value = parse_local_offset(per_period if per_period is not None else args.local_offset)
            return fetch_local(aoi, period, args.inputs_dir, local_offset=value, offset_flag=flag)

    composites, inputs_info = {}, {}
    for key, period in (("before", before_p), ("after", after_p)):
        with step(f"fetch {key} ({args.source})"):
            stack = fetch(period, key)
        warnings.extend(stack.warnings)  # already logged by the source
        if key == "after" and stack.input_offset != inputs_info["before"]["input_boa_offset"]:
            # Allowed across processing baseline 04.00 only if each period's offset stands on its own.
            confirmed = {"before": inputs_info["before"]["input_offset_confirmed"], "after": stack.offset_confirmed}
            weak = [k for k, ok in confirmed.items() if not ok]
            if weak:
                raise PipelineError(
                    f"'before' and 'after' inputs use different reflectance scaling (BOA_ADD_OFFSET "
                    f"{inputs_info['before']['input_boa_offset']} vs {stack.input_offset}) and the offset of the "
                    f"{' and '.join(weak)} period is not confirmed (needs metadata plus agreeing values or clear "
                    f"water, or an explicit --local-offset-{weak[0]}); harmonize the inputs first."
                )
            log.info(
                "before/after offsets differ (%d vs %d), each confirmed: each period is harmonized with its own",
                inputs_info["before"]["input_boa_offset"], stack.input_offset,
            )
        with step(f"cloud mask + composite {key}"):
            valid = valid_observations(stack)
            comp = median_composite(stack, valid)
            n_scenes, input_offset = len(stack.dates), stack.input_offset
            offset_confirmed, offset_basis = stack.offset_confirmed, stack.offset_basis
            del stack, valid
            empty_share = check_coverage(comp, aoi_mask)
            write_composite(comp, out_dir, f"composite_{key}")
        composites[key] = comp
        inputs_info[key] = {
            "period": period.label,
            "scenes": n_scenes,
            "input_boa_offset": input_offset,
            "input_offset_confirmed": offset_confirmed,
            "input_offset_basis": offset_basis,
            "aoi_share_without_clear_obs": round(empty_share, 4),
            "median_clear_obs": float(np.median(comp.count[aoi_mask])),
        }
        log.info("%s: %d scenes, %.1f%% of AOI without a clear observation", key, n_scenes, 100 * empty_share)

    with step("indices"):
        idx = {k: compute_indices(c.bands) for k, c in composites.items()}
        for k, ind in idx.items():
            write_geotiff(out_dir / f"indices_{k}.tif", list(ind.values()), aoi.grid, names=list(ind), nodata=float("nan"))

    with step("forest mask (WorldCover 2021)"):
        classes = landcover(aoi.grid)
        forest = classes == config.WORLDCOVER_TREE_CLASS
        write_geotiff(out_dir / "forest_before.tif", [forest & aoi_mask], aoi.grid, names=["forest_before"])

    with step(f"{args.model} model"):
        baseline = detect_loss(idx["before"]["NDVI"], idx["after"]["NDVI"], forest, aoi_mask, args.threshold)
        write_geotiff(out_dir / "dndvi.tif", [baseline.dndvi], aoi.grid, names=["dNDVI"], nodata=float("nan"))
        if args.model == "rf":
            from .models.rf import detect_loss as detect_loss_rf
            from .models.rf import load_model

            model = detect_loss_rf(
                load_model(args.rf_version), composites["before"].bands, composites["after"].bands, forest, aoi_mask
            )
            write_geotiff(out_dir / "loss_probability.tif", [model.prob], aoi.grid, names=["p_loss"],
                          nodata=float("nan"))
        else:
            model = baseline

    with step("vectorize + area"):
        patches = polygonize(model.loss, aoi.grid, args.min_area_ha)
        fc = to_feature_collection(patches, aoi.grid)
        if args.model == "rf":  # polygon confidence = mean predicted probability inside it
            from .models.rf import patch_confidence

            for feat, conf in zip(fc["features"], patch_confidence(model.prob, patches.mask, patches.polygons, aoi.grid)):
                feat["properties"]["confidence"] = conf
        write_geotiff(out_dir / "loss_mask.tif", [patches.mask], aoi.grid, names=["loss"])
        (out_dir / "polygons.geojson").write_text(json.dumps(fc), encoding="utf-8")
    log.info("%d loss patches kept, %d below %.2f ha dropped", len(patches.polygons), patches.dropped, args.min_area_ha)

    with step("map layers"):
        _, bounds = write_layers(composites["before"], composites["after"], patches.mask, out_dir)

    forest_area = mask_area_ha(forest & aoi_mask, aoi.grid)
    params = {
        **model.params,
        "min_patch_ha": args.min_area_ha,
        "patch_connectivity": config.PATCH_CONNECTIVITY,
        "forest_mask": f"ESA WorldCover {config.WORLDCOVER_YEAR} class {config.WORLDCOVER_TREE_CLASS}",
        "composite": "per-pixel median of SCL-clear observations",
        "scl_invalid_classes": list(config.SCL_INVALID_CLASSES),
        "source": args.source,
    }
    result = build_result(
        run_id=run_id,
        aoi_id=aoi.name,
        period_before=before_p.label,
        period_after=after_p.label,
        forest_area_ha=forest_area,
        loss_area_ha=patches.total_area_ha,
        polygons=fc,
        bounds=bounds,
        model_version=model.version,
        model_params=params,
        warnings=warnings,
    )
    if errs := shape_errors(result):  # contract self-check; a failure here is a bug
        raise RuntimeError(f"result.json does not match the contract: {errs}")
    (out_dir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    s = result["stats"]
    log.info("forest %.1f ha, loss %.2f ha (%.3f%%)", s["forest_area_ha"], s["loss_area_ha"], s["loss_percent"])

    if args.evaluate:
        from .reference.hansen import label_coverage, label_years, load_hansen, loss_label
        from .validation import evaluate

        with step("Hansen GFC reference"):
            hansen = load_hansen(aoi.grid)
        with step("validation"):
            y0, y1 = label_years(before_p, after_p)
            label = loss_label(hansen.lossyear, y0, y1)
            coverage, coverage_msg = label_coverage(y0, y1)
            if coverage != "none":  # with no labels at all an all-zero raster would look like "no loss"
                write_geotiff(
                    out_dir / "hansen_loss.tif", [label & aoi_mask], aoi.grid, names=[f"hansen_loss_{y0}_{y1}"]
                )
            metrics = evaluate(
                patches.mask, model.loss, label, forest, aoi_mask, model.decidable, aoi.grid,
                labels_available=coverage != "none",
                decidable_description=("all RF features valid in both periods" if args.model == "rf"
                                       else "NDVI valid in both periods"),
            )
            if coverage != "none":
                from .metrics import objects, tolerant

                domain = model.decidable & forest & aoi_mask
                metrics["tolerant"] = tolerant(patches.mask, label, domain, aoi.grid.pixel_size)
                metrics["objects"] = objects(patches.mask, label, domain, aoi.grid.pixel_size)
            ref_warnings = [coverage_msg] if coverage_msg else []
            tc = hansen.treecover2000 >= config.HANSEN_TREECOVER_MIN
            metrics = {
                "run_id": run_id,
                "aoi_id": aoi.name,
                "aoi_area_km2": round(aoi.area_km2, 3),
                "period_before": before_p.label,
                "period_after": after_p.label,
                "pixel_size_m": config.PIXEL_SIZE_M,
                "model": {"version": model.version, "params": params},
                "inputs": inputs_info,
                "reference": {
                    "dataset": "Hansen/UMD/GLAD Global Forest Change",
                    "version": hansen.version,
                    "access": hansen.access,
                    "loss_years": [y0, y1],
                    "label_rule": f"lossyear in {y0}..{y1} (midpoint years of the two periods, inclusive), nearest-neighbour 30 m -> 10 m",
                    "last_year": config.HANSEN_LAST_YEAR,
                    "label_coverage": coverage,
                    "forest_2000_ha": round(mask_area_ha(tc & aoi_mask, aoi.grid), 2),
                    "forest_2000_rule": f"treecover2000 >= {config.HANSEN_TREECOVER_MIN}%",
                    "warnings": ref_warnings,
                },
                "forest_before_ha": round(forest_area, 2),
                "warnings": list(result.get("warnings", [])),  # same run-level warnings as result.json
                **metrics,
            }
            (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
        for w in ref_warnings:
            log.warning(w)
        log.info(
            "precision %s, recall %s, F1 %s, IoU %s (vs Hansen %d-%d)",
            metrics["precision"], metrics["recall"], metrics["f1"], metrics["iou"], y0, y1,
        )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )
    for noisy in ("openeo", "rasterio", "urllib3", "googleapiclient", "fiona", "pyogrio"):
        logging.getLogger(noisy).setLevel(logging.DEBUG if args.verbose else logging.WARNING)
    try:
        run(args)
    except PipelineError as exc:
        log.error("%s", exc)
        return 2
    except KeyboardInterrupt:
        log.error("interrupted")
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
