"""Text of the "Challenge 4" section of docs/validation.md, built from the run files.

Called by `python -m validation.challenge4 report`. Everything is read from
data/results/challenge4/ (run.json, dry_run.json, accuracy_hansen.json,
archa_check.json, summary CSVs), the Bostanlyk label sheet and the Zaamin Level 1
result file; nothing is recomputed here.
"""

from __future__ import annotations

import csv
import json
import math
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


MASK_AREAS = ("zaamin", "bostanlyk", "uz_demo_namangan", "uz_demo_bostanliq")
RADIO_AREAS = ("zaamin", "bostanlyk", config.C4_CONTROL_AOI)
OFFSET_STEP = 0.1  # reflectance step an un-removed -1000 DN BOA offset would cause


def _total(rows: list[dict]) -> tuple[float, int] | None:
    r = next((x for x in rows if x["group"] == "district" and x["year"] == "all" and x["presumed_cause"] == "all"), None)
    return (float(r["area_ha"]), int(r["polygons"])) if r else None


def _summary(run: str) -> list[dict]:
    files = sorted((R / run).glob("summary_*.csv"))
    return _csv(files[0]) if files else []


def _mask_section(load) -> str:
    lines = ["### Forest mask: union and forest-context filter (stage 4, rule fixed before the runs)", "",
             "Rule (`config.C4_MASK_UNION_BEFORE_2021`, `config.C4_FOREST_*`, `pipeline/c4/forest.py`; committed "
             "before any run with it, values not changed afterwards): pairs that start before 2021 use the union of "
             "WorldCover 2020 (v100) and 2021 (v200) tree cover, later pairs WorldCover 2021. The two maps come from "
             "different algorithm versions, so a pixel that is tree in one map only is not evidence of change (ESA "
             "WorldCover 2021 v200 Product User Manual, https://zenodo.org/records/7254221). A tree pixel then stays "
             f"only if its 8-connected tree-cover patch is at least {config.C4_FOREST_MIN_PATCH_HA:g} ha and no "
             f"cropland (40) or built-up (50) pixel of the same year(s) lies within {config.C4_FOREST_FARM_DIST_M:g} m "
             "(pixel centres). Stage 3 used WorldCover 2020 alone before 2021 and no filter. Numbers from "
             "`validation.c4_mask_effect` (WorldCover only).", ""]
    rows = []
    for a in MASK_AREAS:
        m = load(R / "mask_effect" / f"{a}.json")
        if not m:
            continue
        for k, lab in (("before_2021", "pairs before 2021"), ("from_2021", "pairs from 2021")):
            x = m["masks"][k]
            rows.append([f"`{a}`", lab, f"{x['tree_cover_ha']:.0f}", f"{x['forest_ha']:.0f}", f"{x['kept_percent']}%",
                         f"{x['removed_small_patch_only_ha']:.0f}", f"{x['removed_near_farm_only_ha']:.0f}",
                         f"{x['removed_both_ha']:.0f}"])
    if not rows:
        return "\n".join(lines + ["Not computed."])
    lines += [_table(["Area", "Mask", "Tree cover, ha", "Forest after filter, ha", "Kept",
                      f"Removed: patch < {config.C4_FOREST_MIN_PATCH_HA:g} ha only",
                      "Removed: near cropland/built-up only", "Removed: both"], rows), "",
              "`uz_demo_namangan` and `uz_demo_bostanliq` are HOLDOUT AOIs (`ml/aois/HOLDOUT.md`): reported here, "
              "nothing was tuned on them."]
    conv = [(a, (load(R / "mask_effect" / f"{a}.json") or {}).get("tree2020_farm2021_ha")) for a in MASK_AREAS]
    conv = [(a, v) for a, v in conv if v is not None]
    if conv:
        lines += ["", "WorldCover 2020 tree cover that WorldCover 2021 maps as cropland or built-up (removed, with 30 m "
                      "around it, from the mask of pairs before 2021, so such conversion is not searched there): "
                  + ", ".join(f"`{a}` {v:.0f} ha" for a, v in conv) + ". Part of it is real conversion, part is the "
                  "difference between the two WorldCover algorithms."]
    for d in config.C4_DISTRICTS:
        m = load(R / "mask_effect" / f"{d}.json") or {}
        s = m.get("stage3_polygons")
        if s:
            lines += ["", f"{d.capitalize()}, stage-3 polygons of 2018->2025 ({s['polygons']}, {s['area_ha']} ha): "
                          f"{s['removed']} ({s['removed_ha']} ha) fall out of the new mask ({s['rule']}). The five "
                          "largest: " + "; ".join(
                              f"#{x['id']} {x['area_ha']} ha {x['presumed_cause']}, {x['share_in_new_mask']:.0%} in "
                              f"the mask, {'removed' if x['removed'] else 'kept'}" for x in s["largest_5"]) + "."]
    nf_run, wf_run = "stage4_uz_demo_bostanliq_nofilter", "stage4_uz_demo_bostanliq"
    nf, wf = _total(_summary(nf_run)), _total(_summary(wf_run))
    if nf and wf:
        acc = load(R / nf_run / "accuracy_hansen.json") or {}
        h = {p["pair"]: p["hansen_loss_ha"] for p in acc.get("pairs", []) if p["kind"] == "annual"}
        lines += ["", f"`uz_demo_bostanliq`, whole annual series 2018-2025 from the cached composites (no new openEO "
                      f"jobs): without the filter {nf[0]:.2f} ha in {nf[1]} polygons, with it {wf[0]:.2f} ha in {wf[1]} "
                      "polygons (all years, dated + undated). Hansen loss in the unfiltered domain by annual pair: "
                      + (", ".join(f"{k} {v:.2f} ha" for k, v in h.items() if v) or "none") + "."]
    return "\n".join(lines)


def _steps(rows: list[dict], band: str) -> dict[int, float]:
    v = {int(r["year"]): r[band] for r in rows if r.get(band) is not None}
    return {y: v[y] - v[y - 1] for y in sorted(v) if y - 1 in v}


