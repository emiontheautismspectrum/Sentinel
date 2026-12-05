r"""Design-based accuracy of both models from manually labelled reference points.

    python -m validation.reference_points --points data/label_sheets/uz_test_zaamin/points_uz_test_zaamin.json \
        --labels labels_uz_test_zaamin.csv

The points come from `ml/tools/make_label_sheet.py`: stratified random sampling
of the forest domain into h = "predicted_loss" (either model) and
"predicted_no_loss", with N_h pixels and n_h points per stratum. Each model's map
differs from the strata, so the estimators are the ratio estimators for strata that
are not the map classes (Stehman 2014, Int. J. Remote Sensing 35:4923-4939), which
reduce to Olofsson et al. (2014, Remote Sensing of Environment 148:42-57) when
strata and map classes coincide:

    for point u: y_u = 1 if reference is loss; m_u = 1 if the model maps loss
    precision (user's accuracy of loss)     = sum_h N_h mean_h(m*y) / sum_h N_h mean_h(m)
    recall    (producer's accuracy of loss) = sum_h N_h mean_h(m*y) / sum_h N_h mean_h(y)
    V(R) = 1/X^2 * sum_h N_h^2 (1 - n_h/N_h) (s2_yh + R^2 s2_xh - 2 R s_xyh) / n_h

95 % confidence intervals for precision, recall and the reference loss share:
Wilson score intervals (Wilson 1927, JASA 22:209-212) with the effective sample
size of the stratified estimate, n_eff = R (1 - R) / V, set to n, the number of
points in the ratio's denominator (mapped loss for precision, reference loss for
recall), when n_eff > n, R is 0 or 1, or V is 0 (as in the NCHS data presentation
standards for proportions, Parker et al. 2017). Those last cases are flagged in
"ci_notes". A stratum without any reference loss point adds nothing to recall's
variance, although the model may miss loss there: recall's lower end is then
lowered, if that is lower, to found / (total + sum N_h u_h), with u_h the Wilson
upper bound of 0 loss points of n_h (also flagged). F1 = 2PR/(P+R) with a percentile interval from a stratified bootstrap
(config.RANDOM_SEED, 2000 resamples). The F1 difference rf - threshold gets a
paired bootstrap interval (both models scored on the same resampled points); a
model counts as better on this level only when that interval excludes 0.
Points labelled "unsure" or left empty are excluded and counted; the remaining
points of a stratum are treated as a simple random sample of it. Every stratum
with pixels must keep at least 2 used points, or the estimate is refused (a
stratum without points would silently drop out of the totals).
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np

from pipeline import config
from pipeline.errors import PipelineError

MODELS = {"threshold": "pred_threshold", "rf": "pred_rf"}
BOOTSTRAP = 2000


def read_labels(path: Path) -> dict[str, str]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows or not {"point_id", "label"} <= set(rows[0]):
        raise PipelineError(f"{path}: expected columns point_id, lon, lat, label")
    out = {}
    for r in rows:
        lab = (r["label"] or "").strip()
        if lab and lab not in config.LABEL_CHOICES:
            raise PipelineError(f"{path}: unknown label {lab!r} for {r['point_id']} (allowed {config.LABEL_CHOICES})")
        out[r["point_id"].strip()] = lab
    return out


def _ratio_estimate(num: dict, den: dict, N: dict) -> tuple[float | None, float | None]:
    """Stehman (2014) ratio estimator and its variance. num/den: stratum -> array of unit values."""
    Y = sum(N[h] * num[h].mean() for h in N if len(num[h]))
    X = sum(N[h] * den[h].mean() for h in N if len(den[h]))
    if X == 0:
        return None, None
    R = Y / X
    var = 0.0
    for h in N:
        n = len(num[h])
        if n < 2:
            continue  # no within-stratum variance estimate from fewer than 2 points
        y, x = num[h], den[h]
        s2y, s2x = y.var(ddof=1), x.var(ddof=1)
        sxy = np.cov(y, x, ddof=1)[0, 1]
        var += N[h] ** 2 * (1 - n / N[h]) * (s2y + R ** 2 * s2x - 2 * R * sxy) / n
    return R, var / X ** 2


def wilson(p: float, n: float, z: float) -> list[float]:
    """Wilson score interval for a proportion p from n (effective) observations."""
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(float(max(0.0, centre - half)), 4), round(float(min(1.0, centre + half)), 4)]


def _ci(est: float | None, var: float | None, n: int, z: float) -> tuple[list[float] | None, float | None, str | None]:
    """(interval, effective sample size, note). n = points in the ratio's denominator.
    The note flags every degenerate case: no points, an estimate of 0 or 1, no variance."""
    if est is None or var is None or n == 0:
        return None, None, "undefined: no point in the denominator"
    eps = 1e-12
    if est <= eps or est >= 1 - eps or var <= eps * eps:
        p = 0.0 if est <= eps else 1.0 if est >= 1 - eps else est
        why = f"estimate {p:g}" if p in (0.0, 1.0) else "design variance 0"
        return wilson(p, n, z), float(n), f"degenerate ({why}): Wilson interval with n = {n} points"
    n_eff = min(est * (1 - est) / var, float(n))
    return wilson(est, n_eff, z), round(n_eff, 2), None


def _f1(p: float | None, r: float | None) -> float | None:
    # Undefined when there is no reference loss (recall undefined): such a bootstrap
    # resample says nothing about either model and is skipped. A model that maps no
    # loss (precision undefined) while there is reference loss has recall 0 and F1 0.
    if r is None:
        return None
    if p is None or p + r == 0:
        return 0.0
    return 2 * p * r / (p + r)


def estimate(points: list[dict], labels: dict[str, str], N: dict[str, int], level: float = config.CONFIDENCE_LEVEL,
             seed: int = config.RANDOM_SEED, bootstrap: int = BOOTSTRAP) -> dict:
    z = NormalDist().inv_cdf(0.5 + level / 2)
    used = [p for p in points if labels.get(p["id"]) in ("loss", "no_loss")]
    excluded_unsure = sum(1 for p in points if labels.get(p["id"]) == "unsure")
    missing = sum(1 for p in points if not labels.get(p["id"]))
    strata = sorted(N)
    by_h = {h: [p for p in used if p["stratum"] == h] for h in strata}
    y = {h: np.array([labels[p["id"]] == "loss" for p in by_h[h]], float) for h in strata}
    short = {h: len(by_h[h]) for h in strata if N[h] > 0 and len(by_h[h]) < 2}
    if used and short:
        raise PipelineError(f"strata with fewer than 2 labelled loss/no_loss points: {short}; label more points "
                            "(an empty stratum would drop out of the estimate)")
    out = {
        "points_total": len(points), "points_used": len(used), "excluded_unsure": excluded_unsure,
        "excluded_unlabelled": missing, "stratum_pixels": N,
        "points_used_per_stratum": {h: len(by_h[h]) for h in strata},
        "reference_loss_points_per_stratum": {h: int(y[h].sum()) for h in strata},
        "confidence_level": level, "models": {},
    }
    if not used:
        return out
    # Share of the domain that is reference loss (area proportion), with its CI.
    ones = {h: np.ones(len(by_h[h])) for h in strata}
    share, share_var = _ratio_estimate(y, ones, N)
    s_ci, s_neff, s_note = _ci(share, share_var, len(used), z)
    out["reference_loss_share"] = {"estimate": None if share is None else round(share, 4), "ci": s_ci,
                                   "n_eff": s_neff, **({"ci_note": s_note} if s_note else {})}
    rng = np.random.default_rng(seed)
    q = [100 * (0.5 - level / 2), 100 * (0.5 + level / 2)]
    # One set of resamples for both models: the F1 difference is a paired comparison.
    resamples = [{h: rng.integers(0, len(by_h[h]), len(by_h[h])) for h in strata} for _ in range(bootstrap)]
    boot_by_model: dict[str, list[float | None]] = {}
    # Sheets of one model (Challenge 4 district sheets) carry only pred_threshold.
    present = {model: key for model, key in MODELS.items() if all(p.get(key) is not None for p in used)}
    for model, key in present.items():
        m = {h: np.array([p[key] for p in by_h[h]], float) for h in strata}
        my = {h: m[h] * y[h] for h in strata}
        p_est, p_var = _ratio_estimate(my, m, N)
        r_est, r_var = _ratio_estimate(my, y, N)
        f1 = _f1(p_est, r_est)
        boot_all = []
        for idx in resamples:
            bp, _ = _ratio_estimate({h: my[h][idx[h]] for h in strata}, {h: m[h][idx[h]] for h in strata}, N)
            br, _ = _ratio_estimate({h: my[h][idx[h]] for h in strata}, {h: y[h][idx[h]] for h in strata}, N)
            boot_all.append(_f1(bp, br))
        boot_by_model[model] = boot_all
        boot = [b for b in boot_all if b is not None]
        f1_ci, f1_raw = None, None
        if f1 is not None and boot:
            f1_raw = np.percentile(boot, q)
            f1_ci = [round(float(v), 4) for v in f1_raw]
        n_mapped = int(sum(m[h].sum() for h in strata))
        n_ref = int(sum(y[h].sum() for h in strata))
        p_ci, p_neff, p_note = _ci(p_est, p_var, n_mapped, z)
        r_ci, r_neff, r_note = _ci(r_est, r_var, n_ref, z)
        r_ci, omission = _omission_bound(r_ci, my, y, by_h, N, z)
        r_note = "; ".join(x for x in (r_note, omission) if x) or None
        notes = {"precision": p_note, "recall": r_note, "f1": _boot_note(f1_raw, len(boot), bootstrap)}
        out["models"][model] = {
            "precision": None if p_est is None else round(p_est, 4), "precision_ci": p_ci,
            "recall": None if r_est is None else round(r_est, 4), "recall_ci": r_ci,
            "f1": None if f1 is None else round(f1, 4), "f1_ci": f1_ci,
            "n_eff": {"precision": p_neff, "recall": r_neff},
            "ci_notes": {k: v for k, v in notes.items() if v},
            "mapped_loss_points": n_mapped,
        }
    if set(present) != set(MODELS):
        return out
    a, b = out["models"]["rf"]["f1"], out["models"]["threshold"]["f1"]
    diffs = [x - y_ for x, y_ in zip(boot_by_model["rf"], boot_by_model["threshold"]) if x is not None and y_ is not None]
    delta = {"estimate": None if a is None or b is None else round(a - b, 4), "ci": None, "resamples_used": len(diffs)}
    d_raw = None
    if delta["estimate"] is not None and diffs:
        d_raw = np.percentile(diffs, q)
        delta["ci"] = [round(float(v), 4) for v in d_raw]
    if note := _boot_note(d_raw, len(diffs), bootstrap):
        delta["ci_note"] = note
    out["delta_f1_rf_minus_threshold"] = delta
    return out


def _omission_bound(r_ci, my, y, by_h, N, z):
    """Recall's interval cannot see loss that the sample missed: a stratum with pixels but
    no reference loss point adds nothing to the variance. Carry the Wilson upper bound of
    that stratum's loss share (0 of n_h points) into the recall denominator and lower
    the interval's lower end to it if that is lower. Returns (interval, note or None)."""
    zero = [h for h in N if N[h] > 0 and len(by_h[h]) and not y[h].any()]
    if r_ci is None or not zero:
        return r_ci, None
    found = sum(N[h] * my[h].mean() for h in N if len(my[h]))  # reference loss that the model maps
    total = sum(N[h] * y[h].mean() for h in N if len(y[h]))  # all reference loss in the sample's strata
    if found <= 0:
        return r_ci, None
    extra = sum(N[h] * wilson(0.0, len(by_h[h]), z)[1] for h in zero)
    low = round(float(found / (total + extra)), 4)
    if low >= r_ci[0]:
        return r_ci, None
    where = ", ".join(f"{h} ({len(by_h[h])} points, {N[h]:,} pixels)" for h in zero)
    return [low, r_ci[1]], (f"lower end widened from {r_ci[0]:g} to {low:g}: no reference loss point in {where}; "
                            "up to the Wilson upper bound of loss there could be missed by the model")


