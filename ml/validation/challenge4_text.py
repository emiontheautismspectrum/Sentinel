"""Text of the "Challenge 4" section of docs/validation.md, built from the run files.

Called by `python -m validation.challenge4 report`. Everything is read from
data/results/challenge4/ (run.json, dry_run.json, accuracy_hansen.json,
archa_check.json, summary CSVs), the Bostanlyk label sheet and the Zaamin Level 1
result file; nothing is recomputed here.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

from pipeline import config

R = config.C4_RESULTS_DIR


def _f(v, d=3):
    if v is None or v == "":
        return "n/a"
    return f"{v:.{d}f}" if isinstance(v, float) else str(v)


def _ci(v):
    return "[" + ", ".join(_f(float(x)) for x in v) + "]" if v else "n/a"


def _table(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def _csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _patch_section(load) -> str:
    lines = ["### Minimum patch size (rule fixed before the runs)", "",
             "Rule (`config.C4_MIN_PATCH_*`, written down before any July-August run): run `uz_control_ugam` "
             "(no Hansen loss 2001-2025) through the whole product (7 annual pairs + 2018->2025, July-August "
             "composites) with a 0.1 ha minimum patch; its false-positive area is everything the product maps as "
             f"loss there (dated + undated). Under {config.C4_CONTROL_FP_LIMIT_HA:g} ha -> default 0.1 ha, "
             "otherwise 0.5 ha. The dNDVI threshold stays -0.20.", ""]
    rows = []
    for aoi in (config.C4_CONTROL_AOI, "uz_demo_bostanliq"):
        for mp in config.C4_MIN_PATCH_CHOICES:
            run = load(R / f"patch_{mp}_{aoi}" / "run.json")
            summ = _csv(R / f"patch_{mp}_{aoi}" / f"summary_{aoi}.csv")
            if not run:
                rows.append([f"`{aoi}`", mp, "not run", "", "", ""])
                continue
            tot = next((r for r in summ if r["group"] == "district" and r["year"] == "all"
                        and r["presumed_cause"] == "all"), None)
            by_year = ", ".join(f"{r['year']}: {float(r['area_ha']):.2f}" for r in summ
                                if r["group"] == "district" and r["presumed_cause"] == "all" and r["year"] != "all"
                                and float(r["area_ha"]) > 0) or "none"
            pair = next((r for r in summ if r["group"].startswith("pair_") and r["presumed_cause"] == "all"), None)
            rows.append([f"`{aoi}`", mp, f"{float(tot['area_ha']):.2f}" if tot else "n/a",
                         tot["polygons"] if tot else "n/a", by_year,
                         f"{float(pair['area_ha']):.2f}" if pair else "n/a"])
    lines.append(_table(["AOI", "Min patch, ha", "Mapped loss (dated + undated), ha", "Polygons",
                         "By year (ha)", "2018->2025 pair, ha"], rows))
    ctl = load(R / f"patch_0.1_{config.C4_CONTROL_AOI}" / "run.json")
    summ = _csv(R / f"patch_0.1_{config.C4_CONTROL_AOI}" / f"summary_{config.C4_CONTROL_AOI}.csv")
    tot = next((r for r in summ if r["group"] == "district" and r["year"] == "all" and r["presumed_cause"] == "all"),
               None)
    if ctl and tot:
        fp = float(tot["area_ha"])
        choice = 0.1 if fp < config.C4_CONTROL_FP_LIMIT_HA else 0.5
        lines += ["", f"**Decision:** control false-positive area at 0.1 ha = {fp:.2f} ha "
                      f"({'under' if choice == 0.1 else 'not under'} {config.C4_CONTROL_FP_LIMIT_HA:g} ha) -> "
                      f"default minimum patch **{choice} ha** (`config.C4_MIN_PATCH_HA = {config.C4_MIN_PATCH_HA}`). "
                      "`uz_control_ugam` and `uz_demo_bostanliq` are hold-out AOIs (`ml/aois/HOLDOUT.md`): this "
                      "selection between two pre-set values was made on the control at the owner's request, so "
                      "the control is no longer untouched for the minimum patch size of the Challenge 4 product. "
                      "`uz_demo_bostanliq` only reports the effect; it decided nothing."]
    hs = []
    for aoi in (config.C4_CONTROL_AOI, "uz_demo_bostanliq"):
        for mp in config.C4_MIN_PATCH_CHOICES:
            acc = load(R / f"patch_{mp}_{aoi}" / "accuracy_hansen.json")
            if acc:
                nz = [f"{x['pair']} {x['hansen_loss_ha']:.2f} / {x['pipeline_loss_ha']:.2f}" for x in acc["pairs"]
                      if x["hansen_loss_ha"] or x["pipeline_loss_ha"]]
                hs.append(f"`{aoi}` at {mp} ha: " + (", ".join(nz) if nz else "none in any pair"))
    if hs:
        lines += ["", "Loss in the decidable forest of each pair, Hansen GFC / ours, ha (pairs where either is "
                  "non-zero; the 2018_2025 pair overlaps the annual ones): " + "; ".join(hs) + "."]
        demo = load(R / f"patch_{config.C4_MIN_PATCH_HA}_uz_demo_bostanliq" / "accuracy_hansen.json")
        missed = [x for x in (demo or {}).get("pairs", []) if x["hansen_loss_ha"] > 2 * x["pipeline_loss_ha"]]
        if missed:
            parts = []
            for x in missed:
                yrs = ", ".join(f"{y}: {v:.2f}" for y, v in (x.get("hansen_loss_by_year_ha") or {}).items() if v)
                parts.append(f"{x['pair']} (Hansen by year {yrs or 'n/a'} ha; "
                             f"{x.get('hansen_loss_raw_detected_ha', 'n/a')} ha of it pass the threshold before "
                             "the patch filter)")
            lines[-1] += (" At the default size the product maps much less than Hansen in `uz_demo_bostanliq`: "
                          + "; ".join(parts) + ". A Hansen loss year is a calendar year, while the after-composite "
                          "ends on 31 August, so Hansen loss from September on cannot appear in our pair; whether "
                          "that explains it was not checked against later imagery.")
    return "\n".join(lines)


def _rate(job: dict) -> str:
    try:
        return f"{job['wall_s'] / job['input_mp']:.2f}"
    except (KeyError, TypeError, ZeroDivisionError):
        return "n/a"


def _district_section(load, d: str) -> str:
    run = load(R / d / "run.json")
    dry = load(R / d / "dry_run.json")
    lines = [f"### {d.capitalize()} district", ""]
    if dry:
        e, e2 = dry["estimate"], dry.get("estimate_period_only") or {}
        lines.append(f"Dry run ({dry['created_utc']}): domain {dry['domain_km2']} km2 in {dry['tiles']} tiles; "
                     f"one year ~{dry['input_mp_per_year']:.0f} input megapixels. Estimate for {dry['years']} years: "
                     f"{e['total_minutes']} min, ~{e['credits']} credits; only 2018->2025: {e2.get('total_minutes')} min, "
                     f"~{e2.get('credits')} credits (limit {dry['limit_minutes']:g} min; {dry['assumed_parallel_jobs']} "
                     "jobs at once). Calibration jobs: uz_test_zaamin "
                     f"{dry['sample_uz_test_zaamin']['duration_s']} s / {dry['sample_uz_test_zaamin']['credits']} credits, "
                     f"district tile {dry['calibration_tile']['duration_s']} s / {dry['calibration_tile']['credits']} credits. "
                     "The estimate extrapolates from these two jobs; backend time per input megapixel varies "
                     f"between jobs (here {_rate(dry['sample_uz_test_zaamin'])} and {_rate(dry['calibration_tile'])} "
                     "s/MP of wall time), so it is a rough figure.")
        m = dry.get("measured")
        if m:
            src = sorted({f"{j['district']} {j['year']}" for j in m["jobs"]})
            lines.append(f"Second estimate from whole-district jobs already run ({', '.join(src)}; the slowest one, "
                         "with the start-up time from the uz_test_zaamin job): "
                         f"~{m['per_year_job']['wall_s'] / 60:.1f} min and ~{m['per_year_job']['credits']} credits per "
                         f"year; all pairs {m['estimate']['total_minutes']} min (~{m['estimate']['credits']} credits), "
                         f"only 2018->2025 {m['estimate_period_only']['total_minutes']} min "
                         f"(~{m['estimate_period_only']['credits']} credits). Decision uses the "
                         f"{dry.get('estimate_used', 'calibration')} estimate: all pairs "
                         f"{'over' if dry['over_limit'] else 'within'} the limit, 2018->2025 only "
                         f"{'over' if dry['over_limit_period_only'] else 'within'} the limit.")
        lines.append("")
    if not run:
        lines.append("No district run (the dry-run estimate is over the 60 min limit and no run was started).")
        return "\n".join(lines)
    t = run["timings"]
    walls = [j["wall_s"] for js in run["openeo"]["per_year"].values() for j in js if j.get("wall_s")]
    wall_txt = f"{min(walls) / 60:.1f}-{max(walls) / 60:.1f} min per job" if walls else "n/a"
    lines.append(f"Run: pairs = {run['pairs']}, min patch {run['min_patch_ha']} ha, {run['openeo']['jobs']} openEO "
                 f"jobs incl. the dry-run calibration tile ({wall_txt}, two at a time), {run['openeo']['credits']} credits; local processing of the last "
                 f"(re)run {(t['total_s'] - t.get('composites_s', 0)) / 60:.1f} min. "
                 + ("Only the 2018->2025 pair was run (the annual series is over the time limit), so no loss is "
                    "dated. " if run["pairs"] == "period" else "")
                 + f"Undated loss: {run['undated_ha']} ha. "
                 f"FIRMS checked: {run['firms_checked']} ({run['firms_note'] or 'ok'}); roads checked: "
                 f"{run['roads_checked']} ({run['roads_note'] or 'ok'}); forest units: "
                 f"{', '.join(run['forest_units']) or run['forest_units_note']}.")
    pl = run.get("composite_plausibility") or {}
    co = run.get("clear_observations") or {}
    lines += ["", _table(["Year", "Median B02 over tree cover", "Median B08", "Mean clear obs.",
                          "Forest without clear obs."],
                         [[y, _f(pl[y]["B02"]), _f(pl[y]["B08"]), _f(co.get(y, {}).get("mean_clear_obs"), 1),
                           _f(co.get(y, {}).get("share_without_clear_obs"), 4)] for y in sorted(pl)])]
    summ = _csv(R / d / f"summary_{d}.csv")
    years = [r["year"] for r in summ if r["group"] == "district" and r["presumed_cause"] == "all"]
    rows = []
    for y in years:
        cells = []
        for c in ("fire", "logging", "degradation", "all"):
            r = next((x for x in summ if x["group"] == "district" and x["year"] == y and x["presumed_cause"] == c), None)
            cells.append(f"{float(r['area_ha']):.2f} ({r['polygons']})" if r else "n/a")
        rows.append([y, *cells])
    lines += ["", "Loss by year and presumed cause, ha (polygons):", "",
              _table(["Year", "Fire", "Logging", "Degradation", "All"], rows)]
    pair_rows = [r for r in summ if r["group"].startswith("pair_")]
    if pair_rows:
        lines += ["", "Mandatory pair " + pair_rows[0]["year"] + ": " + "; ".join(
            f"{r['presumed_cause']} {float(r['area_ha']):.2f} ha ({r['polygons']})" for r in pair_rows) + "."]
    units = sorted({r["unit"] for r in summ if r["group"] == "forest_unit"})
    lines += ["", "Forest units: " + ("; ".join(units) if units else "none")]
    cx = load(R / d / "context_check.json")
    if cx:
        lines += ["", f"Land-cover context (`validation.c4_context`, descriptive): {cx['farmland_context_polygons']} of "
                      f"{cx['polygons']} polygons ({cx['farmland_context_ha']} of {cx['area_ha']} ha) have cropland or "
                      f"built-up on half or more of a {cx['ring_m']:g} m ring around them (WorldCover 2020); by "
                      "presumed cause: " + (", ".join(f"{k} {v['polygons']} ({v['area_ha']} ha)" for k, v in
                                                     cx["farmland_context_by_cause"].items()) or "none")
                  + ". These are probably orchards, shelterbelts or trees in villages, not natural forest; the "
                    "product keeps them because WorldCover maps them as tree cover."]
    acc = load(R / d / "accuracy_hansen.json")
    if acc:
        rows = []
        for p in acc["pairs"]:
            s, tl = p["strict"], p["tolerant"]
            rows.append([p["pair"], f"{p['hansen_years'][0]}-{p['hansen_years'][1]}", p["forest_mask"],
                         p["domain_ha"], p["pipeline_loss_ha"], p["hansen_loss_ha"], _f(s["precision"]),
                         _f(s["recall"]), _f(s["f1"]), _f(tl["precision"]), _f(tl["recall"]), _f(tl["f1"])])
        lines += ["", f"Agreement with Hansen {acc['hansen_version']} (reference, not ground truth):", "",
                  _table(["Pair", "Hansen years", "Mask", "Domain, ha", "Loss in pair mask, ha", "Loss Hansen, ha",
                          "Strict P", "Strict R", "Strict F1", "30 m P", "30 m R", "30 m F1"], rows)]
    return "\n".join(lines)


def _manual_section(load, zaamin_ref: Path | None) -> str:
    lines = ["### Manual validation", ""]
    ref = load(zaamin_ref) if zaamin_ref and zaamin_ref.exists() else None
    if ref:
        stamp = datetime.fromtimestamp(zaamin_ref.stat().st_mtime, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        thr = ref["models"]["threshold"]
        lines.append(
            f"`uz_test_zaamin`, {ref['period_before']} vs {ref['period_after']} (**June-August** composites: the sheet "
            "was made for the stage 1/2 run, not for the July-August Challenge 4 maps, and its labels are not "
            "re-scored against them). Numbers as produced by `validation.reference_points` in the review-fix "
            f"session (file `{zaamin_ref.name}`, {stamp}), not recomputed: {ref['points_used']} points used "
            f"({ref['excluded_unsure']} unsure); threshold precision {_f(thr['precision'])} {_ci(thr['precision_ci'])}, "
            f"recall {_f(thr['recall'])} {_ci(thr['recall_ci'])}, F1 {_f(thr['f1'])} {_ci(thr['f1_ci'])} (95 % intervals; "
            "precision is the headline, recall is poorly constrained; second interpreter and adjudicator: Claude, "
            "see Level 1 above). This is an AOI of 16 km2 inside the Zaamin district, not the district.")
    else:
        lines.append("Zaamin Level 1 result file not found; see the Level 1 section above.")
    sheets = sorted(config.LABEL_SHEET_DIR.glob("c4_bostanlyk_*/points_*.json")) or         sorted(config.LABEL_SHEET_DIR.glob("c4_uz_demo_bostanliq_*/points_*.json"))
    if sheets:
        m = load(sheets[-1])
        where = ("the Bostanlyk district run (points spread over the whole forest domain)"
                 if m.get("area_kind") == "district" else
                 f"the `{m.get('area')}` AOI (16 km2 inside the Bostanlyk district, run `{m.get('run')}`; the "
                 "district run was not started, see the estimate above)")
        lines += ["", f"Bostanlyk: a new sheet `{sheets[-1].parent.name}` from {where}: {len(m['points'])} points, "
                      f"strata {m['allocation']}, pair {m['period_before']} vs {m['period_after']}, July-August "
                      f"composites, min patch {m['min_patch_ha']} ha, pair chosen as {m['pair_choice']}. "
                      "**Not labelled yet**; no Bostanlyk precision or recall exists. Open the HTML sheet, label, "
                      "Export CSV, then run `python -m validation.reference_points`."]
    else:
        lines += ["", "Bostanlyk: no label sheet yet."]
    return "\n".join(lines)


def _archa_section(load) -> str:
    rows = []
    for d in config.C4_DISTRICTS:
        a = load(R / d / "archa_check.json")
        if a:
            rows.append([d, f"{a['worldcover_2020_tree_ha']:.0f}", f"{a['dynamic_world_2018_trees_ha']:.0f}",
                         f"{a['dw_trees_not_worldcover_ha']:.0f}", f"+{a['dw_adds_percent_of_worldcover']}%",
                         f"{a['worldcover_tree_not_dw_ha']:.0f}", a["dynamic_world_images_jul_aug_2018"]])
    if not rows:
        return ""
    return "\n".join(["### Archa under-detection check (Dynamic World vs WorldCover 2020)", "",
                      _table(["District", "WorldCover 2020 tree, ha", "Dynamic World Jul-Aug 2018 trees, ha",
                              "DW trees outside WorldCover, ha", "Added", "WorldCover tree not DW, ha", "DW images"],
                             rows), "",
                      "Dynamic World (most frequent label of July-August 2018 = trees) maps substantial tree cover "
                      "that WorldCover 2020 leaves out, most of all in Bostanlyk; loss there is not mapped by this "
                      "product. The mask was not switched: Dynamic World has its own errors (it also misses "
                      "WorldCover trees, last column), and a switch needs its own check."])


LIMITS = """### Limitations (Challenge 4)