def _bl_set(row: dict) -> set[str]:
    return {k for k in (row.get("l2a_baselines") or {}) if k not in ("error", "unknown")}


def _radiometry_section(load) -> str:
    lines = ["### Radiometric consistency of the yearly composites", "",
             "Median over stable forest (tree in WorldCover 2020 and 2021, inside both filtered forest masks and the "
             "domain, with a clear observation; up to 5000 random pixels per tile) of each cached July-August "
             "composite (`validation.c4_radiometry`). Last column: Sentinel-2 L2A scenes over the area in July-August "
             "with cloud cover within the pipeline limit, by processing baseline (CDSE STAC). Every baseline from "
             "04.00 on (January 2022), also the 05.00 reprocessing of older years (Collection 1), stores reflectance "
             "with a -1000 DN offset; a backend that did not remove it would add about "
             f"+{OFFSET_STEP:g} to every band in those years, so B02 over forest would be {OFFSET_STEP:g} or more "
             "instead of about 0.04. Nothing is rescaled.", ""]
    level_ok, notes = [], []
    for a in RADIO_AREAS:
        r = load(R / "radiometry" / f"{a}.json")
        if not r:
            lines += [f"`{a}`: not run.", ""]
            continue
        rows = [x for x in r["rows"] if x.get("cached_tiles")]
        lines += [f"`{a}` (stable forest {r['stable_forest_ha']:.0f} ha):", "",
                  _table(["Year", "B02", "B04", "B08", "NDVI", "Median clear obs.", "Tiles", "L2A scenes by baseline"],
                         [[x["year"], _f(x["B02"], 4), _f(x["B04"], 4), _f(x["B08"], 4), _f(x["NDVI"], 3),
                           _f(x["median_clear_obs"], 0), f"{x['cached_tiles']}/{x['tiles_of_area']}",
                           ", ".join(f"{k}: {v}" for k, v in (x.get("l2a_baselines") or {}).items()) or "n/a"]
                          for x in rows]), ""]
        b02 = [x["B02"] for x in rows if x.get("B02") is not None]
        if b02:
            level_ok.append(max(b02) < OFFSET_STEP)
        d2, dn = _steps(rows, "B02"), _steps(rows, "NDVI")
        if not d2:
            continue
        big = max(d2, key=lambda y: abs(d2[y]))
        s = [f"`{a}`: B02 {min(b02):.4f}-{max(b02):.4f}; largest year-to-year change {d2[big]:+.4f} "
             f"(into {big})"]
        by_year = {int(x["year"]): _bl_set(x) for x in rows}
        to_04 = [y for y in sorted(by_year) if y - 1 in by_year and by_year[y - 1]
                 and max(by_year[y - 1]) < "04.00" <= max(by_year[y] or {"00"})]
        s.append("change of baseline across 04.00 between consecutive years: "
                 + (", ".join(f"into {y} (B02 {d2.get(y, float('nan')):+.4f})" for y in to_04) if to_04
                    else "none (all years are 04.00 or later), so no offset step can appear inside the series"))
        changed = [y for y in sorted(by_year) if y - 1 in by_year and by_year[y] and by_year[y - 1]
                   and by_year[y] != by_year[y - 1] and y in d2]
        if changed:
            s.append("at the other baseline changes: " + ", ".join(
                f"into {y} B02 {d2[y]:+.4f}, NDVI {dn.get(y, float('nan')):+.3f}" for y in changed))
        lines += ["; ".join(s) + ".", ""]
        notes.append(max(abs(v) for v in d2.values()))
    if level_ok:
        lines.append("Conclusion: " + (
            f"B02 over stable forest stays below {OFFSET_STEP:g} in every year and area, so the BOA offset is removed "
            "in every year (an un-removed offset would put every year at about 0.14). Year-to-year changes reach "
            f"{max(notes):.4f} in B02; reflectances are not rescaled because the cause (haze or dust, drought, sun and "
            "view geometry, processing baseline) was not identified. They shift the dNDVI of whole annual pairs; "
            "the background normalisation (next section) subtracts that shift per pair."
            if all(level_ok) else
            f"B02 over stable forest reaches {OFFSET_STEP:g} or more in some year: an un-removed BOA offset is "
            "possible and must be checked before the annual series is used."))
    return "\n".join(lines)


def _year_rows(summ: list[dict]) -> dict[str, tuple[float, int]]:
    return {r["year"]: (float(r["area_ha"]), int(r["polygons"])) for r in summ
            if r["group"] == "district" and r["presumed_cause"] == "all"}


def _prf(m: dict) -> str:
    return "/".join(_f(m.get(k), 2) for k in ("precision", "recall", "f1"))


