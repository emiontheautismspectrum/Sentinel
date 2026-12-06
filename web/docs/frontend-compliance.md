# Front-end Audit & Compliance Report — Challenge 4 (Deforestation Detection)

Scope: `uzspace-web/` (Terraxis). Sources: **[C4]** `Deforestation Detection.pdf`, **[BOOK]** `Challenge Book Uzspace Hackathon.docx`, **[PRODUCT]** the front-end brief. The compliance prompt was read from `C:\Users\taras\Downloads\UZSPACE_CHALLENGE_4_FRONTEND_COMPLIANCE.md`. **The two source files ([C4] PDF and [BOOK] DOCX) were not available in the working environment and were not opened**; the rows below rely on the requirements as quoted in that prompt. Please re-check them against the originals.

Audited state: branch `main`, base commit `352a2a0` plus the uncommitted changes listed in section 5. Browser: built-in Chromium pane (dev server, `npm run dev`, port 5174) and Microsoft Edge via Playwright. Data mode throughout: **Mock / Demo** (`VITE_API_MODE=auto`, no backend running → `GET /api/health` returns 502 → built-in fixtures in `src/mocks/fixtures`).

## 1. Two separate conclusions

| | Verdict | Why |
|---|---|---|
| **Front-end readiness for integration** | **Partial — ready to integrate, not ready to claim compliance.** | The app builds, 73/73 unit tests and 33/33 e2e tests pass, all 7 routes are English-only and have no horizontal overflow at 360 px, the 3D Earth (new GLB) highlights Uzbekistan and hands off to the map, and an API client for `openapi.yaml` exists. Missing on the front end itself: the Zaamin/Bostanlyk selection flow, GeoJSON polygon export, accuracy-report view, a visible data-mode label, fluid body typography. |
| **End-to-end readiness for Challenge 4** | **Blocked.** | No analytics artifacts exist in the repository: no Zaamin/Bostanlyk AOI, no forest/non-forest raster, no 2018-vs-2025 NDVI result, no loss polygons, no GeoTIFF, no yearly table, no accuracy report. Everything the app shows is synthetic (`scripts/generate-demo-data.mjs`; an invented "Tashkent area" box 69.1–69.3°E, 41.2–41.35°N, six dates 14 May–20 Sep 2025). Nothing here may be presented as a Challenge 4 result. |

## 2. Requirements matrix

Statuses: `Pass`, `Partial`, `Fail`, `Blocked`, `Not applicable`, `Not checked`. Mode column: **M** = Mock / Demo, **S** = Real static data, **L** = Real live data.