- **Presumed cause without field data.** Fire / logging / degradation come from fixed rules on dNBR, dNDVI, shape,
  roads and fire hotspots, written before the results and never checked on the ground or tuned.
- **Fire hotspots not checked** in these runs (no `FIRMS_MAP_KEY`): fire relies on dNBR alone, so small or
  low-severity fires are likely labelled degradation or logging.
- **Tree cover outside forest.** WorldCover "tree cover" includes orchards, shelterbelts and trees in villages in
  the irrigated plains; loss there is mapped like forest loss (see the land-cover context per district).
- **What the largest polygons are (runs of 2026-12-05).** A look at the RGB layers (40 m) around the five largest
  polygons of each district, not a validation sample and not counted anywhere: in Bostanlyk two are tree rows in
  a river valley next to fields, two are inside towns and one is a site with new buildings in the mountains; in
  Zaamin three are on dark (shaded) mountain slopes in the national park (labelled degradation, low confidence;
  real thinning, drought or illumination cannot be told apart at this scale) and two are trees in villages. Most
  mapped loss is therefore tree loss, but much of it is not loss of forest stands, and the agreement with Hansen
  (trees > 5 m) is low, especially in Bostanlyk.
- **Fire rule and construction.** dNBR rises whenever vegetation gives way to bare soil or buildings, so trees
  replaced by construction can be labelled fire (three of the five largest Bostanlyk polygons). The rule was fixed
  before the runs and is not changed here; FIRMS hotspots would help to confirm real fires.