def _norm_section(load) -> str:
    lines = ["### Background normalisation of dNDVI (stage 4, pre-declared)", "",
             "Rule (`config.C4_DNDVI_NORMALISE`, committed before any run with it; motivated by the region-wide drop "
             "of stable-forest NDVI in 2021 and 2025, not by labels): per pair, the median dNDVI of stable forest "
             "(filtered forest mask, domain, NDVI valid in both years, minus the pixels the threshold flags on the "
             f"raw dNDVI) is subtracted; the threshold ({config.DNDVI_THRESHOLD:g}) and minimum patch "
             f"({config.C4_MIN_PATCH_HA:g} ha) are unchanged. Raw = the same run with `--raw-dndvi`. Hansen with "
             "+-1 year: the exact window of each pair (Hansen years Y-1..Y for July-August Y-1 vs Y) already spans "
             "our summer-to-summer year; the +-1 year window Y-2..Y+1 (clamped to Hansen's last year, "
             f"{config.HANSEN_LAST_YEAR}) also accepts Hansen dating a clearing one year early or late. It counts "
             "Hansen loss of Y-2, before the July-August Y-1 composite, which the pair cannot see: precision can "
             "only rise with the wider window and recall may fall, so it is a lenient reading, not a better score.", ""]
    for name, raw_name, kind in [(d, f"{d}_rawdndvi", "district") for d in config.C4_DISTRICTS] + \
            [(f"stage4_{config.C4_CONTROL_AOI}", f"stage4_{config.C4_CONTROL_AOI}_rawdndvi", "control")]:
        rn, rr = load(R / name / "run.json"), load(R / raw_name / "run.json")
        if not (rn and rr and rn.get("dndvi_normalise") and rr.get("dndvi_normalise") is False):
            lines += [f"`{name}`: raw / normalised runs not both available.", ""]
            continue
        yn, yr = _year_rows(_summary(name)), _year_rows(_summary(raw_name))
        bgr = rn.get("dndvi_background") or {}
        rows = []
        for y in [k for k in yr if k not in ("all",)] + [k for k in yn if k not in yr and k != "all"] + ["all"]:
            a, b = yr.get(y, (0.0, 0)), yn.get(y, (0.0, 0))
            pair = next((k for k in bgr if k.endswith(f"_{y}") and k.startswith(str(int(y) - 1))), None) \
                if y.isdigit() else None
            m = (bgr.get(pair) or {}).get("median_dndvi") if pair else None
            rows.append([y, _f(m, 4) if m is not None else "", f"{a[0]:.2f} ({a[1]})", f"{b[0]:.2f} ({b[1]})"])
        tot_r, tot_n = yr.get("all", (0.0, 0))[0], yn.get("all", (0.0, 0))[0]
        share = lambda ys, tot: (sum(ys.get(str(y), (0.0, 0))[0] for y in (2021, 2025)) / tot  # noqa: E731
                                 if tot else None)
        sr, sn = share(yr, tot_r), share(yn, tot_n)
        title = f"`{name}`" + (" (control AOI: no Hansen loss 2001-2025, so everything mapped is a false positive)"
                               if kind == "control" else "")
        lines += [title + ":", "",
                  _table(["Year", "Background dNDVI subtracted", "Raw: ha (polygons)", "Normalised: ha (polygons)"],
                         rows), "",
                  f"Share of all mapped loss in 2021 + 2025: raw {_f(sr, 2) if sr is not None else 'n/a'}, "
                  f"normalised {_f(sn, 2) if sn is not None else 'n/a'}."
                  + (f" False-positive area: raw {tot_r:.2f} ha, normalised {tot_n:.2f} ha." if kind == "control"
                     else ""), ""]
        an, ar = load(R / name / "accuracy_hansen.json"), load(R / raw_name / "accuracy_hansen.json")
        if an and ar and all("year_tolerance_1" in p for p in an["pairs"] + ar["pairs"]):
            pr = {p["pair"]: p for p in ar["pairs"]}
            hrows = []
            for p in an["pairs"]:
                q = pr.get(p["pair"])
                if not q:
                    continue
                e, ey = p, p["year_tolerance_1"]
                qe, qy = q, q["year_tolerance_1"]
                hrows.append([p["pair"], f"{p['hansen_loss_ha']} / {ey['hansen_loss_ha']}",
                              f"{_prf(qe['strict'])} -> {_prf(e['strict'])}",
                              f"{_prf(qe['tolerant'])} -> {_prf(e['tolerant'])}",
                              f"{_prf(qy['strict'])} -> {_prf(ey['strict'])}",
                              f"{_prf(qy['tolerant'])} -> {_prf(ey['tolerant'])}"])
            lines += ["Hansen per pair, P/R/F1 raw -> normalised (each on its own filtered forest mask):", "",
                      _table(["Pair", "Hansen loss, ha (exact / +-1 year)", "Exact strict", "Exact 30 m",
                              "+-1 year strict", "+-1 year 30 m"], hrows), ""]
    return "\n".join(lines)


def _recause(props: dict, dndvi: float):
    """The cause rules again for one published polygon, with another mean dNDVI. Shape and road enter the
    rules only as pass / fail, which cause_evidence states (PP >= 0.4, road <= 200 m)."""
    from pipeline import cause as cm

    ev = props["cause_evidence"].split("; ")
    pp = next((t for t in ev if t.startswith("PP ")), "")
    road = next((t for t in ev if t.startswith("road ")), "")
    near = f"<={cm.LOGGING_ROAD_MAX_M:.0f} m" in road
    rd = None if not props["roads_checked"] else (0.0 if near else math.inf)
    fc = props["firms_count"] if props["firms_checked"] else None
    return cm.classify(dndvi, props["mean_dnbr"], 1.0 if f">={cm.LOGGING_PP_MIN}" in pp else 0.0, fc, rd,
                       props["mean_dndbi"])


