"""Run both models on the evaluation AOIs (Level 2 and the Level 1 label-sheet AOIs).

    python -m training.run_aois --level 2          # ml/aois/ca_*.geojson, periods from their properties
    python -m training.run_aois --level 1          # config.LEVEL1_AOIS

Each AOI and model becomes one pipeline run `data/results/<aoi>__<model>/` with
--evaluate (Hansen). An existing run with the same periods and model version is
reused unless --force. Sentinel-2 downloads are cached, so the second model
costs no download.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from pipeline import config
from pipeline.errors import PipelineError

log = logging.getLogger("training.run_aois")


def run_id(aoi_name: str, model: str) -> str:
    return f"{aoi_name}__{model}"


def level2_aois(aois_dir: Path = config.AOIS_DIR) -> list[tuple[Path, str, str]]:
    out = []
    for path in sorted(aois_dir.glob("ca_*.geojson")):
        props = json.loads(path.read_text(encoding="utf-8-sig"))["properties"]
        out.append((path, props["period_before"], props["period_after"]))
    return out


def level1_aois(aois_dir: Path = config.AOIS_DIR) -> list[tuple[Path, str, str]]:
    return [(aois_dir / f"{name}.geojson", b, a) for name, (b, a) in config.LEVEL1_AOIS.items()]


def expected_version(model: str, rf_version: str) -> str:
    return config.MODEL_VERSION if model == "threshold" else rf_version


def ensure_run(aoi: Path, before: str, after: str, model: str, rf_version: str = config.RF_VERSION,
               force: bool = False, interactive: bool = True, results_dir: Path = config.RESULTS_DIR) -> Path:
    """Results folder of `model` on `aoi` for the two periods; runs the pipeline if needed."""
    from pipeline.run import main as run_main

    rid = run_id(aoi.stem, model)
    out = results_dir / rid
    res = out / "result.json"
    if res.exists() and not force:
        r = json.loads(res.read_text(encoding="utf-8"))
        same = (r["period_before"], r["period_after"], r["model"]["version"]) == (
            before, after, expected_version(model, rf_version)) and (out / "metrics.json").exists()
        if same and model == "rf":
            # Same version name is not enough: the saved model may have been retrained.
            from pipeline.models.rf import artifact_paths, model_sha256

            same = r["model"]["params"].get("model_sha256") == model_sha256(artifact_paths(rf_version)[0])
        if same:
            log.info("reusing %s", out)
            return out
    argv = ["--aoi", str(aoi), "--before", before, "--after", after, "--source", "copernicus", "--evaluate",
            "--model", model, "--rf-version", rf_version, "--run-id", rid, "--overwrite",
            "--interactive" if interactive else "--non-interactive"]
    if run_main(argv) != 0:
        raise PipelineError(f"pipeline run {rid} failed")
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Run both models on evaluation AOIs.")
    p.add_argument("--level", type=int, choices=(1, 2), required=True)
    p.add_argument("--models", nargs="+", choices=config.MODEL_CHOICES, default=list(config.MODEL_CHOICES))
    p.add_argument("--rf-version", default=config.RF_VERSION)
    p.add_argument("--force", action="store_true", help="rerun even if a matching run exists")
    p.add_argument("--non-interactive", action="store_true", help="never start a CDSE browser login")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
    aois = level2_aois() if args.level == 2 else level1_aois()
    failed = []
    for aoi, before, after in aois:
        for model in args.models:
            try:
                ensure_run(aoi, before, after, model, args.rf_version, args.force, not args.non_interactive)
            except PipelineError as exc:
                log.error("%s / %s: %s", aoi.stem, model, exc)
                failed.append(run_id(aoi.stem, model))
    if failed:
        print(f"error: failed runs: {', '.join(failed)}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