| ID · prio | Requirement (source) | Status · mode | Evidence / finding | Owner · missing input · next check |
|---|---|---|---|---|
| MIN-1 · P0 | One target district, Zaamin or Bostanlyk ([C4] p.2 §5–6) | **Blocked** · M | App has a single synthetic area "Tashkent area" (`src/mocks/fixtures/territory.json`, `is_demo: true`). Zaamin/Bostanlyk exist nowhere in the code. 3D marker points at Tashkent (`geo.ts` `BEACONS`). | Analytics: district id, boundary GeoJSON (WGS84), CRS, processed extent. Then re-run the globe → map flow with that `district_id`. |
| MIN-2 · P0 | Forest / non-forest map | **Blocked** · M | No forest mask; the map shows an NDVI raster (synthetic PNG/WebP in `public/demo`). | Analytics: mask, classes, version. |
| MIN-3 · P0 | Loss map 2018 vs 2025, NDVI differencing | **Blocked** · M | Two-date NDVI comparison UI works (`/workspace`, change layer, swipe/blink) but on synthetic 2025 dates; no 2018 composite. | Analytics: 2018 and 2025 July–Aug composites, diff direction, thresholds. |
| MET-1 · P0 | 0.1–0.5 ha scale, yearly/monthly dating ([C4] p.1 §1,§3) | **Blocked** · M | UI shows areas in ha, but no resolution, minimum mapping unit or dating accuracy is stated, and none was validated. No sensitivity claim is made. | Analytics: pixel size, MMU, validation of small patches. |
| CORE-1 · P0 | Tree-cover GeoTIFF | **Blocked** | No GeoTIFF link or file. | Analytics: file, CRS, NoData, classes. |
| CORE-2 · P0 | Loss vector with `year`, `area`, `presumed_cause` | **Blocked** · M | Zone/plot objects carry area and a cause hypothesis (demo), but there is no GeoJSON/Shapefile export; only report JSON (`download.ts`). `year` semantics undefined. | Analytics + back end: schema (see handoff §4). |
| CORE-3 · P0 | Loss table by year and unit | **Blocked** · M | Plots page has a ranking table and a CSV plan export (`uzspace-plan-<year>.csv`, `;`-separated, BOM) with demo assumptions; not a by-year/by-unit loss table. | Analytics: aggregates and overlap rule. |
| CORE-4 · P0 | Interactive map with period selection and polygon export | **Partial** · M | Period (two-date pair, 15 pairs) selection works and drives the URL (`?from=&to=`); the map, panel and report JSON agree on dates (e2e `основной сценарий`). No polygon export to GeoJSON. | Front end: add GeoJSON export once the vector contract is agreed. |
| CORE-5 · P0 | Accuracy report: Hansen GFC, ≥50 points, P/R/F1 | **Blocked** | No report, labelled points or metrics anywhere; none are fabricated. | Analytics: labelled sample, Hansen version, confusion matrix, script. |
| METHOD-1 · P0 | July–Aug composites, snow, shadows, DEM/SAR | **Blocked** | No scene lists/config. Synthetic dates are May–Sep 2025 (not July–Aug composites). | Analytics. |
| METHOD-2 · P0 | GLAD/RADD coverage states, separate cause/confirmation statuses | **Blocked** | No fields for `Not checked / Outside coverage / Covered, no alert / Alert overlap`, nor separate detection / external-match / manual / field statuses. | Analytics: field schema; front end: add labels. |
| METHOD-3 · P1 | Extra validation, field check with SMC | **Blocked** | Post-hackathon, no log. | Analytics / field partners. |
| BONUS-1 · P2 | Monthly dating, logging vs fire, SAR, alerts | **Not applicable** | Not claimed. The Monitoring page has monitors/alerts screens on demo data only. | — |
| BONUS-2 · P2 | Extra zones | **Not applicable** | Not claimed. | — |
| RULE-1 · P0 | English working language | **Pass** (UI) | All 7 routes (`/`, `/workspace`, `/monitoring`, `/plots`, `/report`, `/about`, 404) contain no Cyrillic at default locale (script run in browser, 360 px). Default locale `en` (`docs/I18N.md`). Russian remains as an optional second locale. Docs are English. | — |
| RULE-2 · P0 | Deadline 6 Dec 2026 12:00 UTC+5, public GitHub | **Blocked** | Nothing pushed/submitted by this audit. | Team lead. |
| RULE-3 · P0 | AI disclosure, licences, originality | **Partial** | Inventory in handoff §7. Open: Earth GLB/texture licence unverified. | Team. |
| RULE-4 · P0 | README, ≤10 slides, ≤3 min video, pitch | **Not applicable** to front end | `uzspace-web/README.md` was **not** modified. Presentation, video, pitch and team README are out of scope. | Team lead. |
| RULE-5 · P0 | Evaluation criteria evidence index | **Partial** | Handoff §8 maps evidence per criterion; Validation and Data & Methods are explicit gaps. | Team. |
| FE-1 · P0 | Earth → district → smooth move → map | **Partial** · M | See section 4. New GLB loads; Uzbekistan outlined and filled; marker → camera dive → `/workspace`. Fallback without WebGL / "2D" quality passes (e2e). Not verified: keyboard selection of the marker (marker is a pointer-only mesh; the "Open workspace" button is the accessible path), reduced-motion run, Zaamin/Bostanlyk markers. | Front end: keyboard-selectable district list once districts exist. |
| FE-2 · P0 | States, English, section audit | **Partial** · M | Routes audited (section 3). Loading/empty/error states exist for analysis. **No visible Mock/Demo label** anywhere near the map, statistics or exports: a previous commit (`99b42cb`) removed it on purpose, which conflicts with [C4]/prompt rule "mark demo data next to map, statistics and export". Needs an owner decision. | Product owner. |
| FE-3 · P1 | Poppins, fluid type, polish | **Partial** | Poppins (`@fontsource/poppins`, OFL) is the UI font with Onest fallback; headings use `clamp()` with rem bounds (e.g. `text-[clamp(2.2rem,5.2vw,4.1rem)]`). Body text is a fixed 14 px; canvas labels name Poppins. 200 % zoom and contrast were not measured. | Front end. |

## 3. Route inventory