def _cause_basis_section(load) -> str:
    from pipeline.cause import LOGGING_DNDVI_MAX

    lines = ["### Presumed cause on normalised vs raw dNDVI (deviation from the pre-declaration)", "",
             "The cause rules were declared on the polygon's mean dNDVI before stage 4. With the background "
             "normalisation the published causes apply the unchanged logging rule (mean dNDVI <= "
             f"{LOGGING_DNDVI_MAX:g}, `pipeline/cause.py`) to the mean dNDVI_rel, the quantity the detection uses. "
             "That was not stated before the runs: the adversarial review found it, and it was then declared in "
             "`pipeline/config.py` without changing any value. Below, the cause of every published polygon "
             "(dated layer) is recomputed with the raw mean (mean dNDVI_rel + the pair's background from run.json, "
             "4 decimals). Fire and clearing/construction do not depend on dNDVI, so only logging vs degradation "
             "can change. The last line counts the polygons whose published cause and confidence the "
             "recomputation reproduces from dNDVI_rel (a check of the recomputation); changes are counted against "
             "that recomputation.", ""]
    for d in config.C4_DISTRICTS:
        run, fc = load(R / d / "run.json"), load(R / d / f"loss_{d}.geojson")
        if not (run and fc and run.get("dndvi_normalise")):
            lines += [f"`{d}`: no normalised run.", ""]
            continue
        bg = run.get("dndvi_background") or {}
        tab: dict = {}
        moved, same, n = [], 0, 0
        for f in fc["features"]:
            p = f["properties"]
            if p.get("mean_dndvi") is None:
                continue
            n += 1
            pid = f"{p['period_before'][:4]}_{p['period_after'][:4]}"
            rel = float(p["mean_dndvi"])
            raw = rel + float((bg.get(pid) or {}).get("median_dndvi") or 0.0)
            a, b = _recause(p, rel), _recause(p, raw)
            same += (a.presumed_cause, a.cause_confidence) == (p["presumed_cause"], p["cause_confidence"])
            for k, c in ((0, p["presumed_cause"]), (1, b.presumed_cause)):
                t = tab.setdefault(c, [[0.0, 0], [0.0, 0]])[k]
                t[0] += p["area_ha"]
                t[1] += 1
            if b.presumed_cause != a.presumed_cause:
                moved.append(f"#{p['id']} ({pid}, {p['area_ha']:.2f} ha, dNDVI_rel {rel:.3f} / raw {raw:.3f}): "
                             f"{a.presumed_cause} -> {b.presumed_cause}")
        rows = [[c, f"{v[0][0]:.2f} ({v[0][1]})", f"{v[1][0]:.2f} ({v[1][1]})"] for c, v in sorted(tab.items())]
        lines += [f"`{d}`:", "", _table(["Presumed cause", "Published (dNDVI_rel): ha (polygons)",
                                         "With raw dNDVI: ha (polygons)"], rows), "",
                  ("Polygons that change: " + "; ".join(moved) + "." if moved else "No polygon changes cause.")
                  + f" Published cause and confidence reproduced for {same} of {n} polygons.", ""]
    return "\n".join(lines)


