# Evaluation hold-out AOIs

Frozen on **2026-12-04**.

The Uzbekistan AOIs below are **evaluation-only**. They are never used to train a
model and never used to tune thresholds, minimum patch size or any other
parameter. The threshold baseline (`threshold_v1`, dNDVI -0.20, 0.5 ha) was set
before these AOIs were run and was not changed after seeing their results.
Training data for later models (e.g. the Random Forest stage) must come from
elsewhere (the plan is the Ukraine forest-change dataset).

| File | Role | Geometry SHA-256 (first 16 hex) |
|---|---|---|
| `uz_demo_namangan.geojson` | demo | `4f2a81e8095c9110` |
| `uz_test_zaamin.geojson` | test | `88992ea46f299abc` |
| `uz_demo_bostanliq.geojson` | demo candidate | `956ab2f4b848948c` |
| `uz_control_ugam.geojson` | stable-forest control | `491c593b04eef024` |
| `uz_negative_syrdarya.geojson` | forest mask check | `0752513016e46fea` |

The hash is taken over the GeoJSON geometry with coordinates rounded to 7
decimals (`json.dumps(..., sort_keys=True)`). `ml/tests/test_holdout.py` fails if
a listed geometry changes. Properties (role, description) may be edited; the
geometry may not. To change the hold-out set, add new AOIs under new names with
a new freeze date instead of editing these.