- **Brighter 2025 composite.** Median B02 over tree cover is higher in 2025 than in 2018 in every area run (see the
  plausibility tables; about +0.01). Whether this is atmosphere (dust, haze) or processing (2018 = Collection 1
  reprocessing, 2025 = current processing) was not determined; it can push dark forest pixels over the dNDVI
  threshold in the 2018->2025 pair.
- **Archa (open juniper) under-detection.** Loss is only searched inside WorldCover tree cover; global masks miss
  much open juniper woodland (see the check above), so loss there is missed.
- **Terrain shadows** on steep north-facing slopes are not corrected (no DEM illumination mask); different sun
  angles between years can create false NDVI drops. July-August keeps the sun high, which limits but does not remove this.
- **2018 data**: Sentinel-2 L2A Collection 1 (processing baseline 05.00) from CDSE, no fallback was needed.
- **Hansen is an imperfect reference**: 30 m, trees taller than 5 m, annual, partly missing open woodland; agreement
  with it is not accuracy, and Hansen maps little loss here, so its precision / recall are unstable.
- **Mask switch at 2021.** Pairs before 2021 use WorldCover 2020, later ones 2021; the 2021 map holds more tree
  cover (different algorithm), so later pairs search a larger area.
- **Backend composites.** The per-scene offset checks of `pipeline.run` cannot run; only the plausibility of
  each yearly composite over tree cover is checked.
- **No month.** One composite per year dates loss to a year (between two summers), not a month.
- **Dating detail.** A patch that grew over two years is split into two polygons (one per year); patches found
  only in 2018->2025 are undated and may be slow change or loss outside the decidable pixels of the annual pairs."""


def render_section(load, zaamin_ref: Path | None = None) -> str:
    parts = ["Generated from `data/results/challenge4/` by `python -m validation.challenge4 report`. Brief: Zaamin "
             "and Bostanlyk districts, forest loss 2018-2025, July-August composites, loss year and presumed cause; "
             "accuracy against Hansen GFC and manual points with precision, recall and F1 (no plain accuracy).",
             _patch_section(load)]
    for d in config.C4_DISTRICTS:
        parts.append(_district_section(load, d))
    parts.append(_manual_section(load, zaamin_ref))
    if a := _archa_section(load):
        parts.append(a)
    parts.append(LIMITS)
    return "\n\n".join(parts)
