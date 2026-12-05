r"""Make an offline HTML label sheet of stratified random reference points for one AOI.

    python ml/tools/make_label_sheet.py --aoi ml/aois/uz_test_zaamin.geojson \
        --before 2021-06-01/2021-08-31 --after 2022-06-01/2022-08-31 --n 100

1. Runs (or reuses) the pipeline with both models (`training.run_aois.ensure_run`).
2. Domain: forest before (WorldCover) inside the AOI where both models could decide.
   Strata: "predicted_loss" = loss of either model (the union, so neither model is
   favoured) and "predicted_no_loss" = the rest. Points are drawn without
   replacement, uniformly inside each stratum, with config.LABEL_STRATA shares and
   config.RANDOM_SEED. If a stratum is smaller than its share, it is taken whole and
   the rest goes to the other stratum.
3. For every point: before / after true-colour chips and a dNDVI chip,
   config.LABEL_CHIP_M on a side, the labelled 10 m pixel in the centre (a yellow
   box marks 30 m around it).
4. Writes data/label_sheets/<aoi>/label_sheet_<aoi>.html (self-contained, works
   offline; buttons loss / no loss / unsure; "Export CSV" downloads
   labels_<aoi>.csv with point_id, lon, lat, label) and points_<aoi>.json (strata,
   stratum sizes, model predictions at the points; not shown in the sheet, so
   labelling stays blind).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import io
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from pyproj import Transformer

from pipeline import config
from pipeline.errors import PipelineError
from training.run_aois import ensure_run


def _read(path: Path, band: int | None = None):
    with rasterio.open(path) as src:
        arr = src.read(band) if band else src.read()
        names = list(src.descriptions)
        return arr, names, src.transform, src.crs


def allocate(n: int, sizes: dict[str, int], shares: dict[str, float]) -> dict[str, int]:
    """Points per stratum: n x share, capped by the stratum size, remainder moved on."""
    alloc = {k: min(sizes[k], int(round(n * shares[k]))) for k in shares}
    left = n - sum(alloc.values())
    for k in sorted(shares, key=lambda k: -shares[k]):
        add = min(left, sizes[k] - alloc[k])
        alloc[k] += add
        left -= add
    return alloc


def draw_points(strata: dict[str, np.ndarray], alloc: dict[str, int], seed: int) -> list[tuple[str, int, int]]:
    rng = np.random.default_rng(seed)
    pts = []
    for name in sorted(strata):
        rows, cols = np.nonzero(strata[name])
        pick = rng.choice(len(rows), size=alloc[name], replace=False) if alloc[name] else []
        pts += [(name, int(rows[i]), int(cols[i])) for i in pick]
    order = rng.permutation(len(pts))  # shuffled, so the sheet order does not reveal the strata
    return [pts[i] for i in order]


def _window(arr: np.ndarray, r: int, c: int, half: int) -> np.ndarray:
    """(..., 2*half+1, 2*half+1) window centred on (r, c), NaN outside the array."""
    h, w = arr.shape[-2:]
    out = np.full(arr.shape[:-2] + (2 * half + 1, 2 * half + 1), np.nan, dtype=np.float32)
    r0, r1, c0, c1 = max(0, r - half), min(h, r + half + 1), max(0, c - half), min(w, c + half + 1)
    out[..., r0 - (r - half):r1 - (r - half), c0 - (c - half):c1 - (c - half)] = arr[..., r0:r1, c0:c1]
    return out


def _png(rgb: np.ndarray, scale: int) -> str:
    """uint8 (h, w, 3) -> upsampled PNG data URI with a box marking 30 m around the centre pixel."""
    img = np.repeat(np.repeat(rgb, scale, axis=0), scale, axis=1)
    n = rgb.shape[0]
    mid = n // 2
    box_half = int(round(config.TOLERANCE_M / config.PIXEL_SIZE_M))  # 3 px = 30 m
    top, bot = (mid - box_half) * scale, (mid + box_half + 1) * scale - 1
    for y0, y1, x0, x1 in ((top, top + 1, top, bot), (bot - 1, bot, top, bot), (top, bot, top, top + 1),
                           (top, bot, bot - 1, bot)):
        img[max(0, y0):y1 + 1, max(0, x0):x1 + 1] = (255, 221, 0)
    c0, c1 = mid * scale, (mid + 1) * scale - 1  # centre pixel outline
    img[c0, c0:c1 + 1] = img[c1, c0:c1 + 1] = img[c0:c1 + 1, c0] = img[c0:c1 + 1, c1] = (255, 221, 0)
    buf = io.BytesIO()
    Image.fromarray(img).save(buf, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


TRUE_COLOUR = ("B04", "B03", "B02")
# SWIR2 / NIR / red: bare soil and burn scars look magenta-brown, healthy forest
# green. Shown instead of a dNDVI chip, which is the threshold model's own decision
# variable and would pull the labels toward that model.
FALSE_COLOUR = ("B12", "B08", "B04")


def rgb_chip(bands: np.ndarray, names: list[str], limits: dict, r: int, c: int, half: int,
             combo: tuple[str, str, str] = TRUE_COLOUR) -> np.ndarray:
    chans = []
    for b in combo:
        lo, hi = limits[b]
        win = _window(bands[names.index(b)], r, c, half)
        chans.append(np.clip((win - lo) / (hi - lo), 0, 1))
    rgb = np.stack(chans, axis=-1)
    rgb = np.where(np.isfinite(rgb), rgb, 0.5)  # no data shows as grey
    return (rgb * 255).astype(np.uint8)


def stretch(before: np.ndarray, after: np.ndarray, names: list[str], mask: np.ndarray,
            bands: tuple[str, ...] = tuple(dict.fromkeys(TRUE_COLOUR + FALSE_COLOUR))) -> dict:
    """Common per-band limits for both dates, so a change in brightness stays visible."""
    lim = {}
    for b in bands:
        i = names.index(b)
        vals = np.concatenate([before[i][mask], after[i][mask]])
        vals = vals[np.isfinite(vals)]
        lo, hi = np.percentile(vals, config.RGB_STRETCH_PERCENTILES) if vals.size else (0.0, 0.3)
        lim[b] = (float(lo), float(hi if hi > lo else lo + 1e-3))
    return lim


HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Label sheet: {aoi}</title>
<style>
body {{ font-family: system-ui, sans-serif; margin: 16px; color: #222; }}
header {{ position: sticky; top: 0; background: #fff; padding: 8px 0; border-bottom: 1px solid #ccc; z-index: 1; }}
table {{ border-collapse: collapse; }}
td, th {{ border-bottom: 1px solid #ddd; padding: 6px 10px; vertical-align: middle; text-align: center; }}
td.meta {{ text-align: left; font-size: 13px; }}
img {{ image-rendering: pixelated; display: block; }}
button {{ padding: 6px 12px; margin: 2px; border: 1px solid #888; background: #f4f4f4; cursor: pointer; }}
button.on[data-v=loss] {{ background: #c62828; color: #fff; }}
button.on[data-v=no_loss] {{ background: #2e7d32; color: #fff; }}
button.on[data-v=unsure] {{ background: #616161; color: #fff; }}
tr.done td {{ background: #fafafa; }}
.legend {{ font-size: 13px; color: #555; }}
</style></head><body>
<header>
<b>{aoi}</b> &middot; before {before} &middot; after {after} &middot; {n} points &middot;
<span id="progress"></span>
<button id="export">Export CSV</button>
<div class="legend">Question: was the forest at the centre pixel (inside the small yellow square, 10 m) cleared or
destroyed between the two periods? The large yellow square is 30 m around it; each chip is {chip_m} m wide.
True colour (red/green/blue) and false colour (SWIR2/NIR/red: healthy forest green, bare soil or burn
magenta-brown) for both dates, with the same stretch for both dates; grey = no data.
Choices are kept in this browser (localStorage) until you export.</div>
</header>
<table>
<tr><th>Point</th><th>Before</th><th>After</th><th>Before (false colour)</th><th>After (false colour)</th>
<th>Label</th></tr>
{rows}
</table>
<script>
const AOI = {aoi_js};
const POINTS = {points_js};
const KEY = "label_sheet_" + AOI + "_" + {sheet_id_js};
const labels = JSON.parse(localStorage.getItem(KEY) || "{{}}");
function render() {{
  let done = 0;
  for (const p of POINTS) {{
    const row = document.getElementById("row-" + p.id);
    const v = labels[p.id] || "";
    if (v) done++;
    row.classList.toggle("done", !!v);
    for (const b of row.querySelectorAll("button")) b.classList.toggle("on", b.dataset.v === v);
  }}
  document.getElementById("progress").textContent = done + " / " + POINTS.length + " labelled";
}}
document.addEventListener("click", (e) => {{
  const b = e.target.closest("button[data-v]");
  if (!b) return;
  labels[b.dataset.id] = b.dataset.v;
  localStorage.setItem(KEY, JSON.stringify(labels));
  render();
}});
function exportCsv() {{
  const lines = ["point_id,lon,lat,label"];
  for (const p of POINTS) lines.push([p.id, p.lon, p.lat, labels[p.id] || ""].join(","));
  const blob = new Blob([lines.join("\\n") + "\\n"], {{type: "text/csv"}});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "labels_" + AOI + ".csv";
  document.body.appendChild(a); a.click(); a.remove();
}}
document.getElementById("export").addEventListener("click", exportCsv);
render();
</script>
</body></html>
"""


