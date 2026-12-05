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

**Exception (2026-12-05, owner's Challenge 4 brief).** The minimum patch of the
Challenge 4 district product (`python -m pipeline.challenge`) is chosen between two
pre-set values, 0.1 and 0.5 ha, by a rule written down before the run
(`config.C4_MIN_PATCH_*`): if `uz_control_ugam` maps under 1 ha of loss at 0.1 ha
(July-August, 2018-2025), 0.1 ha, otherwise 0.5 ha. The owner asked for this rule, so
for that one parameter of that product `uz_control_ugam` is no longer untouched.
`uz_demo_bostanliq` is run at both values only to report the effect. The dNDVI
threshold and everything in `threshold_v1` stay as frozen above.

## Level 2: Central Asia (added 2026-12-04)

Frozen on **2026-12-04**, before any model was run on them. Found by
`ml/tools/find_aois.py` (Hansen loss 2022-2024 inside treecover2000 >= 30 %, box
entirely inside the country, most loss first); the periods to run are in each
file's properties. Evaluation-only, like the Uzbekistan AOIs: never used for
training, sampling, threshold choice or any tuning. Tajikistan has no AOI: its best
4 x 4 km box holds 0.6 ha of such loss (0.8 ha even at treecover2000 >= 10 %), too
little to measure anything next to a 0.5 ha minimum patch.

| File | Role | Geometry SHA-256 (first 16 hex) |
|---|---|---|
| `ca_kyrgyzstan_1.geojson` | evaluation, Level 2 | `bb56e72ff63e4f70` |
| `ca_kyrgyzstan_2.geojson` | evaluation, Level 2 | `aaddae93ea98a9ff` |
| `ca_kazakhstan_1.geojson` | evaluation, Level 2 | `5c39d5e9cf521a9e` |
| `ca_kazakhstan_2.geojson` | evaluation, Level 2 | `a8553c66ff2e84ea` |

The hash is taken over the GeoJSON geometry with coordinates rounded to 7
decimals (`json.dumps(..., sort_keys=True)`). `ml/tests/test_holdout.py` fails if
a listed geometry changes. Properties (role, description) may be edited; the
geometry may not. To change the hold-out set, add new AOIs under new names with
a new freeze date instead of editing these.
