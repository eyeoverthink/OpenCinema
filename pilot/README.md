# Pi Commercial Studio pilot

This local pilot turns one commissioned-style brief into an editable OpenCinema production and an MP4. Juniper & Rail is a fictional client. Its review and budget operate in simulated studio credits. The Academy records technical passes, and promotion requires a separate human review.

## Open the pilot

Run the OpenCinema companion and use **Open project** to load the final project. The hosted copy on this computer is [OpenCinema](http://127.0.0.1:8007/?project=juniper-rail-001-r3). Play from the timeline and scrub to the final shot. Use **Render → Render Native MP4** for the composite. Select **Export renderer ground truth** to request the corresponding JSONL evidence. The separate Blender file packages Pi's first spoken line and the approved portrait set.

## Produce and examine a commercial

Run these commands from the OpenCinema repository with FFmpeg, FFprobe, Python, Node and the adjacent Character Studio code. On this machine the Character Studio repository folder is Pi-Portrait-Room. The voice adapter uses the local operating system voice. Each brief uses three shots. The format, dialogue, client, offer and call to action are editable. The production tool currently provides the supplied coffee set and three-shot composition.

```powershell
python -m venv .venv
& .venv/Scripts/python.exe -m pip install -r backend/requirements.txt
New-Item -ItemType Directory -Force data/pilot | Out-Null
node pilot/tools/voice.mjs ../Pi-Portrait-Room/engine pilot/brief.json data/pilot/voice.json
& .venv/Scripts/python.exe pilot/tools/produce.py --out exports/pi-director --revision 3
& .venv/Scripts/python.exe pilot/tools/examine.py exports/pi-director 3
& .venv/Scripts/python.exe pilot/tools/academy.py exports/pi-director
```

The package includes all three rendered revisions and their examination receipts. Revision 1 recorded cropping, a missing CTA and an incomplete video tail. Revision 2 corrected composition and CTA and retained all 401 video frames. The examiner still found 60 ms of excess audio filter output. Revision 3 framed the product more cleanly and capped the mux at the common video and audio duration.

The examiner reads the finished files and validates dimensions, timing, a minimum audio signal, projected visibility, expected brief copy and the decoded CTA region. Its result does not assess demand, customer willingness to pay or real-world identity. The producer and examiner use separate scripts. The examiner never changes a submitted movie or project.

Run the following command with the three revision receipts and matching files to record the exercise in local SQLite. Re-running an identical receipt leaves credits and production history unchanged. Pi opens with 100 simulated credits, uses 28, and retains 72.

```powershell
& .venv/Scripts/python.exe pilot/tools/register.py --folder exports/pi-director
```

## Expression interop and ground truth

The supplied Nano10 atlas is the 616×616 Muse sheet with 154×154 cells. The Pi performance uses a separate 1024×1024 atlas rendered by the Fraymus Pi preset. Both bind A1–D4 by row and column. In OpenCinema each character stores an expression atlas, each scene stores a cypher by character ID, and recorded audio is embedded as PCM WAV. The project is portable as a single JSON file. Exported ground truth is tied to the actual software-rendered frames and records actor and prop IDs, their positions, pitch-independent expression cells, visible pixel counts, screen bounds, camera pose and lighting. Occlusion uses the software renderer's painter order and alpha cutoff. WebGL and Blender have separate rasterizers and lighting. The labels describe synthetic scene entities and visual evidence, with no claim about a person's real-world identity.

For an Academy exercise give the learner only its folder. The examiner folder includes the renderer's labels. Use a holdout or human review to assess generalization before promoting a skill to production.

The native software renderer supports the composited screen titles. WebGL plays the same atlas and embedded voice in the editing viewport. The canvas export option remains available for projects without composited titles. This Blender deliverable uses an animated Fraymus GLB with packed WAV.
