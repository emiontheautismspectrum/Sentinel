import json

import numpy as np

from pipeline.postprocess.vectorize import polygonize, to_feature_collection
from pipeline.result import build_result, shape_errors


def _result(utm_grid, forest_ha=100.0):
    mask = np.zeros(utm_grid.shape, bool)
    mask[0:10, 0:10] = True
    fc = to_feature_collection(polygonize(mask, utm_grid, 0.5), utm_grid)
    return build_result(
        run_id="example_20240101T000000Z",
        aoi_id="example",
        period_before="2023-06-01/2023-08-31",
        period_after="2024-06-01/2024-08-31",
        forest_area_ha=forest_ha,
        loss_area_ha=1.0,
        polygons=fc,
        bounds=[[41.5, 69.9], [41.6, 70.0]],
        model_version="threshold_v1",
        model_params={"dndvi_threshold": -0.2},
    )


def test_result_matches_contract_and_is_json(utm_grid):
    r = json.loads(json.dumps(_result(utm_grid)))
    assert shape_errors(r) == []
    assert list(r) == ["job_id", "aoi_id", "period_before", "period_after", "stats", "polygons", "layers", "model"]
    assert r["stats"] == {"forest_area_ha": 100.0, "loss_area_ha": 1.0, "loss_percent": 1.0}
    assert r["layers"]["before_rgb"] == "/layers/example_20240101T000000Z/before_rgb.png"
    assert len(r["polygons"]["features"]) == 1


def test_zero_forest_gives_warning_not_division_error(utm_grid):
    r = _result(utm_grid, forest_ha=0.0)
    assert r["stats"]["loss_percent"] == 0.0
    assert r["warnings"] and shape_errors(r) == []


def test_shape_errors_detects_violations(utm_grid):
    r = _result(utm_grid)
    del r["stats"]["loss_percent"]
    r["layers"]["bounds"] = [[41.6, 70.0], [41.5, 69.9]]  # north/south swapped
    r["extra"] = 1
    r["polygons"]["features"][0]["properties"]["foo"] = 1
    errs = " | ".join(shape_errors(r))
    for needle in ("stats", "bounds", "unexpected key: extra", "properties"):
        assert needle in errs
