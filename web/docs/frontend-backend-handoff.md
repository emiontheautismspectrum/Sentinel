# Backend Integration Handoff — Terraxis front end (Challenge 4)

Companion to `docs/frontend-compliance.md`. Everything marked **Proposed** is a suggestion for the analytics/back-end owners; nothing here is agreed.

## 1. Verified run

```powershell
cd uzspace-web
npm install            # 268 packages, 0 vulnerabilities (Node with npm; vite is a devDependency)
npm run dev            # http://localhost:5173 (5174 if busy)
npm run typecheck ; npm test ; npm run build
$env:E2E_CHANNEL='msedge'; $env:E2E_URL='http://localhost:5173'; npm run test:e2e
npm run build:standalone   # single HTML file, dist-standalone/index.html
```
Verified on Windows 11, `main` @ `352a2a0` + uncommitted changes (see compliance report §5): typecheck OK, 73/73 unit tests, both builds OK, e2e green (33).

## 2. Configuration (no secrets in the repo)

| Variable | Default | Meaning |
|---|---|---|
| `VITE_API_MODE` | `auto` | `auto`: back end if `/api/health` answers, else built-in fixtures. `mock`: always fixtures. `real`: always back end. |
| `VITE_API_URL` | `/api/v1` | Territory/dates/analyses API. |
| `VITE_BACKEND_URL` | `/api` | UzSpace API (Go + ML worker) used by monitoring and live plots. |
| `VITE_PROXY_TARGET` | `http://localhost:8080` | Dev/preview proxy for `/api` and `/layers`. |
| `VITE_API_TOKEN` | empty | Bearer token; it is compiled into the bundle, so do not use it for a public site. |

**Silent fallback:** in `auto` mode a failed health probe switches to demo fixtures without any on-screen notice. [C4]-style honesty requires either a visible data-mode label or `VITE_API_MODE=real` for the public build. The visible label was removed in commit `99b42cb`; restoring it needs the product owner's decision.

`README.md` and `.env.example` refer to `openapi.yaml`. **It is not in this repository**; the contracts below are inferred from `src/entities/*/dto.ts` and `src/shared/api/backend.ts`.

## 3. Entities and contracts

| Entity | Owner | Delivery today | Contract status |
|---|---|---|---|
| Territory (AOI + `bbox`, boundary GeoJSON, `is_demo`) | Analytics | `GET /api/v1/territory`, fixture `territory.json` | **Existing** (Zod in `entities/territory/dto.ts`). Needs real `district_id`, CRS statement, processed-extent vs district-extent. |
| Dates / periods | Analytics | `GET /api/v1/dates` (6 scene dates + 8-bit NDVI raster per date) | **Existing**. Only a date *pair* is selectable; 2018-vs-2025 is not representable. |
| Analysis for a pair | Analytics / ML worker | `GET /api/v1/analyses?from=&to=` (404 `PAIR_UNAVAILABLE` + `availablePairs`) | **Existing**. |
| Forest / non-forest layer | Analytics | none | **Proposed**: COG GeoTIFF or XYZ tiles under `/layers`; classes 1 Forest, 2 Non-forest, 255 NoData; EPSG:4326 or EPSG:32642; version + source composite dates in metadata. |
| Loss polygons + export | Analytics + back end | none (report JSON only) | **Proposed**: GeoJSON FeatureCollection, WGS84, lon/lat order, `Polygon/MultiPolygon`; properties below. |
| GeoTIFF download | Analytics | none | **Proposed**: stable URL + `Content-Disposition`, CORS `GET`. |
| Yearly table | Analytics | none | **Proposed**: JSON rows `{unit_id, unit_name, year, area_ha, n_polygons}` + the rule for polygons crossing unit borders. |
| Accuracy report | Analytics | none | **Proposed**: JSON `{hansen_version, n_points, tp, fp, fn, tn, precision, recall, f1}` plus link to the labelled points and the script; zero-denominator → `null`, not `0`. |
| Monitoring / plots (live) | Back end | `src/shared/api/backend.ts` (Bearer, Zod, unified error body `{error:{code,message}}`) | **Existing**, contract file missing from repo. |

