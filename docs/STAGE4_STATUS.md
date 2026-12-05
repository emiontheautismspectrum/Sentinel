# Challenge 4, stage 4: handoff status

Written 2026-12-05 19:00 (+05) so that work can continue after a context reset. Worktree
`C:\Projects\Sentinel-c4`, branch `ml/challenge4` (from `ml/training`). Read this file first.

Rules that still apply: English in code, docs and commits (chat with the owner in Russian);
small commits ending with the Co-Authored-By line; no push, merge or rebase; no tuning on
HOLDOUT AOIs or the Zaamin labels; nobody labels points except the owner; never print, copy or
commit secrets (`ml/.env`); never delete or overwrite without an explicit yes (move to
`_superseded/` instead).

## How to run things

- Python: `C:/Projects/Sentinel/ml/.venv/Scripts/python.exe`.
- Wrapper: `C:/Users/user/AppData/Local/Temp/claude/s/176335451766/scratchpad/c4env.py <module> args`
  sets `SENTINEL_DATA_DIR=C:/Projects/Sentinel-c4/data`, loads the main `C:/Projects/Sentinel/ml/.env`
  (values never printed) and runs a module of the worktree. Example:
  `cd <scratchpad>; $PY c4env.py pipeline.challenge --district bostanlyk --allow-long`.
- Tests: `cd C:/Projects/Sentinel-c4/ml && $PY -m pytest -q -p no:cacheprovider` (all pass at 3c7bd2c).
- Scratchpad logs: `C:/Users/user/AppData/Local/Temp/claude/s/176335451766/scratchpad/`.

## Final state 22:45: stage 4 finished (nothing running)

- Chain v4 was stopped by the host for low memory after Zaamin (complete on a44d4fb); Bostanlyk was rerun alone
  (`post_chain4b.sh`, commit 349ff22, ml/pipeline identical). Numbers unchanged from the earlier runs.
- Committed: Zaamin package 349ff22 (21.9 MB); report code 2d4194a (cause on dNDVI_rel vs raw, FIRMS window
  limitation); docs + examples ec0abbb; Bostanlyk package + README 7faa6f1 (total 81.6 MB, PNG 76.5 MB, GeoTIFFs
  already DEFLATE + tiled, nothing left out). Vault updated. Not pushed.
- Open for the owner: label `data/label_sheets/c4_bostanlyk_2023_2024/`; decide whether the logging rule keeps
  dNDVI_rel (published) or raw dNDVI (3 Bostanlyk polygons change, Zaamin none); review and merge.
- Second review (after the fixes): the docs claim about the FIRMS window was wrong and is corrected (the 2018->2025
  layer and result.json use the seven-year window for every polygon). Not fixed (code frozen by the owner; the
  packaged runs are not affected: per-district processes, deliverables older than run.json, FIRMS cache complete):
  (a) run.json is written last and not removed at run start, so a crashed dirty rerun could leave new deliverables
  with an old clean run.json; (b) `--district all` reads the commit at the start of each district, not of the
  process; (c) the FIRMS 3 h deadline is not checked after a refused batch, so an alternating full/free status can
  loop.

## Update 20:20 (superseded by the final state above)

- Chain v3 finished without failures: Bostanlyk main run with FIRMS (3726 hotspots), Zaamin causes with
  FIRMS (2879 hotspots), Bostanlyk Hansen + context, radiometry for both districts (no 2022 step).
- Done: old sheets moved to `data/label_sheets/_superseded/`; new sheet
  `data/label_sheets/c4_bostanlyk_2023_2024/` (60 points, 30/30, not labelled).
- Adversarial review done; fixes committed d1889a9 (FIRMS fetch), 055c6ed (run.json records the commit and
  a dirty flag; series key has the background bin; cause rules declared to use dNDVI_rel), a44d4fb
  (packaging checks the recorded commit; +-1 year text corrected).
- Running: `bash <scratchpad>/post_chain4.sh` -> `post_chain4.log`: for zaamin then bostanlyk: main run,
  `_nofilter` run (series recomputed: new key), Hansen nf + main `--common-with`, context, archa. From cache,
  0 credits. Raw, control and demo runs are NOT rerun (code changes do not touch detection).