def build_html(aoi: str, before: str, after: str, points: list[dict], chips: dict[str, dict], sheet_id: str,
               chip_m: float = config.LABEL_CHIP_M) -> str:
    rows = []
    for p in points:
        c = chips[p["id"]]
        buttons = "".join(
            f'<button data-id="{p["id"]}" data-v="{v}">{v.replace("_", " ")}</button>' for v in config.LABEL_CHOICES)
        rows.append(
            f'<tr id="row-{p["id"]}"><td class="meta"><b>{p["id"]}</b><br>{p["lat"]:.5f} N<br>{p["lon"]:.5f} E</td>'
            f'<td><img src="{c["before"]}" alt="before"></td><td><img src="{c["after"]}" alt="after"></td>'
            f'<td><img src="{c["before_fc"]}" alt="before, false colour"></td>'
            f'<td><img src="{c["after_fc"]}" alt="after, false colour"></td><td>{buttons}</td></tr>')
    pts_js = json.dumps([{"id": p["id"], "lon": p["lon"], "lat": p["lat"]} for p in points])
    return HTML_TEMPLATE.format(aoi=html.escape(aoi), before=html.escape(before), after=html.escape(after),
                                n=len(points), chip_m=f"{chip_m:g}", rows="\n".join(rows),
                                aoi_js=json.dumps(aoi), points_js=pts_js, sheet_id_js=json.dumps(sheet_id))


