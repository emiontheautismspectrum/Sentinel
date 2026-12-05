# Challenge 4 deliverables (Zaamin and Bostanlyk districts)

Copied from `data/results/challenge4/<district>/` by `ml/tools/package_c4_outputs.py` on 2026-12-05 17:35 UTC. Pipeline code: commit `349ff22`, `a44d4fb` (recorded by each run at its start, `ml/pipeline/` clean; unchanged up to the commit of this folder). Method, accuracy and limitations: `docs/validation.md`, section Challenge 4.

Total size 81.6 MB (PNG 76.5, GeoTIFF 4.0, GeoJSON 0.9, CSV/JSON 0.2 MB) (README not counted). Over the 50 MB limit; nothing was left out. GeoTIFFs copied as produced (already DEFLATE-compressed and tiled).

| District | Run finished (UTC) | Pairs | FIRMS checked | Roads checked | dNDVI normalised | Files |
|---|---|---|---|---|---|---|
| zaamin | 2026-12-05T15:04:34Z | all | True | True | True | 30 |
| bostanlyk | 2026-12-05T17:04:20Z | all | True | True | True | 30 |

## Files (per district folder)

| File | Content | CRS | Units / values |
|---|---|---|---|
| `loss_<d>.geojson` | forest-loss polygons, one per connected region of one loss year (dated layer) | EPSG:4326 (WGS 84 lon/lat) | `area_ha` hectares (computed in UTM 42N); `year` = after-year of the first July-August pair with loss, null = undated; `presumed_cause` fire / logging / degradation with `cause_confidence` and `cause_evidence`; `mean_dndvi` (background-normalised when dNDVI normalised = True), `mean_dnbr`, `mean_dndbi` unitless index differences; `firms_count` hotspots within 1 km; `construction_signal` true / false / null |
| `loss_2018_2025_<d>.geojson` | the mandatory 2018->2025 pair alone | EPSG:4326 | as above; `year` = most common dated year of its pixels |
| `periods/loss_<y0>_<y1>.geojson` | one layer per pair | EPSG:4326 | as above |
| `summary_<d>.csv` | loss area and polygon count by year x presumed cause, totals, the 2018->2025 pair, per OSM protected area | - | `area_ha` hectares, `polygons` count |
| `result.json` | result contract 1.1 (`docs/examples/`), summary, legend, notes, params | EPSG:4326 for geometries | paths under `downloads` / `layers` are the web app's URLs, not paths in this folder |
| `tree_cover_<d>.tif` | uint8, band 1 forest mask of pairs before 2021, band 2 forest mask of pairs from 2021, band 3 WorldCover 2020 + 2021 tree cover before the forest-context filter | EPSG:32642 (UTM 42N), 10 m pixels | 1 forest / tree, 0 not, 255 outside the district |
| `loss_year_<d>.tif` | uint16 loss year | EPSG:32642, 10 m | 2019-2025 year of first detection, 1 undated (only 2018->2025), 0 no loss, 255 no data |
| `layers/*.png` | web layers: `loss_year.png`, `loss_<y0>_<y1>.png` per pair, `rgb_<year>.png` true colour of each July-August composite | Web Mercator (EPSG:3857) | 8-bit RGBA; pixel size in `result.json` params `layer_pixel_m` |