- Then: steps 7-12 below (examples, docs, packaging dry-run + size report, commit, vault, final report).

## Running now (19:00)

| What | Shell / command | Log |
|---|---|---|
| Chain v3 (background bash) | `bash <scratchpad>/post_chain3.sh` | `<scratchpad>/post_chain3.log` (step lines), per step below |
| Its current step: Bostanlyk main run, normalised dNDVI + filter + FIRMS | `pipeline.challenge --district bostanlyk --allow-long` | `<scratchpad>/p3_bostanlyk.log`; at 18:56 it was waiting for the FIRMS 10-minute window, 1062 of 1572 requests left (about 25 min more) |

Remaining steps of `post_chain3.sh`, in order (each logs to `<scratchpad>/<name>.log`):

1. Bostanlyk main run (running; `p3_bostanlyk.log`).
2. Zaamin causes with FIRMS: `pipeline.challenge --district zaamin --allow-long` (cached series; FIRMS
   cache complete) -> `p5_zaamin_firms.log`; then `validation.c4_context --run zaamin` -> `c5_zaamin.log`.
3. Bostanlyk Hansen: `validation.challenge4 hansen --run bostanlyk_nofilter --district bostanlyk`,
   `... --run bostanlyk_rawdndvi --district bostanlyk`, `... --district bostanlyk --common-with bostanlyk_nofilter`
   -> `h3_bostanlyk_nf.log`, `h3_bostanlyk_raw.log`, `h3_bostanlyk.log`; context `c3_bostanlyk.log`.
4. Radiometric table for both districts: `validation.c4_radiometry --district all` -> `r3_all.log`
   (control already done: `data/results/challenge4/radiometry/uz_control_ugam.json`).

If the chain died: rerun the missing steps by hand, in this order. Results are under
`C:/Projects/Sentinel-c4/data/results/challenge4/`.

## Finished

- Downloads (openEO, July-August composites 2018-2025, cached under `data/cache/c4/composites/`):
  Zaamin 6 new jobs, 73 credits, 27.9 min; Bostanlyk 6 new jobs, 108 credits, 58.7 min.
- Zaamin, all from cache: `zaamin` (normalised + filter), `zaamin_rawdndvi`, `zaamin_nofilter`
  (normalised, no filter); Hansen for all three (`accuracy_hansen.json`, incl. common domain and
  +-1 year); context check. Zaamin causes were computed WITHOUT FIRMS (key problems, see below):
  step 2 above redoes them.
- Control `stage4_uz_control_ugam` (normalised) and `stage4_uz_control_ugam_rawdndvi`.
- Demo `stage4_uz_demo_bostanliq` and `stage4_uz_demo_bostanliq_nofilter` (normalised) with Hansen.
- Bostanlyk comparison runs: `bostanlyk_rawdndvi` (16.3 min) and `bostanlyk_nofilter` (21.0 min),
  both `--no-firms` (causes not needed for the comparison).
- Mask effect (`data/results/challenge4/mask_effect/*.json`) for both districts and both demo AOIs;
  stage-3 results kept in `data/results/challenge4/_stage3/`.
- FIRMS: the key was commented out in `C:/Projects/Sentinel/ml/.env`; the owner approved
  uncommenting that one line (done 17:31). The area API takes 1-5 days per request and one request
  costs about 10 of the key's 5000 transactions per 10 minutes; `ancillary.firms_hotspots` now sends
  batches that fit the key status and waits otherwise. Zaamin FIRMS cache complete (2879 hotspots).
- Code commits 330958f .. 3c7bd2c (see `git log 2bd9265..HEAD`). `ml/tools/package_c4_outputs.py`
  is written but not run.

