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


def test_aoi_table_from_files_and_metrics(tmp_path):
    import json

    aois = tmp_path / "aois"
    aois.mkdir()
    poly = {"type": "Polygon", "coordinates": [[[69, 41], [69.01, 41], [69.01, 41.01], [69, 41]]]}
    (aois / "a.geojson").write_text(json.dumps({"type": "Feature", "geometry": poly,
        "properties": {"name": "a", "role": "demo", "description": "plantation | orchard"}}))
    (aois / "b.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": poly, "properties": {"name": "b", "role": "control"}}]}))
    m = _metrics("run_a", (2023, 2024))
    m["aoi_id"], m["forest_before_ha"], m["reference"]["forest_2000_ha"] = "a", 80.18, 0.0
    table = report.render_aoi_table([m], aois)
    assert "| `a` | demo | 80.2 | 0.0 | plantation / orchard |" in table
    assert "| `b` | control | not run | not run |  |" in table

    doc = tmp_path / "validation.md"
    doc.write_text(f"x\n{report.AOI_START}\nSTALE\n{report.AOI_END}\ny\n{report.START}\nSTALE\n{report.END}\nz\n")
    path = tmp_path / "metrics.json"
    path.write_text(json.dumps(m))
    report.update_validation_doc([path], doc, aois)
    text = doc.read_text()
    assert "STALE" not in text and "| `a` | demo |" in text and "`run_a`" in text and text.endswith("z\n")
