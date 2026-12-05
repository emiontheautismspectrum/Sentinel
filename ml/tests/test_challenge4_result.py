"""result.json schema 1.1 (Challenge 4): only additions; 1.0 documents still validate."""

import copy
import json

import pytest

from pipeline import config
from pipeline.result import SCHEMA_VERSION, build_result, shape_errors

EXAMPLES = config.REPO_ROOT / "docs" / "examples"


def _layers(prefix="challenge4/zaamin"):
    return {"before_rgb": f"/layers/{prefix}/layers/rgb_2018.png", "after_rgb": f"/layers/{prefix}/layers/rgb_2025.png",
            "loss_mask": f"/layers/{prefix}/layers/loss_2018_2025.png", "bounds": [[39.5, 67.9], [40.3, 68.7]]}


def _v11():
    feat = {"type": "Feature", "id": 1,
            "geometry": {"type": "Polygon", "coordinates": [[[68.0, 39.6], [68.01, 39.6], [68.01, 39.61], [68.0, 39.6]]]},
            "properties": {"area_ha": 1.2, "cause": "logging", "became": None, "confidence": None, "id": 1,
                           "year": 2021, "dating": "majority_of_annual", "presumed_cause": "logging"}}
    period = {"id": "2018_2019", "kind": "annual", "year": 2019, "period_before": "2018-07-01/2018-08-31",
              "period_after": "2019-07-01/2019-08-31", "forest_mask": "ESA WorldCover 2020 v100",
              "stats": {"forest_area_ha": 13000.0, "loss_area_ha": 12.0, "loss_percent": 0.092},
              "layers": _layers(), "polygons_url": "/layers/challenge4/zaamin/periods/loss_2018_2019.geojson"}
    return build_result(run_id="challenge4/zaamin", aoi_id="zaamin", period_before="2018-07-01/2018-08-31",
                        period_after="2025-07-01/2025-08-31", forest_area_ha=13000.0, loss_area_ha=50.0,
                        polygons={"type": "FeatureCollection", "features": [feat]}, bounds=[[39.5, 67.9], [40.3, 68.7]],
                        model_version="threshold_v1", model_params={}, extra={
                            "periods": [period], "area": {"name": "zaamin"}, "downloads": {}, "summary": {},
                            "legend": {}, "notes": ["presumed cause"]})


def test_old_example_still_validates():
    old = json.loads((EXAMPLES / "result_v1.0.json").read_text(encoding="utf-8"))
    assert "schema_version" not in old
    assert shape_errors(old) == []


@pytest.mark.parametrize("name", ["result_v1.1_challenge4.json", "result_v1.1_challenge4_annual.json"])
def test_v11_examples_validate(name):
    doc = json.loads((EXAMPLES / name).read_text(encoding="utf-8"))
    assert doc["schema_version"] == "1.1"
    assert shape_errors(doc) == []
    # a 1.0 reader finds every 1.0 key with the 1.0 meaning
    for k in ("job_id", "aoi_id", "period_before", "period_after", "stats", "polygons", "layers", "model"):
        assert k in doc
    assert {p["kind"] for p in doc["periods"]} <= {"annual", "period"}


def test_v11_built_document_validates_and_is_a_superset():
    r = json.loads(json.dumps(_v11()))
    assert r["schema_version"] == SCHEMA_VERSION == "1.1"
    assert shape_errors(r) == []
    old_keys = {"job_id", "aoi_id", "period_before", "period_after", "stats", "polygons", "layers", "model"}
    assert old_keys <= set(r)


def test_v10_stays_strict():
    old = json.loads((EXAMPLES / "result_v1.0.json").read_text(encoding="utf-8"))
    bad = copy.deepcopy(old)
    bad["periods"] = []  # a 1.1 member in a 1.0 document
    bad["polygons"]["features"][0]["properties"]["year"] = 2020
    errs = " | ".join(shape_errors(bad))
    assert "unexpected key: periods" in errs and "properties must be exactly" in errs


def test_v11_errors():
    r = _v11()
    r["periods"][0]["kind"] = "monthly"
    r["periods"][0]["layers"]["bounds"] = [[40.3, 68.7], [39.5, 67.9]]
    r["periods"].append(copy.deepcopy(r["periods"][0]))
    del r["polygons"]["features"][0]["properties"]["became"]
    r["notes"] = "not a list"
    errs = " | ".join(shape_errors(r))
    for needle in ("kind must be", "periods[0].layers.bounds must be ordered", "ids must be unique",
                   "properties must include", "notes must be a list"):
        assert needle in errs
    assert shape_errors({**_v11(), "schema_version": "9.9"})[0].startswith("unknown schema_version")


def test_build_result_rejects_unknown_extra():
    with pytest.raises(ValueError):
        build_result(run_id="x", aoi_id="x", period_before="2018-07-01/2018-08-31",
                     period_after="2019-07-01/2019-08-31", forest_area_ha=1, loss_area_ha=0,
                     polygons={"type": "FeatureCollection", "features": []}, bounds=[[0, 0], [1, 1]],
                     model_version="v", model_params={}, extra={"surprise": 1})
