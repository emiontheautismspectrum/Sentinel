r"""Copy the final Challenge 4 deliverables of both districts into outputs/challenge4/ (versioned).

    python tools/package_c4_outputs.py [--dry-run] [--limit-mb 50]

Per district, from data/results/challenge4/<district>/: loss GeoJSONs (dated layer, the
2018->2025 pair, one per pair in periods/), summary CSV, result.json, the PNG layers
(layers/*.png) and the tree_cover / loss_year GeoTIFFs. --dry-run only prints the sizes.
If the total is over --limit-mb, GeoTIFFs that are not yet DEFLATE-compressed and tiled are
rewritten that way; nothing is left out (PNG, GeoJSON, CSV, JSON and the GeoTIFFs are kept),
and the README states the size by file type and whether the total is still over the limit.
Every run must record (run.json "code") the commit it ran from, with no uncommitted change in
ml/pipeline, and ml/pipeline must be unchanged from that commit to HEAD. Writes
outputs/challenge4/README.md with the file list, CRS, units, runs and that commit.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ML = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ML))

from pipeline import config  # noqa: E402

REPO = ML.parent
DEST = REPO / "outputs" / "challenge4"


def files_of(d: str) -> list[tuple[Path, str]]:
    src = config.C4_RESULTS_DIR / d
    out = [(src / f"loss_{d}.geojson", f"loss_{d}.geojson"),
           (src / f"loss_2018_2025_{d}.geojson", f"loss_2018_2025_{d}.geojson"),
           (src / f"summary_{d}.csv", f"summary_{d}.csv"), (src / "result.json", "result.json"),
           (src / f"tree_cover_{d}.tif", f"tree_cover_{d}.tif"), (src / f"loss_year_{d}.tif", f"loss_year_{d}.tif")]
    out += [(p, f"periods/{p.name}") for p in sorted((src / "periods").glob("*.geojson"))]
    out += [(p, f"layers/{p.name}") for p in sorted((src / "layers").glob("*.png"))]
    missing = [str(p) for p, _ in out if not p.exists()]
    if missing:
        raise SystemExit(f"missing deliverables: {missing}")
    return out


def _by_type(paths) -> dict:
    out: dict = {}
    for p in paths:
        k = {".tif": "GeoTIFF", ".png": "PNG", ".geojson": "GeoJSON"}.get(p.suffix, "CSV/JSON")
        out[k] = out.get(k, 0) + p.stat().st_size
    return out


def _mb(by_type: dict) -> str:
    parts = ", ".join(f"{k} {v / 1e6:.1f}" for k, v in sorted(by_type.items(), key=lambda kv: -kv[1]))
    return f"{sum(by_type.values()) / 1e6:.1f} MB ({parts} MB)"


def _git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, check=True).stdout.strip()


def _tif_ok(path: Path) -> bool:
    import rasterio

    with rasterio.open(path) as s:
        return (s.profile.get("compress") or "").lower() == "deflate" and bool(s.profile.get("tiled"))


def _recompress(src: Path, dst: Path) -> None:
    import rasterio

    with rasterio.open(src) as s:
        prof = s.profile | {"compress": "deflate", "tiled": True, "blockxsize": 512, "blockysize": 512}
        with rasterio.open(dst, "w", **prof) as o:
            o.write(s.read())
            o.update_tags(**s.tags())
            for i in range(1, s.count + 1):
                o.set_band_description(i, s.descriptions[i - 1])
                o.update_tags(i, **s.tags(i))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit-mb", type=float, default=50.0)
    ap.add_argument("--replace", action="store_true", help="overwrite existing outputs/challenge4/<district>/")
    a = ap.parse_args(argv)
    plan = {d: files_of(d) for d in config.C4_DISTRICTS}
    print(f"total {_mb(_by_type(p for fs in plan.values() for p, _ in fs))} in {sum(len(f) for f in plan.values())} files")
    if a.dry_run:
        return 0
    over = sum(p.stat().st_size for fs in plan.values() for p, _ in fs) > a.limit_mb * 1e6
    bad = [p for fs in plan.values() for p, _ in fs if p.suffix == ".tif" and not _tif_ok(p)] if over else []
    # the code: every run records the commit it ran from; ml/pipeline must be clean then and unchanged since
    if _git("status", "--porcelain", "--", "ml/pipeline"):
        raise SystemExit("ml/pipeline has uncommitted changes; commit before packaging")
    runs, commits = {}, set()
    for d in plan:
        run = json.loads((config.C4_RESULTS_DIR / d / "run.json").read_text(encoding="utf-8"))
        code = run.get("code") or {}
        if not code.get("commit") or code.get("pipeline_dirty") is not False:
            raise SystemExit(f"{d}: run.json does not show a clean committed ml/pipeline ({code}); rerun the district")
        if subprocess.run(["git", "-C", str(REPO), "diff", "--quiet", code["commit"], "HEAD", "--", "ml/pipeline"]).returncode:
            raise SystemExit(f"{d}: ml/pipeline changed after the run's commit {code['commit'][:7]}; rerun the district")
        runs[d] = run
        commits.add(code["commit"][:7])
    existing = [DEST / d for d in plan if (DEST / d).exists()]
    if existing and not a.replace:
        raise SystemExit(f"{', '.join(map(str, existing))} exist; pass --replace to overwrite (git keeps the old version)")
    for d, fs in plan.items():
        target = DEST / d
        if target.exists():
            shutil.rmtree(target)  # only with --replace; the previous version stays in git history
        for src, rel in fs:
            dst = target / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src in bad:
                _recompress(src, dst)
            else:
                shutil.copy2(src, dst)
    copied = [DEST / d / rel for d, fs in plan.items() for _, rel in fs]
    size = sum(p.stat().st_size for p in copied)
    tif_note = (f"{len(bad)} GeoTIFF(s) rewritten DEFLATE + tiled." if bad else
                "GeoTIFFs copied as produced (already DEFLATE-compressed and tiled).")
    limit_note = (f"Over the {a.limit_mb:g} MB limit; nothing was left out." if size > a.limit_mb * 1e6 else
                  f"Within the {a.limit_mb:g} MB limit.")
    lines = ["# Challenge 4 deliverables (Zaamin and Bostanlyk districts)", "",
             f"Copied from `data/results/challenge4/<district>/` by `ml/tools/package_c4_outputs.py` on "
             f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M UTC}. Pipeline code: commit "
             f"{', '.join(f'`{c}`' for c in sorted(commits))} (recorded by each run at its start, `ml/pipeline/` "
             "clean; unchanged up to the commit of this folder). Method, accuracy and limitations: "
             "`docs/validation.md`, section Challenge 4.", "",
             f"Total size {_mb(_by_type(copied))} (README not counted). {limit_note} {tif_note}", "",
             "| District | Run finished (UTC) | Pairs | FIRMS checked | Roads checked | dNDVI normalised | Files |",
             "|---|---|---|---|---|---|---|"]
    for d, fs in plan.items():
        r = runs[d]
        lines.append(f"| {d} | {r['finished_utc']} | {r['pairs']} | {r['firms_checked']} | {r['roads_checked']} | "
                     f"{r.get('dndvi_normalise')} | {len(fs)} |")
    lines += ["", "## Files (per district folder)", "",
              "| File | Content | CRS | Units / values |", "|---|---|---|---|",
              "| `loss_<d>.geojson` | forest-loss polygons, one per connected region of one loss year (dated layer) "
              "| EPSG:4326 (WGS 84 lon/lat) | `area_ha` hectares (computed in UTM 42N); `year` = after-year of the first "
              "July-August pair with loss, null = undated; `presumed_cause` fire / logging / degradation with "
              "`cause_confidence` and `cause_evidence`; `mean_dndvi` (background-normalised when dNDVI normalised = "
              "True), `mean_dnbr`, `mean_dndbi` unitless index differences; `firms_count` hotspots within 1 km; "
              "`construction_signal` true / false / null |",
              "| `loss_2018_2025_<d>.geojson` | the mandatory 2018->2025 pair alone | EPSG:4326 | as above; `year` = "
              "most common dated year of its pixels |",
              "| `periods/loss_<y0>_<y1>.geojson` | one layer per pair | EPSG:4326 | as above |",
              "| `summary_<d>.csv` | loss area and polygon count by year x presumed cause, totals, the 2018->2025 "
              "pair, per OSM protected area | - | `area_ha` hectares, `polygons` count |",
              "| `result.json` | result contract 1.1 (`docs/examples/`), summary, legend, notes, params | EPSG:4326 for "
              "geometries | paths under `downloads` / `layers` are the web app's URLs, not paths in this folder |",
              "| `tree_cover_<d>.tif` | uint8, band 1 forest mask of pairs before 2021, band 2 forest mask of pairs "
              "from 2021, band 3 WorldCover 2020 + 2021 tree cover before the forest-context filter | EPSG:32642 "
              "(UTM 42N), 10 m pixels | 1 forest / tree, 0 not, 255 outside the district |",
              "| `loss_year_<d>.tif` | uint16 loss year | EPSG:32642, 10 m | 2019-2025 year of first detection, 1 "
              "undated (only 2018->2025), 0 no loss, 255 no data |",
              "| `layers/*.png` | web layers: `loss_year.png`, `loss_<y0>_<y1>.png` per pair, `rgb_<year>.png` "
              "true colour of each July-August composite | Web Mercator (EPSG:3857) | 8-bit RGBA; pixel size in "
              "`result.json` params `layer_pixel_m` |", ""]
    (DEST / "README.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"written {DEST} ({size / 1e6:.1f} MB); code commit {', '.join(sorted(commits))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
