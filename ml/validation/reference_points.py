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

95 % confidence intervals: R +- 1.96 sqrt(V) for precision and recall (clipped
to 0..1); F1 = 2PR/(P+R) with a percentile interval from a stratified bootstrap
(config.RANDOM_SEED, 2000 resamples). Points labelled "unsure" or left empty are
excluded and counted; the remaining points of a stratum are treated as a simple
random sample of it.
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


def _ci(est: float | None, var: float | None, z: float) -> list[float] | None:
    if est is None or var is None:
        return None
    half = z * np.sqrt(max(var, 0.0))
    return [round(max(0.0, est - half), 4), round(min(1.0, est + half), 4)]


def _f1(p: float | None, r: float | None) -> float | None:
    if p is None or r is None or p + r == 0:
        return None if p is None or r is None else 0.0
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
    out["reference_loss_share"] = {"estimate": None if share is None else round(share, 4), "ci": _ci(share, share_var, z)}
    rng = np.random.default_rng(seed)
    for model, key in MODELS.items():
        m = {h: np.array([p[key] for p in by_h[h]], float) for h in strata}
        my = {h: m[h] * y[h] for h in strata}
        p_est, p_var = _ratio_estimate(my, m, N)
        r_est, r_var = _ratio_estimate(my, y, N)
        f1 = _f1(p_est, r_est)
        boot = []
        for _ in range(bootstrap):
            idx = {h: rng.integers(0, len(by_h[h]), len(by_h[h])) for h in strata}
            bp, _ = _ratio_estimate({h: my[h][idx[h]] for h in strata}, {h: m[h][idx[h]] for h in strata}, N)
            br, _ = _ratio_estimate({h: my[h][idx[h]] for h in strata}, {h: y[h][idx[h]] for h in strata}, N)
            bf = _f1(bp, br)
            if bf is not None:
                boot.append(bf)
        f1_ci = None
        if f1 is not None and boot:
            lo, hi = np.percentile(boot, [100 * (0.5 - level / 2), 100 * (0.5 + level / 2)])
            f1_ci = [round(float(lo), 4), round(float(hi), 4)]
        out["models"][model] = {
            "precision": None if p_est is None else round(p_est, 4), "precision_ci": _ci(p_est, p_var, z),
            "recall": None if r_est is None else round(r_est, 4), "recall_ci": _ci(r_est, r_var, z),
            "f1": None if f1 is None else round(f1, 4), "f1_ci": f1_ci,
            "mapped_loss_points": int(sum(m[h].sum() for h in strata)),
        }
    return out


def assess(points_path: Path, labels_path: Path) -> dict:
    meta = json.loads(points_path.read_text(encoding="utf-8"))
    labels = read_labels(labels_path)
    unknown = set(labels) - {p["id"] for p in meta["points"]}
    if unknown:
        raise PipelineError(f"{labels_path.name} has point ids not in {points_path.name}: {sorted(unknown)[:5]}")
    res = estimate(meta["points"], labels, meta["stratum_pixels"])
    res.update({"aoi": meta["aoi"], "period_before": meta["period_before"], "period_after": meta["period_after"],
                "model_versions": meta["models"], "labels_csv": labels_path.name,
                "method": "stratified estimators, Stehman (2014) / Olofsson et al. (2014); F1 CI by stratified bootstrap"})
    out = points_path.parent / f"reference_{meta['aoi']}.json"
    out.write_text(json.dumps(res, indent=1), encoding="utf-8")
    return res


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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