def _credits_table(run: dict) -> str:
    rows = []
    for y, js in sorted(run["openeo"]["per_year"].items()):
        walls = [j["wall_s"] for j in js if j.get("wall_s")]
        rows.append([y, len(js), f"{sum(walls) / 60:.1f}" if walls else "n/a",
                     sum(j["credits"] or 0 for j in js)])
    return _table(["Composite year", "openEO jobs", "Job wall time, min (sum)", "Credits"], rows)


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
    key = (load(R / d / "series_meta.json") or {}).get("key") or {}
    s4 = key.get("forest_mask") is not None
    lines.append(f"Run finished {run.get('finished_utc', 'n/a')}: " + (
        "stage 4 (WorldCover 2020 + 2021 union before 2021, forest-context filter, construction signal)."
        if s4 else "stage 3 (WorldCover 2020 before 2021, 2021 later, no forest-context filter).") + " ")
    t = run["timings"]
    walls = [j["wall_s"] for js in run["openeo"]["per_year"].values() for j in js if j.get("wall_s")]
    wall_txt = f"{min(walls) / 60:.1f}-{max(walls) / 60:.1f} min per job" if walls else "n/a"
    lines[-1] += (f"Run: pairs = {run['pairs']}, min patch {run['min_patch_ha']} ha, {run['openeo']['jobs']} openEO "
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
    lines += ["", "openEO jobs behind the composites (all runs, including any dry-run calibration job):", "",
              _credits_table(run)]
    summ = _csv(R / d / f"summary_{d}.csv")
    years = [r["year"] for r in summ if r["group"] == "district" and r["presumed_cause"] == "all"]
    rad = load(R / "radiometry" / f"{d}.json") or {}
    dndvi = _steps([x for x in rad.get("rows", []) if x.get("cached_tiles")], "NDVI")
    rows = []
    for y in years:
        cells = []
        for c in ("fire", "logging", "degradation", "all"):
            r = next((x for x in summ if x["group"] == "district" and x["year"] == y and x["presumed_cause"] == c), None)
            cells.append(f"{float(r['area_ha']):.2f} ({r['polygons']})" if r else "n/a")
        rows.append([y, *cells, f"{dndvi[int(y)]:+.3f}" if y.isdigit() and int(y) in dndvi else ""])
    lines += ["", "Loss by year and presumed cause, ha (polygons); last column: change of the median NDVI of stable "
                  "forest from the year before (radiometric check above), a district-wide shift that moves every pixel "
                  "of the pair towards or away from the dNDVI threshold:", "",
              _table(["Year", "Fire", "Logging", "Degradation", "All", "Stable-forest NDVI change"], rows)]
    pair_rows = [r for r in summ if r["group"].startswith("pair_")]
    if pair_rows:
        lines += ["", "Mandatory pair " + pair_rows[0]["year"] + ": " + "; ".join(
            f"{r['presumed_cause']} {float(r['area_ha']):.2f} ha ({r['polygons']})" for r in pair_rows) + "."]
    tot, tot_nf = _total(summ), _total(_summary(f"{d}_nofilter"))
    if tot:
        lines += ["", f"All mapped loss (every year, dated + undated): {tot[0]:.2f} ha in {tot[1]} polygons"
                  + (f"; the same run without the forest-context filter (`{d}_nofilter`): {tot_nf[0]:.2f} ha in "
                     f"{tot_nf[1]} polygons." if tot_nf else ".")]
    gj = load(R / d / f"loss_{d}.geojson")
    if gj and any("construction_signal" in f["properties"] for f in gj["features"]):
        fs = [f["properties"] for f in gj["features"]]
        cs = [f for f in fs if f.get("construction_signal")]
        cl = [f for f in cs if f["cause_evidence"].startswith("clearing/construction")]
        unk = sum(1 for f in fs if f.get("construction_signal") is None)
        burn = sum(1 for f in cl if (f.get("mean_dnbr") or 0) >= 0.27)
        conf: dict = {}
        for f in fs:
            k = f"{f['presumed_cause']} {f['cause_confidence']}"
            conf[k] = conf.get(k, 0) + 1
        lines += ["", f"Construction signal (mean dNDBI >= 0.10 and an OSM road within 200 m): {len(cs)} of {len(fs)} "
                      f"polygons ({sum(f['area_ha'] for f in cs):.2f} ha); {len(cl)} of them are labelled logging with "
                      f"\"clearing/construction\" (no FIRMS hotspot), {burn} of these with mean dNBR >= 0.27 (would "
                      f"be fire without the signal; NDBI and NBR both compare NIR with SWIR, so a burn near a road "
                      f"can look the same); unknown (NDBI rose but roads not checked, or no NDBI): {unk}. "
                      "Polygons by presumed cause and confidence: "
                      + ", ".join(f"{k} {v}" for k, v in sorted(conf.items())) + "."]
    units = sorted({r["unit"] for r in summ if r["group"] == "forest_unit"})
    lines += ["", "Forest units: " + ("; ".join(units) if units else "none")]
    cx = load(R / d / "context_check.json")
    if cx:
        lines += ["", f"Land-cover context (`validation.c4_context`, descriptive): {cx['farmland_context_polygons']} of "
                      f"{cx['polygons']} polygons ({cx['farmland_context_ha']} of {cx['area_ha']} ha) have cropland or "
                      f"built-up on half or more of a {cx['ring_m']:g} m ring around them (WorldCover 2020); by "
                      "presumed cause: " + (", ".join(f"{k} {v['polygons']} ({v['area_ha']} ha)" for k, v in
                                                     cx["farmland_context_by_cause"].items()) or "none")
                  + ("." if not cx["farmland_context_polygons"] else
                     ". These are probably orchards, shelterbelts or trees in villages, not natural forest, that "
                     "the forest-context filter did not remove (the ring is wider than its 30 m)." if s4 else
                     ". These are probably orchards, shelterbelts or trees in villages, not natural forest; this run "
                     "has no forest-context filter.")]
    acc = load(R / d / "accuracy_hansen.json")
    if acc:
        rows = []
        for p in acc["pairs"]:
            s, tl = p["strict"], p["tolerant"]
            rows.append([p["pair"], f"{p['hansen_years'][0]}-{p['hansen_years'][1]}", p["forest_mask"],
                         p["domain_ha"], p["pipeline_loss_ha"], p["hansen_loss_ha"], _f(s["precision"]),
                         _f(s["recall"]), _f(s["f1"]), _f(tl["precision"]), _f(tl["recall"]), _f(tl["f1"])])
        lines += ["", f"Agreement with Hansen {acc['hansen_version']} (reference, not ground truth), each pair on its "
                      "own forest mask:", "",
                  _table(["Pair", "Hansen years", "Mask", "Domain, ha", "Loss in pair mask, ha", "Loss Hansen, ha",
                          "Strict P", "Strict R", "Strict F1", "30 m P", "30 m R", "30 m F1"], rows)]
        acc_nf = load(R / f"{d}_nofilter" / "accuracy_hansen.json")
        if acc_nf and all("common_domain" in p for p in acc["pairs"]):
            nf = {p["pair"]: p for p in acc_nf["pairs"]}
            rows = []
            for p in acc["pairs"]:
                c, b = p["common_domain"], nf.get(p["pair"])
                if not b:
                    continue
                ba = lambda k, m: f"{_f(b[k][m])} / {_f(c[k][m])}"  # noqa: E731
                rows.append([p["pair"], c["domain_ha"], c["hansen_loss_ha"], f"{b['pipeline_loss_ha']} / "
                             f"{c['pipeline_loss_ha']}", ba("strict", "precision"), ba("strict", "recall"),
                             ba("strict", "f1"), ba("tolerant", "precision"), ba("tolerant", "recall"),
                             ba("tolerant", "f1")])
            lines += ["", f"Before / after the forest-context filter: both maps scored against the same Hansen pixels, "
                          f"on the domain of the run without the filter (`{d}_nofilter`: unfiltered tree cover, "
                          "decidable). Cells are before / after:", "",
                      _table(["Pair", "Domain, ha", "Loss Hansen, ha", "Mapped loss, ha", "Strict P", "Strict R",
                              "Strict F1", "30 m P", "30 m R", "30 m F1"], rows)]
    return "\n".join(lines)


# Label files copied into the repository (docs/validation/labels/<sheet>/) so the section can be rebuilt from git.
LABELS_DOC_DIR = config.ML_DIR.parent / "docs" / "validation" / "labels"
# Facts about a label file that the files cannot show (stated by the owner).
RESTORED = {"c4_bostanlyk_2023_2024": "restored by the owner from a copy taken before the original was deleted "
                                      "on 2026-12-05"}


def _labelled_sheet(sheet_dir: Path, m: dict) -> list[str] | None:
    """Bostanlyk Level 1 from a labelled sheet: final labels, the first interpreter's original labels
    (the final ones, except where label_review_*.csv records her original label), the AI interpreter's
    blind labels, agreement and the stratified estimates. None if the sheet is not labelled."""
    from validation import reference_points as rp

    aoi = m["aoi"]
    final_p, review_p, ai_p = (sheet_dir / f"labels_{aoi}.csv", sheet_dir / f"label_review_{aoi}.csv",
                               sheet_dir / f"claude_labels_{aoi}.csv")
    if not (final_p.exists() and review_p.exists() and ai_p.exists()):
        return None
    final, ai = rp.read_labels(final_p), rp.read_labels(ai_p)
    with review_p.open(encoding="utf-8-sig", newline="") as fh:
        review = list(csv.DictReader(fh))
    from_review = dict(final)
    from_review.update({r["point_id"].strip(): (r["emi_original"] or "").strip() for r in review})
    first_p = sheet_dir / f"emi_labels_{aoi}.csv"
    first = rp.read_labels(first_p) if first_p.exists() else from_review
    ids = [p["id"] for p in m["points"]]
    try:
        where = sheet_dir.resolve().relative_to(config.ML_DIR.parent.resolve()).as_posix() + "/"
    except ValueError:
        where = f"data/label_sheets/{aoi}/"
    if first_p.exists():
        same = all(first.get(i, "") == from_review.get(i, "") for i in ids)
        first_note = (f"Emi's original labels: `{where}{first_p.name}`"
                      + (f" ({RESTORED[aoi]})" if aoi in RESTORED else "") + "; it "
                      + ("matches" if same else "does **not** match")
                      + f" the emi_original column of `{where}{review_p.name}` on the review points and the final "
                        "labels elsewhere.")
    else:
        first_note = (f"Emi's original labels below are the final labels except at the review points, where "
                      f"`{where}{review_p.name}` records her original label.")
    stratum = {p["id"]: p["stratum"] for p in m["points"]}
    N = m["stratum_pixels"]
    accept_ai = sum(r["final"].strip() == r["claude_blind"].strip() for r in review)
    final_is_ai = all(final.get(i, "") == ai.get(i, "") for i in ids)
    unlabelled_first = sorted(i for i in ids if not first.get(i))

    def counts(lab, h):
        sel = [i for i in ids if stratum[i] == h]
        return (len(sel), sum(lab.get(i) in ("loss", "no_loss") for i in sel), sum(lab.get(i) == "loss" for i in sel),
                sum(lab.get(i) == "unsure" for i in sel))

    rows, mrows, est = [], [], {}
    for h in sorted(N):
        n, used, loss, uns = counts(final, h)
        rows.append([h, f"{N[h]:,}", n, used, loss, uns])
    for name, lab in (("Final (adjudicated)", final), ("Emi's original labels (sensitivity)", first)):
        r = est[name] = rp.estimate(m["points"], lab, N)
        t = r["models"]["threshold"]
        used = " / ".join(str(counts(lab, h)[1]) for h in sorted(N))
        sh = r.get("reference_loss_share") or {}
        mrows.append([name, f"{r['points_used']} ({used})", f"{_f(t['precision'])} {_ci(t['precision_ci'])}",
                      f"{_f(t['recall'])} {_ci(t['recall_ci'])}", f"{_f(t['f1'])} {_ci(t['f1_ci'])}",
                      f"{_f(sh.get('estimate'), 4)} {_ci(sh.get('ci'))}"])
    arows, kappa = [], {}
    for scope, sel in [("all points", ids)] + [(h, [i for i in ids if stratum[i] == h]) for h in sorted(N)]:
        a = rp.agreement(first, ai, sel)
        kappa[scope] = a["kappa"]
        pct = f"{a['both_decided_agree'] / a['both_decided']:.1%}" if a["both_decided"] else "n/a"
        arows.append([scope, a["points"], a["both_decided"], f"{a['both_decided_agree']} ({pct})",
                      _f(a["kappa"], 2) if a["kappa"] is not None else "undefined"])
    a_all = rp.agreement(first, ai, ids)
    cross = ", ".join(" / ".join(x or "empty" for x in k.split("|")) + f": {v}" for k, v in a_all["table"].items() if v)
    no_loss_loss = sorted(i for i in ids if stratum[i] == "predicted_no_loss" and final.get(i) == "loss")
    first_no_loss_loss = sorted(i for i in ids if stratum[i] == "predicted_no_loss" and first.get(i) == "loss")
    ef, eo = est["Final (adjudicated)"], est["Emi's original labels (sensitivity)"]
    share_f = (ef.get("reference_loss_share") or {}).get("estimate")
    rec_f, rec_o = ef["models"]["threshold"]["recall"], eo["models"]["threshold"]["recall"]
    k_pl = kappa.get("predicted_loss")
    reading = (
        "Reading: precision is the only usable number. Recall depends on whether any point of the predicted_no_loss "
        f"stratum ({N.get('predicted_no_loss', 0):,} pixels against {N.get('predicted_loss', 0):,} mapped as loss) "
        f"is loss: in the final labels {len(no_loss_loss)} "
        + (f"is ({', '.join(no_loss_loss)})" if no_loss_loss else "are")
        + f", which puts reference loss at {_f(share_f, 3)} of the domain and recall at {_f(rec_f, 3)}; in Emi's "
        f"original labels {len(first_no_loss_loss)} "
        + ("are" if len(first_no_loss_loss) != 1 else "is") + f", and recall is {_f(rec_o, 3)}. Neither recall is "
        "constrained (see the intervals).")
    if k_pl is not None and k_pl < 0.2:
        reading += (f" Inside predicted_loss the two interpreters agree no better than chance (kappa {_f(k_pl, 2)}), "
                    "so precision itself depends on who labelled.")
    return [
        "", f"Bostanlyk Level 1, sheet `{aoi}` ({len(ids)} points spread over the forest domain of the district run, "
        f"strata {m['allocation']}). **The estimate covers only pair {m['pair']}** ({m['period_before']} vs "
        f"{m['period_after']}, July-August composites), not the other annual pairs, the 2018->2025 pair or the "
        "dated layer.", "",
        f"Interpreters: Emi (human) and **Claude, an AI**, as second interpreter (labels recorded, per the owner, "
        "blind and before reading Emi's file). They differ on "
        f"{len(review)} points; **Emi adjudicated all of them after seeing the AI's labels** and accepted the AI's "
        f"label on {accept_ai} of {len(review)}. "
        + ("The final labels are therefore the AI's labels on every point" if final_is_ai else
           "The final labels differ from the AI's on some points")
        + (f" (Emi left {', '.join(unlabelled_first)} empty)." if unlabelled_first else ".")
        + f" Final labels: `{where}{final_p.name}`; the AI's blind labels: `{where}{ai_p.name}`; points: "
        f"`{where}points_{aoi}.json`. " + first_note, "",
        "Points per stratum (final labels; unsure points are excluded from the estimates):", "",
        _table(["Stratum", "Pixels", "Points", "Used (loss + no_loss)", "Loss", "Unsure"], rows), "",
        "Threshold model, stratified design-based estimates (Stehman 2014; `validation.reference_points`), 95 % "
        "Wilson intervals with the effective sample size, F1 by stratified bootstrap:", "",
        _table(["Labels", "Points used (predicted_loss / predicted_no_loss)", "Precision", "Recall", "F1",
                "Reference loss share of the domain"], mrows), "",
        "Agreement of Emi's original labels with the AI's blind labels (sample counts, not area-weighted; Cohen's "
        "kappa on the points both decided; it is 0 when one interpreter used a single label on them):", "",
        _table(["Scope", "Points", "Both decided", "Agree", "Cohen's kappa"], arows), "",
        f"Cross table, Emi / AI: {cross}.", "", reading]


def _manual_section(load, zaamin_ref: Path | None) -> str:
    lines = ["### Manual validation", ""]
    ref = load(zaamin_ref) if zaamin_ref and zaamin_ref.exists() else None
    if ref:
        try:  # the path in the repository (the copy in docs/validation/labels/), else the file name
            shown = zaamin_ref.resolve().relative_to(config.ML_DIR.parent.resolve()).as_posix()
        except ValueError:
            shown = zaamin_ref.name
        thr = ref["models"]["threshold"]
        lines.append(
            f"`uz_test_zaamin`, {ref['period_before']} vs {ref['period_after']} (**June-August** composites: the sheet "
            "was made for the stage 1/2 run, not for the July-August Challenge 4 maps, and its labels are not "
            "re-scored against them). Numbers as produced by `validation.reference_points` in the review-fix "
            f"session (file `{shown}`), not recomputed: {ref['points_used']} points used "
            f"({ref['excluded_unsure']} unsure); threshold precision {_f(thr['precision'])} {_ci(thr['precision_ci'])}, "
            f"recall {_f(thr['recall'])} {_ci(thr['recall_ci'])}, F1 {_f(thr['f1'])} {_ci(thr['f1_ci'])} (95 % intervals; "
            "precision is the headline, recall is poorly constrained; second interpreter and adjudicator: Claude, "
            "see Level 1 above). This is an AOI of 16 km2 inside the Zaamin district, not the district.")
    else:
        lines.append("Zaamin Level 1 result file not found; see the Level 1 section above.")
    sheets = (sorted(LABELS_DOC_DIR.glob("c4_bostanlyk_*/points_*.json"))  # labelled copies in the repository first
              or sorted(config.LABEL_SHEET_DIR.glob("c4_bostanlyk_*/points_*.json"))
              or sorted(config.LABEL_SHEET_DIR.glob("c4_uz_demo_bostanliq_*/points_*.json")))
    if sheets:
        m = load(sheets[-1])
        where = ("the Bostanlyk district run (points spread over the whole forest domain)"
                 if m.get("area_kind") == "district" else
                 f"the `{m.get('area')}` AOI (16 km2 inside the Bostanlyk district, run `{m.get('run')}`; the "
                 "district run was not started, see the estimate above)")
        old = sorted(p_.name for p_ in (config.LABEL_SHEET_DIR / "_superseded").glob("c4_*") if p_.is_dir())
        done = _labelled_sheet(sheets[-1].parent, m) if m.get("area_kind") == "district" else None
        if done:
            lines += done + (["", f"Sheets made from earlier predictions are kept, unlabelled, in "
                              f"`data/label_sheets/_superseded/` ({', '.join(old)}); do not label them."] if old else [])
            return "\n".join(lines)
        lines += ["", f"Bostanlyk: a new sheet `{sheets[-1].parent.name}` from {where}: {len(m['points'])} points, "
                      f"strata {m['allocation']}, pair {m['period_before']} vs {m['period_after']}, July-August "
                      f"composites, min patch {m['min_patch_ha']} ha, pair chosen as {m['pair_choice']}. "
                      "**Not labelled yet**; no Bostanlyk precision or recall exists. Open the HTML sheet, label, "
                      "Export CSV, then run `python -m validation.reference_points`."
                      + (f" Sheets made from earlier predictions are kept, unlabelled, in `data/label_sheets/_superseded/` "
                         f"({', '.join(old)}); do not label them." if old else "")]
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

- **Bostanlyk manual accuracy is one pair and AI-labelled.** It covers pair 2023_2024 only (60 points); the second
  interpreter is an AI (Claude), Emi adjudicated every disagreement after seeing its labels, and the final labels
  equal the AI's. The two interpreters agree at chance level on the predicted-loss points, so precision depends on
  who labelled (see Manual validation), and recall is not constrained by 60 points.
- **Presumed cause without field data.** Fire / logging / degradation come from fixed rules on dNBR, dNDVI, shape,
  roads and fire hotspots, written before the results and never checked on the ground or tuned. One deviation:
  in stage 4 the logging rule reads the background-normalised dNDVI, which was declared only after the runs (see
  "Presumed cause on normalised vs raw dNDVI" for its effect).
- **Fire hotspots not checked** when `FIRMS_MAP_KEY` is not set (see "FIRMS checked" per district): in stage-4
  runs a fire label without a hotspot has confidence low at most, and clearing/construction without FIRMS is low;
  small or low-severity fires are likely labelled degradation or logging.
- **A hotspot is near in space and long in time.** When FIRMS is checked, one MODIS / VIIRS hotspot within 1 km of
  the polygon at any time between the two composites of its pair makes it fire: in the dated layer
  (`loss_<district>.geojson`) about 14 months (1 July of the first year to 31 August of the second) for dated
  polygons and the whole 2018-07-01..2025-08-31 for undated ones; in the 2018->2025 layer
  (`loss_2018_2025_<district>.geojson`, also the polygons of `result.json`) the whole seven years for every
  polygon, dated or not. So the same place can be fire in the 2018->2025 layer and not in the dated layer.
  A field or stubble burn next to the forest in that window is enough, so some fire labels may be clearings or
  die-off near a burn; the hotspot dates were not compared with the loss.
- **Tree cover outside forest.** WorldCover "tree cover" includes orchards, shelterbelts and trees in villages in
  the irrigated plains. The stage-4 forest-context filter (patch >= 5 ha, more than 30 m from cropland / built-up) removes
  most of it, but large orchards and tree belts away from mapped cropland stay, and WorldCover cropland errors
  inside forest punch holes into the mask (see the land-cover context per district).
- **The filter also removes real forest.** Forest edges within 30 m of cropland or built-up, and stands smaller than
  5 ha, are no longer searched: clearing that starts at a field edge or in a small stand is missed. Because the
  farm classes of both WorldCover years are used, forest that WorldCover 2021 already maps as fields or buildings
  (conversion in 2020-2021, or an algorithm difference) is removed from the 2018-2021 pairs too (see the mask
  section). The values were fixed before the runs and not tuned; Hansen recall before / after the filter shows
  what it costs.
- **Construction signal and burns.** NDBI = (B11 - B08) / (B11 + B08) is the negative of NDMI and, like NBR, compares
  near and short-wave infrared, so a burn also raises NDBI. Without FIRMS, a burn within 200 m of any OSM highway
  (tracks and paths included) becomes "clearing/construction" (confidence low); the district sections count how
  many such polygons have a burn-level dNBR.
- **What the largest polygons were (stage-3 runs of 2026-12-05, before the filter).** A look at the RGB layers (40 m) around the five largest
  polygons of each district, not a validation sample and not counted anywhere: in Bostanlyk two are tree rows in
  a river valley next to fields, two are inside towns and one is a site with new buildings in the mountains; in
  Zaamin three are on dark (shaded) mountain slopes in the national park (labelled degradation, low confidence;
  real thinning, drought or illumination cannot be told apart at this scale) and two are trees in villages. Most
  mapped loss is therefore tree loss, but much of it is not loss of forest stands, and the agreement with Hansen
  (trees > 5 m) is low, especially in Bostanlyk.
- **Fire rule and construction.** dNBR rises whenever vegetation gives way to bare soil or buildings, so in stage
  3 trees replaced by construction were labelled fire (three of the five largest Bostanlyk polygons). Stage 4 adds
  the construction signal (NDBI up by >= 0.10 and a road within 200 m -> logging, "clearing/construction"), fixed
  before the runs. It misses construction far from mapped OSM roads and can call a burned slope next to a road
  clearing when FIRMS is not available.
- **Year-to-year shifts of the whole composite.** Median B02 and NDVI of stable forest change from year to year
  (radiometric tables; NDVI column of the year tables), and the BOA offset is not the cause (see the conclusion
  there); haze or dust, drought, sun and view geometry and the number of clear observations were not separated.
  Reflectances are not rescaled; instead the per-pair background normalisation subtracts the median dNDVI of stable
  forest (section above; compare raw and normalised). It removes one number per pair for the whole area: shifts that
  differ between elevations, slopes or forest types stay, and a real decline of the whole forest (for example a
  drought die-off everywhere) is removed as well. dNBR and dNDBI (cause rules) are not normalised.
- **Normalisation under-estimates burn area.** Subtracting a negative background moves the threshold on the raw
  dNDVI further down (pair 2020_2021 in Zaamin: background -0.0697, so about -0.27 raw), and a burn whose drop is
  moderate loses most of its area. Zaamin, runs of 2026-12-05: the 2021 fire polygon id 11 (FIRMS hotspots on
  1 August 2021) is 2.01 ha, while the raw-dNDVI run maps 11.58 ha at the same place (all of it inside the
  filtered forest mask, so not the filter); of those 11.58 ha the normalised run dates 2.01 ha to 2021 and 0.45 ha
  to 2022, finds 4.03 ha only in the 2018->2025 pair (undated) and 5.09 ha not at all.
- **A fire inside the July-August window is diluted by the median composite.** Each year is the median of the clear
  observations from 1 July to 31 August, so a fire in that window leaves pre-fire observations in the after
  composite: the drop of the pair is weaker than the burn (the Zaamin fire above burned on 1 August 2021, about
  half-way through the window), and the rest of the loss appears in the next pair or only in 2018->2025. Not
  checked per observation.
- **Archa (open juniper) under-detection.** Loss is only searched inside WorldCover tree cover; global masks miss
  much open juniper woodland (see the check above), so loss there is missed.
- **Terrain shadows** on steep north-facing slopes are not corrected (no DEM illumination mask); different sun
  angles between years can create false NDVI drops. July-August keeps the sun high, which limits but does not remove this.
- **2018 data**: Sentinel-2 L2A Collection 1 (processing baseline 05.00) from CDSE, no fallback was needed.
- **Hansen is an imperfect reference**: 30 m, trees taller than 5 m, annual, partly missing open woodland; agreement
  with it is not accuracy, and Hansen maps little loss here, so its precision / recall are unstable.
- **Mask switch at 2021.** Pairs before 2021 use the union of WorldCover 2020 and 2021, later ones 2021 alone; the
  two masks differ in area (mask table above), so loss per year is not on a constant area.
- **Backend composites.** The per-scene offset checks of `pipeline.run` cannot run; only the plausibility of
  each yearly composite over tree cover is checked.
- **No month.** One composite per year dates loss to a year (between two summers), not a month.
- **Dating detail.** A patch that grew over two years is split into two polygons (one per year); patches found
  only in 2018->2025 are undated and may be slow change or loss outside the decidable pixels of the annual pairs."""


def render_section(load, zaamin_ref: Path | None = None) -> str:
    parts = ["Generated from `data/results/challenge4/` by `python -m validation.challenge4 report`. Brief: Zaamin "
             "and Bostanlyk districts, forest loss 2018-2025, July-August composites, loss year and presumed cause; "
             "accuracy against Hansen GFC and manual points with precision, recall and F1 (no plain accuracy).",
             _patch_section(load), _mask_section(load), _radiometry_section(load), _norm_section(load),
             _cause_basis_section(load)]
    for d in config.C4_DISTRICTS:
        parts.append(_district_section(load, d))
    parts.append(_manual_section(load, zaamin_ref))
    if a := _archa_section(load):
        parts.append(a)
    parts.append(LIMITS)
    return "\n\n".join(parts)