def _boot_note(ci, used: int, total: int) -> str | None:
    """Flags a degenerate bootstrap interval (unrounded ends): zero width, or resamples
    without reference loss."""
    parts = []
    if ci is not None and float(ci[1]) - float(ci[0]) == 0:
        parts.append(f"zero width: every resample gives {float(ci[0]):.4g}")
    if used < total:
        parts.append(f"{total - used} of {total} resamples had no reference loss and were skipped")
    return "; ".join(parts) or None


LABEL_CATEGORIES = ("loss", "no_loss", "unsure", "")  # "" = left empty


def agreement(a: dict[str, str], b: dict[str, str], ids: list[str]) -> dict:
    """Agreement of two interpreters on the same points, as sample counts (not weighted
    by stratum area): the cross table of their labels (keys "a|b", "" = empty), the
    number of identical labels, and on the points both decided (loss or no_loss) the
    number agreeing and Cohen's kappa (None, flagged, if chance agreement is 1)."""
    table = {f"{x}|{y}": 0 for x in LABEL_CATEGORIES for y in LABEL_CATEGORIES}
    for i in ids:
        table[f"{a.get(i, '')}|{b.get(i, '')}"] += 1
    decided = [i for i in ids if a.get(i) in ("loss", "no_loss") and b.get(i) in ("loss", "no_loss")]
    n = len(decided)
    agree = sum(a[i] == b[i] for i in decided)
    out = {"points": len(ids), "identical": sum(a.get(i, "") == b.get(i, "") for i in ids), "both_decided": n,
           "both_decided_agree": agree, "kappa": None, "table": table,
           "disagree_decided": sorted(i for i in decided if a[i] != b[i])}
    if n:
        pa = sum(a[i] == "loss" for i in decided) / n
        pb = sum(b[i] == "loss" for i in decided) / n
        pe = pa * pb + (1 - pa) * (1 - pb)
        if pe < 1:
            out["kappa"] = round((agree / n - pe) / (1 - pe), 4)
        else:
            out["kappa_note"] = "undefined: both interpreters used a single label"
    return out