def make_sheet(aoi: Path, before: str, after: str, n: int = config.LABEL_SHEET_N, out_root: Path = config.LABEL_SHEET_DIR,
               rf_version: str = config.RF_VERSION, seed: int = config.RANDOM_SEED, interactive: bool = True,
               runs: dict[str, Path] | None = None) -> dict:
    if runs is None:
        runs = {m: ensure_run(aoi, before, after, m, rf_version, interactive=interactive) for m in config.MODEL_CHOICES}
    thr_dir, rf_dir = runs["threshold"], runs["rf"]
    forest, _, transform, crs = _read(thr_dir / "forest_before.tif", 1)
    thr_loss = _read(thr_dir / "loss_mask.tif", 1)[0].astype(bool)
    rf_loss = _read(rf_dir / "loss_mask.tif", 1)[0].astype(bool)
    prob = _read(rf_dir / "loss_probability.tif", 1)[0]
    dndvi = _read(thr_dir / "dndvi.tif", 1)[0]
    comp_b, names, _, _ = _read(thr_dir / "composite_before.tif")
    comp_a, names_a, _, _ = _read(thr_dir / "composite_after.tif")
    if names != names_a or forest.shape != prob.shape:
        raise PipelineError("the two runs are not on the same grid or band order")
    domain = forest.astype(bool) & np.isfinite(dndvi) & np.isfinite(prob)
    union = (thr_loss | rf_loss) & domain
    strata = {"predicted_loss": union, "predicted_no_loss": domain & ~union}
    sizes = {k: int(v.sum()) for k, v in strata.items()}
    alloc = allocate(n, sizes, config.LABEL_STRATA)
    drawn = draw_points(strata, alloc, seed)

    to_wgs = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    half = int(round(config.LABEL_CHIP_M / config.PIXEL_SIZE_M / 2))
    scale = max(1, config.LABEL_CHIP_PX // (2 * half + 1))
    limits = stretch(comp_b, comp_a, names, forest.astype(bool) | domain)
    points, chips = [], {}
    for i, (stratum, r, c) in enumerate(drawn, 1):
        x, y = transform @ (c + 0.5, r + 0.5)
        lon, lat = to_wgs.transform(x, y)
        pid = f"P{i:03d}"
        points.append({
            "id": pid, "lon": round(lon, 6), "lat": round(lat, 6), "row": r, "col": c, "stratum": stratum,
            "pred_threshold": bool(thr_loss[r, c]), "pred_rf": bool(rf_loss[r, c]),
            "prob_rf": round(float(prob[r, c]), 4), "dndvi": round(float(dndvi[r, c]), 4),
        })
        chips[pid] = {
            "before": _png(rgb_chip(comp_b, names, limits, r, c, half), scale),
            "after": _png(rgb_chip(comp_a, names, limits, r, c, half), scale),
            "before_fc": _png(rgb_chip(comp_b, names, limits, r, c, half, FALSE_COLOUR), scale),
            "after_fc": _png(rgb_chip(comp_a, names, limits, r, c, half, FALSE_COLOUR), scale),
        }
    name = aoi.stem
    out_dir = out_root / name
    out_dir.mkdir(parents=True, exist_ok=True)
    created = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    # The browser keeps choices under this id: it changes whenever the points change,
    # so labels of an older sheet are never shown next to new locations.
    where = json.dumps([[p["id"], p["lon"], p["lat"]] for p in points])
    sheet_id = f"{seed}_{n}_{before}_{after}_" + hashlib.sha256(where.encode()).hexdigest()[:16]
    meta = {
        "aoi": name, "period_before": before, "period_after": after, "created_utc": created, "seed": seed,
        "sheet_id": sheet_id,
        "runs": {m: str(p.name) for m, p in runs.items()},
        "models": {m: json.loads((p / "result.json").read_text(encoding="utf-8"))["model"]["version"]
                   for m, p in runs.items()},
        # Fingerprint of the RF file the strata come from: a retrained model under the
        # same version name makes this sheet stale (training.report checks it).
        "rf_model_sha256": json.loads((runs["rf"] / "result.json").read_text(encoding="utf-8"))["model"]
        .get("params", {}).get("model_sha256"),
        "domain": "AOI & WorldCover 2021 tree cover & both models decidable",
        "pixel_size_m": config.PIXEL_SIZE_M,
        "strata_rule": "predicted_loss = threshold loss OR rf loss (after the minimum patch filter); "
                       "predicted_no_loss = rest of the domain",
        "stratum_pixels": sizes, "allocation": alloc, "shares": config.LABEL_STRATA,
        "labels_csv": f"labels_{name}.csv", "points": points,
    }
    (out_dir / f"points_{name}.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    sheet = out_dir / f"label_sheet_{name}.html"
    chip_m = (2 * half + 1) * config.PIXEL_SIZE_M
    sheet.write_text(build_html(name, before, after, points, chips, sheet_id, chip_m), encoding="utf-8")
    return {"sheet": sheet, "points": out_dir / f"points_{name}.json", "allocation": alloc, "stratum_pixels": sizes}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--aoi", type=Path, required=True)
    ap.add_argument("--before", required=True)
    ap.add_argument("--after", required=True)
    ap.add_argument("--n", type=int, default=config.LABEL_SHEET_N)
    ap.add_argument("--rf-version", default=config.RF_VERSION)
    ap.add_argument("--out", type=Path, default=config.LABEL_SHEET_DIR)
    ap.add_argument("--non-interactive", action="store_true")
    args = ap.parse_args(argv)
    try:
        res = make_sheet(args.aoi, args.before, args.after, args.n, args.out, args.rf_version,
                         interactive=not args.non_interactive)
    except PipelineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"sheet:  {res['sheet']}\npoints: {res['points']}\nstrata (pixels): {res['stratum_pixels']}, "
          f"points: {res['allocation']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