Zaamin results so far (normalised vs raw dNDVI, filter on): all loss 11.74 ha / 22 polygons vs
51.74 / 95; share in 2021 + 2025: 0.17 vs 0.86; control false positives 0.00 vs 0.53 ha. Hansen:
2020_2021 +-1 year strict P/R/F1 0.82/0.29/0.43 vs 0.10/0.64/0.17; 2021_2022 0.67/0.37/0.48 vs
0.82/0.23/0.36; 2018_2025 0.23/0.28/0.25 vs 0.26/0.63/0.37 (worse; only 5.7 ha of Hansen loss).
Judged "not clearly worse" -> continue.

## After the chain

5. Comparison raw vs normalised vs no-filter: in the report (`validation/challenge4_text.py`,
   sections "Background normalisation" and "Before / after the forest-context filter").
6. Bostanlyk label sheet: MOVE (never delete) `data/label_sheets/c4_bostanlyk_2018_2025/` and
   `data/label_sheets/c4_uz_demo_bostanliq_2020_2021/` into `data/label_sheets/_superseded/`, then
   `validation.challenge4 label-sheet --district bostanlyk --n 60` (>= 50 points, strata as before,
   July-August; default pair = annual pair with the largest mapped loss). Do not label it.
7. `docs/examples/result_v1.1_challenge4.json` <- indented copy of `data/results/challenge4/zaamin/result.json`;
   `result_v1.1_challenge4_annual.json` <- `stage4_uz_control_ugam/result.json`; run the tests.
8. `docs/validation.md`: `validation.challenge4 report --zaamin-reference
   C:/Projects/Sentinel/data/label_sheets/uz_test_zaamin/reference_uz_test_zaamin.json`; read the
   generated section and check every claim against the numbers (LIMITS text is partly static).
9. `outputs/challenge4/`: `python ml/tools/package_c4_outputs.py --dry-run` (report the size first;
   about 60 MB expected because of the PNG layers; GeoTIFFs are already DEFLATE + tiled, so they are
   kept), then without `--dry-run`; commit `outputs/challenge4/` with its README.
10. Adversarial review (fresh agent, read-only) of the code changes since 5dc5939; fix findings.
11. Vault: update Status / Next steps in `C:\Projects\Obisidian\2B\01 Projects\Sentinel.md`, a line on
    top of `04 Claude Memory/Journal.md`, run `python C:\Projects\Obisidian\_tools\graph_sync.py`.
12. Final report to the owner in Russian: credits and runtimes; mask before/after (areas, polygons
    removed, 5 largest stage-3 polygons kept/removed per district); loss by year x cause per district
    (ha, count), undated, 2018->2025 total; Hansen P/R/F1 per year before/after the filter, raw vs
    normalised, exact and +-1 year; radiometric table and conclusion; FIRMS used; commits.

## Decisions already made (do not reopen)

- Background normalisation: per pair, dNDVI_rel = dNDVI - median dNDVI of stable forest (filtered
  forest mask, domain, valid both years, minus raw threshold loss; one pass). Raw variant behind
  `--raw-dndvi`. `config.C4_DNDVI_NORMALISE = True`.
- Threshold -0.20 and minimum patch 0.5 ha unchanged.
- Forest mask: union of WorldCover 2020 and 2021 tree cover for pairs before 2021, WorldCover 2021
  from 2021. Forest-context filter: 8-connected patch >= 5 ha and more than 30 m from WorldCover
  cropland (40) or built-up (50) of the same year(s). Values fixed, not tuned.
- Causes: fire needs a FIRMS hotspot for medium/high (dNBR alone -> low); construction_signal
  (dNDBI >= 0.10 and road <= 200 m) without a FIRMS hit -> logging "clearing/construction", never
  fire (medium with FIRMS checked, low without). Schema stays 1.1 (optional fields only).
- openEO: at most 2 concurrent jobs (keep it; it works).
- No push, no merge; no labelling by Claude.

## Credits

- Stage 4 downloads: 181 credits (Zaamin 73, Bostanlyk 108). Everything else ran from cache (0).
- Composites behind the district runs in total: Zaamin 108, Bostanlyk about 140 (incl. stage 3).
- Known openEO usage this month before stage 4: 163 credits; allowance 10,000 per month
  (CDSE docs); the balance itself cannot be read from the API (check the CDSE dashboard).
