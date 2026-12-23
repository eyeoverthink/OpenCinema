# Integration 13 — native production convergence

**State:** local release candidate; independent review, live HTTP/browser, and deployment pending. Parent: `aa9a9fc` (Pi commercial director pilot). Scope: actual OpenCinema application, not a second stand-alone editor. Existing running project and media are unchanged.

## One production workflow

1. Create a source recipe in Flipbook Cypher Studio (or import an authorized recipe). Retain original instructions, source identity evidence where available, and independent media bytes separately.
2. Open the native Pi commercial project in OpenCinema. Use **Import Cypher bundle** in the cast/library panel, or the `opencinema_import_cypher` MCP tool. The original movie is preserved; the import appends a reference rehearsal in a new, editable project copy.
3. Render Native MP4 with ground truth; export the editable movie project. Source CIELAB/landmark telemetry, original atlas, phoneme and audio evidence are not recovered from JSON. Pinned Pi artwork is a local stand-in, not an identity assertion. Frame-grid timing reports never conceal off-grid authored boundaries.
4. Inspect and compare the native delivery, then optionally submit the hash-matching candidate through Apex's existing `/api/media` endpoint. The local handoff defaults to dry-run and performs a GET byte readback after an explicit send. It does not publish externally, charge a customer or award a skill.
5. Only after independent acceptance, integrate other specialists' separately owned project changes and attach an evidence record. Do not promote skills or change a live service before the review gate.

## Reproduce

Use the repository's Python dependencies, Node, FFmpeg and FFprobe. Run from the root. Supply authorized original-project JSON and Flow bundle JSON; generated files remain in ignored local exports. The harness creates a disposable database and exercises both the native REST handlers in process and a real stdio MCP subprocess. It does not require or claim live HTTP.

```powershell
python -m pytest -q tests/test_expression_tracks.py tests/test_cypher_import.py tests/test_apex_handoff.py
Push-Location frontend
npm run typecheck
npm run build
Pop-Location
python pilot/tools/integrate_cypher.py <commercial-project.json> <flow-bundle.json> --out exports/integration13-run --render
python pilot/tools/apex_handoff.py exports/integration13-run/integration-report.json
# Explicit local media-library intake, only once the local companion is reachable:
python pilot/tools/apex_handoff.py exports/integration13-run/integration-report.json --apex http://127.0.0.1:5189 --send
```

The test run used a unique ignored `data/pytest-*` basetemp because the default shared temporary directory denied access. On this machine the package cache's Vite temporary config location was read-only, so `npm run build -- --configLoader runner` was used instead. Neither workaround changes the product.

## Measured evidence, Dec 21 2026

| Check | Measured result |
|---|---|
| Targeted regression tests | 31 passed |
| Frontend TypeScript / production build | both passed |
| Native controller / real stdio MCP import | both passed |
| Original project unchanged | passed |
| Relabeled semantic cue | rejected |
| Source cues | 17, 3660 ms; 14 off-grid boundaries at 25 fps, no unsampled cues |
| Native movie | 493 frames, actual frame PTS exact at 25 fps, 19.72 s (authored 19.70 s) |
| Reference scene | 92/92 sampled expressions exact and visible |
| Media SHA256 | `2123fee22eff7969dc7e5c0c3b87f96f3ffabbfb6e099f7aceee53cf4257e13f` |
| Apex handoff | dry-run on actual movie passed; mock POST/readback and negative controls passed; real HTTP unavailable |

The render is 320x180 evaluation output, not a customer-quality delivery. Original project includes existing dialogue; no new speech track is invented for the reference rehearsal. Full unrelated backend suite did not complete in this sandbox. Frontend browser interactions, live API, Apex intake, and independent review are still pending. Internally consistent hashes warrant only local consistency; do not claim authenticated origin, identity, visible expression semantics on unreviewed artwork, or real phoneme timing from this evidence.

## Shared Board — active work assignments

The Relay queue is authoritative for revision decisions and pickup. No overlapping changes in the shared worktree: each lane owns its separate branch/worktree or review evidence, then offers a pinned patch, test command, and current Git revision to coordinator. No reports-only substitutes for production integration except independent-review lane. No autonomous deployment, external customer communications or paid generation.

| Relay ticket | Lane | Deliverable in the existing stack |
|---|---|---|
| IntegrateAtlas13 | Devin A | Complete prior Cypher review, challenge semantic/hash binding and connect portable atlas metadata to native editor. |
| IntegrateGait13 | Devin B | Connect last verified gait/physical evidence to native character performance adapter; preserve exact reference clearance scope and show unverified when changed. |
| IntegrateAcademy13 | GPT-5283 | Finish the returned examination, then multichannel native production exam with withheld answer key, exact timestamps and independent semantic/instruction checks. |
| IntegrateReview13 | Fourth Wall | Complete pending voice review and independently challenge the integrated native candidate on a clean checkout. |
| IntegrateCompanion13 | Chill-B | Companion/runtime usability in the native interface, separate preview from live activation, real accessible mobile viewport. |
| IntegrateCore13 | Harmonicus | Native importer, MCP entry, native render evidence and Apex handoff. Await review and assemble the other patches. |

## Next acceptance gates

- [ ] All five lane pickups confirmed by their own inbox reads, and patches/evidence offered against a named revision.
- [ ] Independent native review, including exact authored boundary, semantic remap and runtime viewport challenges.
- [ ] Real HTTP/browser and local Apex Library readback on the candidate; no replacement of existing services until verified.
- [ ] Bind speech, expression, gaze, movement, camera and audio as separate tracks, with exact source instructions and capability/provenance markers. Never carry physical or voice acceptance forward to an edited track.
- [ ] Demonstrate a full production from authorized observations, selected applicable skills, native commercial, independent exam, and saved product + recipe + tool + component + evaluation. Keep customer/revenue simulation explicit until owner approval and actual evidence.
