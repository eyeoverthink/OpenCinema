# Pi Commercial Studio 15

This is the actual native OpenCinema production pipeline inside the consolidated EyeOverThink project. It rebuilds the existing fictional Juniper & Rail tasting-box campaign. It is not a general-purpose advertising agent or a live business.

## Reproduce the commercial

Install the OpenCinema Python requirements from `backend/requirements.txt`, Node.js, and FFmpeg/FFprobe as described in the OpenCinema README. From the repository root:

```powershell
Set-Location opencinema
python pilot/tools/run_commercial.py --out exports/pi-commercial-15 --recorded-project ../deliverables/pi-director/commercial-r3.json --history ../deliverables/pi-director
```

Use a new output path every time. `--brief` selects an edited coffee-tasting-box recipe. The recorded project must contain the exact matching Pi scene dialogue; changed dialogue needs a new authorized recording or explicitly requested `--tts`. Local TTS was unavailable in the verification environment, so the successful run reused existing recordings, decoded their WAV samples, and derived new acoustic cypher cues. These cues estimate articulation; they are not phoneme recognition.

The native renderer produces an editable project, H.264/AAC MP4, SRT, per-frame renderer truth, a local automated exam, six learner stills with a separate examiner answer file, a recipe and reusable tool configuration/component. The tool recipe points to this source runtime; it is not a standalone exported copy of the editor. Historical revisions are copied as labelled historical evidence only via `--history`, allowed only for the exact shipped brief. This creates a fresh isolated simulated business database (72 credits, zero recorded sales); it never contacts customers or moves funds.

## Examine and hand off

```powershell
python pilot/tools/apex_handoff.py exports/pi-commercial-15/production-receipt.json --commercial
# Only to the approved local Apex instance, after reviewing the result:
python pilot/tools/apex_handoff.py exports/pi-commercial-15/production-receipt.json --commercial --apex http://127.0.0.1:5189 --send
```

Default is no upload. The handoff validates product and examiner hashes, all eight named checks, exact frame presentation timestamps, and A/V start/duration before POST. On successful POST it retrieves the media and compares its SHA-256. A failed readback is not successful intake; inspect the created item before retrying. The live instance could not be contacted through the verification environment's loopback sockets; no upload receipt exists. This does not grant commercial approval.

## Reproduce the checks

```powershell
python -m pytest -q tests/test_commercial_production.py tests/test_apex_handoff.py tests/test_cypher_import.py
node --test tests/commercial_voice.test.mjs
node --no-warnings --test tests/convergence_gate.test.cjs
```

Two 1280x720 rebuilds produced byte-identical MP4s matching the previously archived `../deliverables/pi-director/commercial-r3.mp4` (path relative to the OpenCinema folder), 401 frames at 25 fps, exact per-frame PTS, video and audio at zero start and 16.04 s duration, 8/8 automated checks. See the [release evidence](../../integrations/PiCommercial15-evidence.json). The source was rebuilt on the consolidated native Cypher and convergence release, not a different repository.

## Release boundary

A successful local automated rehearsal is not independent acceptance. The release gate remains held while atlas integration, gait verifier corrections, Academy and companion handoffs, and independent review are unfinished. Root-motion proxy playback and skeletal movement are separate capabilities; the commercial does not exercise a physical doorway crossing. Do not reuse any clearance claim for edited motion. The live services and federation ACLs have not been changed. No new private media, raw Relay rows, answer keys or databases are published by this change.