**Proposed loss-polygon properties:** `id` (string), `district_id`, `year` (integer or `null` when only an interval is known), `date_interval` (`"2018/2025"` style), `date_precision` (`year`|`interval`), `area_ha` (number, geodesic / equal-area), `presumed_cause` (`Unknown` allowed, nullable), `cause_basis` (free text/array: NBR, FIRMS, roads…), `detection_status`, `external_match` (`Not checked`|`Outside coverage`|`Covered, no alert`|`Alert overlap`), `manual_check` (nullable), `field_check` (nullable), `source`. No invented confidence percentages. Shapefile, if offered, needs a field-name map (DBF 10-character limit); GeoJSON stays primary.

## 4. Integration order

1. Analytics delivers: AOI for Zaamin or Bostanlyk, forest/non-forest, 2018–2025 loss polygons (GeoJSON), GeoTIFF, metadata (scene dates, masks, CRS, resolution, MMU).
2. Back end serves them (CORS, caching headers, versions).
3. Front end: new territory entry + keyboard-selectable district list, `BEACONS` coordinates from the real AOI (`src/scenes/orbit/geo.ts`), layers in the workspace map, GeoJSON export filtered by district and period, data-mode label.
4. Accuracy-report view after the report exists.

## 5. Re-verification criteria

- Open the globe → select the district (mouse, keyboard, no-WebGL) → map shows the same `district_id`, boundary and extent.
- Period change changes the polygon set; exported file opens in QGIS with the right CRS, fields and filter.
- Table totals equal the sum of polygon areas under the agreed overlap rule.
- Empty period shows "No results in this period" only for a valid empty response; API error shows an error, never fixtures.
- Re-run `npm run typecheck`, `npm test`, `npm run test:e2e`.

## 6. Known limits

- All current data is synthetic; AOI is not a Challenge 4 district.
- Globe: pointer-only marker, one marker only; Earth model is a low-poly sphere (8 737 vertices) with a flat overlay for the outline.
- Large chunks: `maplibre-gl-worker` 1.6 MB, `geo` 0.76 MB.
- Performance of the 3D scene and map was not measured.

## 7. AI disclosure, licences, provenance, own contribution

| Item | Facts |
|---|---|
| Code | Written in this repository with Claude Code (Claude Sonnet 5.5) assistance; commits carry a `Co-Authored-By` trailer. This audit session (Earth swap, test fixes, both reports) was AI-assisted and reviewed only by running the checks in compliance report §6. The team must describe its own contribution and review. |
| `earth.glb` | Supplied by the project owner as `timeworx-world-4045.glb`. **Licence and author unknown**; the texture resembles a NASA Blue Marble composite (public domain) but this is not verified. Confirm before public submission. |
| Cloud and topography textures | NASA SVS / NOAA CPC / NASA Earth Observatory (see `src/assets/orbit/README.md`). |
| Country borders | Natural Earth via `world-atlas` (public domain). |
| Satellite model | `public/models/satellite.glb` (Tripo-generated per commit history; licence terms to be confirmed by the team). |
| Fonts | Poppins (OFL), Onest and Doto (OFL) via `@fontsource`. |
| Data | Synthetic NDVI rasters and plots from `scripts/generate-demo-data.mjs`. No real satellite data is bundled. |

## 8. Evidence index by criterion

| Criterion (weight) | Evidence | Gap |
|---|---|---|
| Working solution + demo (30 %) | Builds, tests, e2e; globe → workspace flow | Not on real data |
| Data and methods (20 %) | none from analytics in repo | Sources, versions, composites, masks, CRS, MMU |
| Validation (20 %) | none | Accuracy report |
| Reproducibility (15 %) | Section 1 | Data access and processing steps |
| Independent contribution (15 %) | Section 7 | Team statement |

## 9. Blockers needing others

- **Analytics:** everything in section 3 marked Proposed; AOI; validation.
- **Back end:** serving layers/exports; `openapi.yaml`.
- **Team lead:** GLB licence, public GitHub, submission, README, slides/video/pitch, decision on the data-mode label.