| Route | Result |
|---|---|
| `/` landing: 3D Earth, satellite, modules, live compare | Renders; "Open workspace" → dive → `/workspace` (verified). |
| `/workspace` | Dates, Show changes, swipe/blink, change layer, plot on map (e2e pass, demo data). |
| `/monitoring` | Renders, English, no overflow at 360. Demo data. |
| `/plots` | Four analyses, CSV export (e2e pass). |
| `/report` | Empty-state until an analysis runs ("The report is empty so far"). JSON/print export. |
| `/about`, `*` | Render, English. |

Overflow check at 360 px: `scrollWidth == clientWidth == 360` on all seven routes.

## 4. 3D Earth replacement (this session)

- New model `timeworx-world-4045.glb` is used by `src/scenes/orbit/Earth.tsx` via `src/assets/orbit/earth.glb` (`?url` import, so it also works in the standalone single-file build). It is a textured sphere: 8 737 vertices, 8192×4096 equirectangular albedo. `scripts/optimize-earth-glb.py` resamples the texture to 4096×2048: **4.8 MB → 1.35 MB**, geometry unchanged. Lite quality tier resamples to 2048×1024 at runtime.
- Orientation, derived from the vertex data: longitude 0° at +X, 90°E at −Z, north +Y. The geometry is baked into the scene's `llToVec` frame (rotation −90° about Y, scaled to `EARTH_R`), so beacons, the regional map and clouds line up without other changes. The old colour textures `earth-color-*.webp` were deleted (unused).
- **Uzbekistan** is found by the same Natural Earth outline (`world-atlas` 50 m) as before and drawn as a regional overlay. Its outline sits correctly over the Aral Sea, and the Caspian coast in the new texture (checked visually, not numerically). Contrast was increased (fill 0.28→0.42, dark under-stroke, overlay opacity 0.55→0.9) because the bright desert albedo hid it. The Tashkent beacon is unchanged.
- Not measured: frame rate / load time of the new model. Texture memory at 4096² with mipmaps is about 45 MB.

## 5. Defects found and fixed

| # | Defect | Fix | Files |
|---|---|---|---|
| 1 | `vite` missing → project would not start | `npm install` (not a code change). | — |
| 2 | i18n test "no Russian strings in code" failed on Windows (backslash paths, CRLF) — failed on clean HEAD too | Normalise separators, split on `\r?\n`. | `src/shared/i18n/i18n.test.ts` |
| 3 | 4 stale e2e tests (Russian button label; decimal comma; click during scroll-driven section) | English label; `0.34`; wait for the module tab to settle. | `e2e/demo-flow.spec.ts`, `e2e/plots.spec.ts` |
| 4 | Uzbekistan outline barely visible on the new bright texture | Contrast increase (section 4). | `src/scenes/orbit/world.ts`, `Earth.tsx` |
| 5 | Earth model | Replaced (section 4). | `Earth.tsx`, `src/assets/orbit/earth.glb`, `scripts/optimize-earth-glb.py`, `src/assets/orbit/README.md` |

Changed/added/deleted paths: the files above plus deleted `src/assets/orbit/earth-color-2048.webp`, `earth-color-4096.webp`; new `docs/frontend-compliance.md`, `docs/frontend-backend-handoff.md`.

## 6. Checks run

| Command | Result |
|---|---|
| `npx tsc -b` | OK |
| `npx vitest run` | 10 files, **73/73 passed** |
| `npx vite build` | OK (largest chunk: `maplibre-gl-worker` 1.6 MB, pre-existing warning) |
| `npx vite build --config vite.standalone.config.ts` | OK, `dist-standalone/index.html` 9.7 MB |
| `npx playwright test` (Edge, against dev server) | 33 tests: 29 passed on first run, 4 stale tests fixed and re-run green (`E2E_CHANNEL=msedge E2E_URL=http://localhost:5174`) |
| Browser, 360 px and desktop | Landing and workspace screenshots taken; console: only the expected `/api/health` 502 |

Not run: lint (no linter configured), 768 px and 200 % zoom passes, slow network, API error injection, wrong period, keyboard path through the 3D marker, `prefers-reduced-motion`, performance traces.

## 7. Remaining items

- **P0:** all analytics-dependent rows above (MIN-1…CORE-5, METHOD-1/2, MET-1). Decision on a visible data-mode label (FE-2). GeoJSON export. Licence of the Earth GLB.
- **P1:** keyboard-selectable district list; 768 px / 200 % zoom / contrast checks; fluid body typography; performance numbers for GLB and map.
- **P2:** none claimed.
