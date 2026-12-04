import pytest

from pipeline import report
from pipeline.reference.hansen import label_coverage


@pytest.mark.parametrize("years,coverage,needle", [
    ((2023, 2024), "complete", None),
    ((2025, 2025), "complete", None),
    ((2024, 2026), "partial", "labels for 2026 are missing"),
    ((2025, 2027), "partial", "labels for 2026-2027 are missing"),
    ((2026, 2027), "none", "not computed"),
])
def test_label_coverage(years, coverage, needle):
    got, msg = label_coverage(*years, last_year=2025)
    assert got == coverage
    assert (msg is None) if needle is None else (needle in msg)


def _metrics(run_id, years, coverage=None, cm=True):
    m = {
        "run_id": run_id, "aoi_id": "a", "period_before": "2024-06-01/2024-08-31", "period_after": "2026-06-01/2026-08-31",
        "forest_before_ha": 10.0, "domain": {"area_ha": 10.0},
        "reference": {"loss_years": list(years)},
        "model": {"params": {"dndvi_threshold": -0.2}},
        "confusion_matrix": {"tp": 5, "fp": 1, "fn": 2, "tn": 100} if cm else None,
        "precision": 0.8333 if cm else None, "recall": 0.7143 if cm else None, "f1": 0.7692 if cm else None,
        "iou": 0.625 if cm else None,
        "loss_area_ha": {"pipeline": 0.06, "hansen_in_domain": 0.07 if cm else None},
    }
    if coverage:
        m["reference"]["label_coverage"] = coverage
    return m


def test_rows_mark_label_coverage():
    complete = report.row(_metrics("a", (2023, 2024)))  # old metrics file without label_coverage
    partial = report.row(_metrics("b", (2024, 2026), "partial"))
    none = report.row(_metrics("c", (2026, 2027), "none", cm=False))
    col = report.COLUMNS.index("Labels")
    assert complete[col] == "complete"
    assert partial[col] == "labels incomplete (lower bound)" and partial[report.COLUMNS.index("Precision")] == "0.833"
    assert none[col] == "beyond Hansen coverage"
    assert none[report.COLUMNS.index("Precision")] == "not computed" and none[report.COLUMNS.index("TP")] == "not computed"
    # legacy file whose window is partly uncovered is still marked
    assert report.row(_metrics("d", (2024, 2026)))[col] == "labels incomplete (lower bound)"