def read_sheet_labels(points_path: Path, labels_path: Path) -> tuple[dict, dict[str, str]]:
    """(points meta, labels) after checking that the CSV belongs to this very sheet."""
    meta = json.loads(points_path.read_text(encoding="utf-8"))
    labels = read_labels(labels_path)
    _check_sheet(meta, points_path, labels, labels_path)
    return meta, labels


def assess(points_path: Path, labels_path: Path) -> dict:
    meta, labels = read_sheet_labels(points_path, labels_path)
    res = estimate(meta["points"], labels, meta["stratum_pixels"])
    res.update({"aoi": meta["aoi"], "period_before": meta["period_before"], "period_after": meta["period_after"],
                "model_versions": meta["models"], "labels_csv": labels_path.name,
                "sheet_id": meta.get("sheet_id"), "rf_model_sha256": meta.get("rf_model_sha256"),
                "method": "stratified estimators, Stehman (2014) / Olofsson et al. (2014); precision, recall and share CI: "
                          "Wilson score with the effective sample size; F1 CI by stratified bootstrap"})
    out = points_path.parent / f"reference_{meta['aoi']}.json"
    out.write_text(json.dumps(res, indent=1), encoding="utf-8")
    return res


def _check_sheet(meta: dict, points_path: Path, labels: dict[str, str], labels_path: Path) -> None:
    unknown = set(labels) - {p["id"] for p in meta["points"]}
    if unknown:
        raise PipelineError(f"{labels_path.name} has point ids not in {points_path.name}: {sorted(unknown)[:5]}")
    # The CSV must belong to this very sheet: a sheet regenerated with other points
    # reuses the ids P001.., so the coordinates are compared as well.
    where = {p["id"]: (p["lon"], p["lat"]) for p in meta["points"]}
    with labels_path.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            pid = r["point_id"].strip()
            try:
                lon, lat = float(r["lon"]), float(r["lat"])
            except (KeyError, TypeError, ValueError):
                raise PipelineError(f"{labels_path.name}: point {pid} has no lon/lat") from None
            if abs(lon - where[pid][0]) > 1e-6 or abs(lat - where[pid][1]) > 1e-6:
                raise PipelineError(f"{labels_path.name}: point {pid} is at {lon}, {lat} but {points_path.name} has "
                                    f"{where[pid]}; the labels belong to another version of the sheet")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Accuracy of both models from labelled reference points.")
    ap.add_argument("--points", type=Path, required=True, help="points_<aoi>.json from make_label_sheet.py")
    ap.add_argument("--labels", type=Path, required=True, help="labels_<aoi>.csv exported from the sheet")
    args = ap.parse_args(argv)
    try:
        res = assess(args.points, args.labels)
    except PipelineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"{res['aoi']}: {res['points_used']} points used, {res['excluded_unsure']} unsure and "
          f"{res['excluded_unlabelled']} unlabelled excluded")
    for m, r in res["models"].items():
        print(f"  {m:9s} precision {r['precision']} {r['precision_ci']}  recall {r['recall']} {r['recall_ci']}  "
              f"F1 {r['f1']} {r['f1_ci']}")
    d = res.get("delta_f1_rf_minus_threshold")
    if d:
        print(f"  F1 rf - threshold {d['estimate']} {d['ci']} (paired bootstrap)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
