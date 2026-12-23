# OpenCinema v0.1

**One interface. One project format. Multiple interchangeable rendering engines — 100% local, open-source, and free of mandatory paid APIs.**

OpenCinema is a hybrid AI + 3D movie production studio that unifies real-time procedural graphics (**React + TypeScript + Three.js**), persistent world storage (**Python + FastAPI + SQLite + WebSockets**), local LLM orchestration (**Ollama**), an autonomous **6-agent AI Production Crew**, deterministic **3D physics**, **Critic visual inspection with auto-correction**, **AST & filesystem sandboxes**, **local TTS + procedural SFX + FFmpeg MP4 compositing**, a **stdio MCP server**, and optional **Blender 8K Cycles** + **ComfyUI** + **OpenTimelineIO** adapters.

Rather than generating disconnected AI video clips from scratch, OpenCinema compiles natural language prompts — or structured `opencinema/v1` scene definitions — into an **editable, versioned, persistent movie project** with consistent characters, physical lighting, baked camera trajectories, synchronized audio, subtitles, and deterministic video output.

---

## Key Features

- **Universal Movie Programming Language (`opencinema/v1`)** — Pydantic v2 schema that accepts both full multi-scene `MovieProject` documents and concise single-scene JSON shorthand (automatically resolving aliases, baking 3D camera keyframes, generating 18% neutral gray asset sheets, and running cross-skill validation).
- **46-Move Camera Vault (7 Categories)** — Concrete physical/optical camera paths (`Pan/Tilt`, `Zoom/Lens`, `Dolly/Track`, `Physical Moves`, `Human Camera`, `Drone/Crane`, `Specials`) with the 4-part prompt formula, 1-Move-Per-Shot enforcement, and Scene/Camera separation linting.
- **18% Neutral Mid-Gray (`#777777`) Asset Sheets** — Character 3-panel single-face head-cropped sheets, 2-view prop turnarounds, clean 3/4 location plates, and Rule 7 (`ASSET_PLATE_HYGIENE`) linting.
- **Deterministic 3D Physics Engine** — Unified `deep_ocean` buoyancy/drag/current simulation and land gravity/floor restitution shared between backend rendering and the Three.js viewport.
- **Autonomous 6-Agent AI Production Crew** — `Writer` → `Architect` → `Director` → `Animator` → `Sound` → `Critic` with live WebSocket (`/ws/events`) progress broadcasts and full SQLite audit logging.
- **Real Visual Inspection & Auto-Correction** — `CriticAgent` inspects rendered frames using NumPy + Pillow (`mean_luma`, `std_contrast`, `dark_crush_pct`, `highlight_clip_pct`, `center_subject_energy`) and can automatically adjust lighting/lens parameters and re-render to fix exposure or framing defects.
- **Three Interchangeable Rendering Paths** —
  1. **Procedural 3D (Built-In):** Interactive Three.js WebGL viewport + pure NumPy/Pillow shaded 3D software renderer (works with no GPU and no Blender installed).
  2. **Physical Rendering (Optional):** Standalone Blender 3.6 / 4.x / 5.x Cycles / EEVEE script generator up to **8K (7680×4320)**.
  3. **Neural Rendering (Optional):** ComfyUI API workflow JSON generators for **FLUX/SDXL** asset sheets and **Wan / LTX-Video** shots.
- **Local Audio, Subtitles & FFmpeg Compositor** — Real spoken dialogue via local Windows SAPI TTS (safe env-var passing), 48 kHz stereo procedural score & SFX (`ocean_drone`, `sonar_ping`, `whoosh`, `riser`) with `-4 dB` speech ducking, `-14 LUFS` loudnorm, Rec.709 `bt709` H.264 MP4 output, soft `mov_text` SRT subtitles, and OpenTimelineIO (`.otio`) `Timeline.1` export.
- **Stdio MCP Server** — Exposes 11 real filmmaking tools over JSON-RPC 2.0 stdio for **OpenCode**, **Claude Code**, and **Claude Desktop**.
- **Security Sandboxes** — `PathSandbox` jails all filesystem access inside configured workspace roots; `CodeSandbox` enforces strict AST allow-listing for procedural math expressions.

---

## System Architecture

```mermaid
flowchart TB
    UI["OpenCinema Studio UI<br/>(React 18 · TypeScript · Three.js · Vite)"]
    API["FastAPI Backend + WebSocket /ws/events"]
    MCP["MCP Stdio Server<br/>(OpenCode · Claude Code · Claude Desktop)"]
    DB[("SQLite Persistent World & Memory<br/>projects · characters · assets · agent_runs<br/>render_jobs · memory_entries · visual_inspections")]
    SB["Security Sandboxes<br/>(PathSandbox + AST CodeSandbox)"]
    OLL["Local Ollama Runtime<br/>(qwen2.5-coder:7b · qwen2.5:1.5b · etc.)"]

    subgraph CREW["Autonomous 6-Agent AI Production Crew"]
        W["Writer<br/>Story & Dialogue"] --> A["Architect<br/>World & 18% Gray Sheets"]
        A --> D["Director<br/>46-Move Camera & Multi-Cam"]
        D --> AN["Animator<br/>Keyframes & 3D Physics"]
        AN --> S["Sound<br/>Voice, Score & SFX"]
        S --> C["Critic<br/>Validation & Frame Inspection"]
    end

    subgraph ENGINES["Interchangeable Rendering & Post Engines"]
        P3D["Procedural 3D<br/>(Three.js WebGL / NumPy+Pillow)"]
        BL["Physical Rendering<br/>(Blender Cycles up to 8K)"]
        CF["Neural Rendering<br/>(ComfyUI FLUX · Wan · LTX-Video)"]
        FF["Audio + FFmpeg Compositor<br/>(SAPI TTS · -14 LUFS · bt709 · SRT · OTIO)"]
    end

    UI <-->|"REST + WebSocket"| API
    MCP --> API
    API <--> DB
    API --> SB
    API --> CREW
    CREW <--> OLL
    CREW --> ENGINES
    P3D --> FF
    BL --> FF
    CF --> FF
    FF --> OUT["Finished Movie<br/>MP4 (H.264 Rec.709) · SRT · .otio"]
```

---

## Local Technology Stack

| Component | Free / Local Technology |
| --- | --- |
| **Frontend Studio** | React 18, TypeScript, Vite, Three.js (`OrbitControls`, `GLTFLoader`) |
| **Backend & Realtime** | Python 3.11+, FastAPI, Uvicorn, Pydantic v2, WebSockets |
| **Persistent Memory** | SQLite (WAL mode, thread-safe) |
| **Local AI Runtime** | [Ollama](https://ollama.com/) (Qwen, DeepSeek, Llama, Gemma, GPT-OSS) |
| **Coding & MCP Integration** | Stdio JSON-RPC 2.0 MCP server ([OpenCode](https://opencode.ai/), Claude Code, Claude Desktop) |
| **Procedural 3D & Physics** | Three.js + pure NumPy/Pillow shaded software renderer + deterministic buoyancy/gravity solver |
| **Photorealistic Rendering** | [Blender](https://www.blender.org/) 3.6 / 4.x / 5.x Cycles / EEVEE (optional, up to 8K) |
| **Neural Generation** | [ComfyUI](https://github.com/comfy-org/ComfyUI) workflow JSONs for FLUX, SDXL, Wan, LTX-Video (optional) |
| **Voice & Sound** | Local Windows SAPI TTS (David / Zira voices) + 48 kHz stereo procedural SFX/drone mixer |
| **Video Encoding & Edit** | FFmpeg (`libx264`, `bt709`, `aac`, `loudnorm`, `mov_text` SRT) + OpenTimelineIO (`.otio`) |

> **License note:** OpenCinema itself is MIT-licensed. Individual local model weights (FLUX, SDXL, Wan, LTX-Video, Qwen, etc.) carry their own licenses — verify them before commercial film distribution.

---

## Quickstart & Installation (Windows)

### Prerequisites
- **Python 3.11+** (tested on Python 3.14)
- **Node.js 20+** and `npm`
- **FFmpeg & ffprobe** on `PATH`
- *(Optional)* **[Ollama](https://ollama.com/)** for local LLM screenplay generation
- *(Optional)* **[Blender](https://www.blender.org/download/)** for 8K Cycles rendering
- *(Optional)* **[ComfyUI](https://github.com/comfy-org/ComfyUI)** on `http://127.0.0.1:8188` for neural workflows

### 1. Clone & Install Dependencies

```powershell
git clone https://github.com/eyeoverthink/OpenCinema.git
cd OpenCinema

# Backend dependencies
pip install -r backend/requirements.txt

# Frontend dependencies & production build
cd frontend
npm install
npm run build
cd ..
```

### 2. Optional: Pull a Local Ollama Model

```powershell
ollama pull qwen2.5-coder:7b
# Fast lightweight option for quick tests:
ollama pull qwen2.5:1.5b
```

### 3. Launch OpenCinema Studio

```powershell
# Production mode (serves built React UI + FastAPI + WebSocket on http://127.0.0.1:8000)
.\start-opencinema.ps1

# Developer mode (FastAPI :8000 + Vite HMR :5173)
.\start-opencinema.ps1 -Dev
```

Or run the backend manually:

```powershell
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

> **Ollama tip:** `OllamaClient.generate_json()` defaults to bounded `num_ctx=4096` and `num_predict=768` so local models respond quickly instead of allocating huge 32K KV caches. Override `OLLAMA_URL`, `OPENCINEMA_MODEL`, or `COMFYUI_URL` via environment variables if needed.

---

## Movie Programming Language (`opencinema/v1`)

OpenCinema accepts **both** full multi-scene `MovieProject` JSON documents and concise single-scene shorthand via `normalize_scene_language()` and `POST /api/parse-scene`.

### Single-Scene Shorthand Example

```json
{
  "scene": "Underwater Discovery",
  "duration": 12,
  "fps": 24,
  "world": {
    "environment": "deep_ocean",
    "depth": 4000,
    "volumetric_fog": true
  },
  "characters": [
    {
      "id": "explorer_01",
      "action": "discover_signal",
      "emotion": "astonishment"
    }
  ],
  "camera": {
    "lens": 35,
    "movement": "slow_dolly_in",
    "target": "ancient_structure"
  },
  "lighting": {
    "style": "cinematic",
    "color": "deep_blue"
  },
  "dialogue": "We're not alone down here."
}
```

When parsed, OpenCinema automatically:
1. Resolves camera aliases (e.g., `slow_dolly_in` → `dolly_in`) against the 46-move vault and generates the canonical 4-part camera formula.
2. Populates persistent world objects (`ancient_structure`, `signal_ring`, `anchor_pillar_left`, `anchor_pillar_right`, `explorer_probe`) with physical materials and buoyancy/bobbing parameters.
3. Generates 18% neutral mid-gray (`#777777`) asset sheet specifications for each character.
4. Bakes parametric 3D camera keyframes (`keyframes_3d`) for Three.js, Blender, and the software renderer.
5. Plans ≥4.0s B-Cam/C-Cam multi-cam markers and `-14 LUFS` synchronized SFX cues.
6. Validates the entire project and persists it to SQLite.

### Supported Environments

`deep_ocean` · `scifi_observatory` · `noir_studio` · `cyber_rooftop` · `desert_monolith` · `gray_asset_stage`

### Supported Color Grade Presets

`neutral_rec709` · `slog3_to_rec709` · `cool_cinema` · `warm_film`

---

## Filmmaking Engines & Guardrails

### 1. 46-Move Camera Vault (7 Categories)

| Category | Count | Move IDs |
| --- | :---: | --- |
| **Pan/Tilt** | 7 | `static_shot` (`01`), `pan_right` (`02`), `pan_left` (`02B`), `whip_pan_right` (`03`), `whip_pan_left` (`03B`), `tilt_up` (`04`), `tilt_down` (`04B`) |
| **Zoom/Lens** | 6 | `slow_zoom_in` (`05`), `slow_zoom_out` (`05B`), `fast_zoom_in` (`06`), `fast_zoom_out` (`06B`), `crash_zoom_in` (`07A`), `crash_zoom_out` (`07B`) |
| **Dolly/Track** | 9 | `dolly_in` (`08`), `dolly_out` (`09`), `tracking_shot` (`16`), `follow_ots` (`17`), `reverse_tracking` (`18`), `side_tracking` (`19`), `low_tracking` (`20`), `vehicle_tracking` (`21`), `chase_shot` (`22`) |
| **Physical Moves** | 11 | `truck_right` (`10`), `truck_left` (`10B`), `pedestal_up` (`11A`), `pedestal_down` (`11B`), `slider_right` (`12`), `slider_left` (`12B`), `push_past` (`13`), `arc_right` (`14`), `arc_left` (`14B`), `orbit_cw` (`15`), `orbit_ccw` (`15B`) |
| **Human Camera** | 2 | `handheld_shot` (`23`), `snorricam` (`24`) |
| **Drone/Crane** | 5 | `crane_up` (`25`), `crane_down` (`25B`), `drone_push_in` (`26`), `drone_pull_back` (`26B`), `helicopter_shot` (`27`) |
| **Specials** | 6 | `fpv` (`S1`), `tilt_shift` (`S2`), `infinite_zoom` (`S3`), `earth_zoom_out` (`S4`), `time_lapse` (`S5`), `pass_through` (`S6`) |

Every shot enforces:
- **4-Part Formula:** `<Name>. Movement: <...>. Speed: <...>. Framing: <...>. End: <...>.`
- **One Move Per Shot** (no conflicting stacked camera motions).
- **Scene/Camera Separation** (camera terms stripped from scene prose).

### 2. 18% Neutral Mid-Gray Asset Sheets (`#777777`)

- **Character Sheets:** 3-panel 16:9 turnaround — Panel 1 canonical 3/4 face, Panels 2 & 3 front/back full-body **cropped cleanly at neck/collar (no head or face)** so downstream video/image models lock onto exactly one face.
- **Prop Sheets:** 2-view orthographic side + 3/4 front view on flat `#777777` backdrop.
- **Location Plates:** Clean 3/4 two-wall view with strict ban list (`no sunbeams, no god rays, no rain streaks, no overexposure, no stray people, no random vehicles`).
- **Rule 7 Linter (`ASSET_PLATE_HYGIENE`)** warns on white backgrounds, uncropped full-body heads, or banned weather/artifact tokens.

### 3. Deterministic 3D Physics

`backend/opencinema/physics.py` computes deterministic object and character states at any timestamp `t_s`:
- **`deep_ocean`:** Gravity + upward buoyancy + fluid drag + sinusoidal underwater currents + harmonic bobbing and rotating signal rings.
- **Land / Studio:** Gravity + floor collision bounce with `restitution`.

### 4. Critic Visual Inspection & Auto-Correction

`POST /api/projects/{id}/inspect` renders a real frame via `software_3d.py` and computes actual NumPy/Pillow telemetry:
- `mean_luma`, `std_contrast`, `dark_crush_pct`, `highlight_clip_pct`, `center_subject_energy`, `rgb_mean`.
- Detects `UNDEREXPOSED`, `OVEREXPOSED`, `LOW_CONTRAST`, and `WEAK_CENTER_SUBJECT`.
- When `auto_correct: true`, applies targeted lighting/lens adjustments, persists the updated project to SQLite, re-renders the corrected frame, and returns before/after metrics and URLs.

**SDXL paintings get a second, vision Critic** (added 2026-12-21). Pixel numbers can't tell a beach from the sea floor: the first underwater test scored five wrong paintings 100/100. Now each painting is also shown to a local vision model through Ollama (`qwen3-vl:4b` by default, `OPENCINEMA_VISION_MODEL` to change it), which answers yes/no questions from the scene: is this the scene's world (underwater, desert, rooftop…), and is the cast visible when the script puts them in the shot. A "no" repaints that scene with the missing thing weighted at the front of the prompt and a new seed (up to 3 tries). Prompts now start with the world's look, describe the cast as written (for example "two deep-sea divers in matte pressure suit…"), and exclude what doesn't belong (sky, beach, water surface for `deep_ocean`). SDXL and the vision model take turns on the GPU, so an 8 GB card works. If no vision model is installed, the render still finishes and the report says the check was unavailable. Scene lengths are also fitted to the requested duration.

**The same cast from scene to scene** (added 2026-12-21). Before any scene is painted, each character gets one reference portrait: full body, front view, on 18% gray, painted from the script's role, appearance and wardrobe. Every scene that character appears in (by name, by "they", or by a role word such as "the explorer" or "the divers") is then painted with that portrait steering SDXL through IP-Adapter, so suits and colours carry over from shot to shot. The portrait joins only after the first 30% of the steps: from step 0 it copied the portrait's gray studio and pose into the scene, while from 30% on the prompt keeps the scene underwater and the suits still come through (measured on one scene, four settings, same seed). If the vision Critic says the world is wrong, the repaint brings the portrait in later still (45%), never stronger. The Critic is also shown the portraits and asked whether the outfits match, but a 4B vision model can't judge that reliably (it rejected even a near-copy), so that answer is reported under `advisories` and doesn't trigger repaints. Known limits: with two portraits, the lighter suit can be lost and an extra diver can appear. The portraits are saved next to the film as `<film>_cast_<id>.png` and listed under `cast_references` in the MCP result. This needs the free IP-Adapter custom node (`ComfyUI_IPAdapter_plus`, GPL-3.0) with `ip-adapter-plus_sdxl_vit-h.safetensors` in `models/ipadapter` and `CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors` in `models/clip_vision` (both from Hugging Face `h94/IP-Adapter`). Without them, films still render, just without the portraits.

**Holding up on an 8 GB card** (added 2026-12-21). SDXL, the IP-Adapter image encoder, the writer model and the vision model can't all sit on an 8 GB card, so they take turns, and each turn now waits until the memory is really free instead of trusting ComfyUI's "freed" reply. Paintings steered by a portrait decode in tiles, because a full decode with only ~500 MB left aborted ComfyUI. The writer and the vision model each retry once after a timeout, since the first call can spend most of its time loading the model from disk (65 s of a 90 s limit was measured). A writer that still fails falls back to a built-in story, and `opencinema_make_short` now says so in a `writer` field (`"deterministic"` instead of a model name), so a fallback film is never passed off as the model's. Scenes or characters a small writer returns as plain strings are accepted instead of crashing the Director.

**People who act on top of a painting** (added 2026-12-22). A character with an `expression_atlas` (a 4 by 4 sheet of faces or poses) is drawn over the SDXL painting instead of being painted, so they look the same in every scene. Their cues (`"A1:500 B1:1200"`, in milliseconds) pick the cell at each moment. They stand in the painting's own space and are seen through the same camera, so they don't slide when the camera moves. `opencinema/cues.py` turns a timing file from the EyeOverThink Flow tools (`{"version":1,"durationMs":4000,"cues":[{"atMs":0,"state":"hello"}]}`) into cues, and a 3 by 3 sheet of the nine states into a 4 by 4 one. Known limits: the actor is always in front of what is painted, is not lit by the scene, and the depth of a movement track is not used.

**Faces, walking and production tools** (joined 2026-12-22 from `eyeoverthink/kwant-workspace-backup`, `opencinema/` at 39b87e9). Adds Cypher portrait import with proof of the exact rendered frames, measured walking tracks with clearance checks, embedded voice recordings, screen titles, project fingerprints and the commercial tools in `pilot/`. Some production tests read files from that larger workspace; without its folders beside this one they are skipped, with the reason.

### 5. Security Sandboxes

- **`PathSandbox`** (`backend/opencinema/sandbox.py`): Resolves symlinks and paths strictly inside configured roots (`data`, `uploads`, `exports`, `renders`), blocking `..` traversal, absolute escapes, null bytes, and disallowed extensions.
- **`CodeSandbox`** (`backend/opencinema/sandbox.py`): AST-validated procedural math evaluator with `{"__builtins__": {}}` and an explicit math allow-list (`sin`, `cos`, `tan`, `sqrt`, `pow`, `abs`, `min`, `max`, `round`, `floor`, `ceil`, `exp`, `log`, `clamp`, `lerp`, `vec3`). Blocks imports, dunder identifiers, attribute access, lambdas, classes, functions, and expressions over 200 AST nodes. Every `**`, `pow()` and `*` runs through size guards (exponent ≤ 100, integers ≤ 4096 bits, numbers only), text constants are refused, and math errors come back as a sandbox block, so `9**9**9`, `pow(9, 10**9)` or `[0]*10**9` can't freeze or exhaust the machine.
- **`project_id`** is a plain slug (1–64 letters, digits, `_`, `-`; no Windows device names). It becomes part of file names, and v0.1 let an MCP client write a `.py` file outside `exports/` with one.
- **Local-only API.** The server answers only `127.0.0.1`/`localhost` hosts (no DNS rebinding) and only this PC's own pages (any loopback origin). Requests from other sites get 403. Scripts and agents, which send no `Origin`, work as before. `OPENCINEMA_ALLOWED_ORIGINS` / `OPENCINEMA_ALLOWED_HOSTS` add more (comma-separated).
- **Limits** (`backend/opencinema/limits.py`): renders up to 3840×2160, 60 fps, 300 s; Blender samples ≤ 4096; uploaded frames ≤ 20 MB. Out-of-range requests are refused (422/400), never silently clamped.
- Tests: `tests/test_hardening.py` reproduces each of these attacks against v0.1 and checks the fix.

---

## REST API & WebSocket Reference

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Runtime capabilities (Ollama, FFmpeg, ffprobe, Blender, ComfyUI, TTS voices) |
| `GET` | `/api/ollama/models` | List locally available Ollama models |
| `GET` | `/api/camera-vault?category=&query=` | Query the 46-move camera vault |
| `GET` / `POST` | `/api/projects` | List or create movie projects |
| `GET` / `PUT` / `DELETE` | `/api/projects/{id}` | Retrieve, update, or delete a project |
| `POST` | `/api/generate` | Run full 6-agent AI crew (Ollama or deterministic) and save project |
| `POST` | `/api/parse-scene` | Normalize single-scene shorthand or full `opencinema/v1` JSON |
| `POST` | `/api/projects/{id}/crew` | Re-run production crew against an existing project |
| `GET` | `/api/projects/{id}/physics?t_s=0.0` | Evaluate deterministic 3D physics at timestamp `t_s` |
| `POST` | `/api/projects/{id}/inspect` | Render frame + Critic visual inspection (`auto_correct` optional) |
| `GET` / `POST` | `/api/projects/{id}/characters` | List or upsert persistent cast members |
| `POST` | `/api/projects/{id}/assets/upload` | Sandboxed multipart upload (`.glb/.gltf/.obj/.png/.jpg/.webp/.wav/.mp3`) |
| `GET` | `/api/projects/{id}/history` | Retrieve `agent_runs`, `render_jobs`, `visual_inspections`, `memory_entries` |
| `POST` | `/api/projects/{id}/render/mp4` | Render local H.264 Rec.709 MP4 + SAPI TTS + SFX + soft SRT |
| `POST` | `/api/render/session/start` | Start Three.js WebGL frame-capture session |
| `POST` | `/api/render/session/{sid}/frame` | Upload captured frame (JPEG/PNG base64) |
| `POST` | `/api/render/session/{sid}/finish` | Encode captured frames + audio into final MP4 |
| `POST` | `/api/projects/{id}/export/blender` | Generate standalone Blender 3.6/4.x/5.x 8K Cycles script (`.py`) |
| `POST` | `/api/projects/{id}/export/comfyui` | Export ComfyUI FLUX & Wan/LTX-Video workflow JSONs |
| `POST` | `/api/projects/{id}/export/otio` | Export OpenTimelineIO `Timeline.1` (`.otio`) with `Marker.2` tags |
| `POST` | `/api/sandbox/eval` | Safely evaluate procedural math expression (HTTP 400 on violation) |
| `WS` | `/ws/events` | Real-time broadcast stream for AI crew events & status |

---

## MCP Server Integration

Add `backend/mcp_server.py` as a stdio MCP server in **OpenCode**, **Claude Code**, or **Claude Desktop**:

```json
{
  "mcpServers": {
    "opencinema": {
      "command": "python",
      "args": ["C:\\Users\\eyeka\\.gemini\\antigravity\\scratch\\OpenCinema\\backend\\mcp_server.py"]
    }
  }
}
```

### MCP over HTTP (for kwant, OpenBot and other agent apps)

The running Studio also serves the same 11 tools at **`POST http://127.0.0.1:8000/mcp`** (MCP streamable HTTP, JSON replies, protocol versions `2025-06-18`, `2025-03-26`, `2024-11-05`).

- **Token:** made at start-up in `data/mcp-token`. Send `Authorization: Bearer <token>`. Keep it private; anyone with it can render, write exports and run the crew.
- **Agents only:** a request carrying a browser `Origin` is refused, and so is any host other than loopback.
- **kwant:** Tools → Add a tool → HTTP, URL `http://127.0.0.1:8000/mcp`, header `Authorization: Bearer <token>`, timeout 600 s. Then choose which bots may use it.
- **OpenBot:** Marketplace → custom app → HTTP, the same URL and header.

### Exposed MCP Tools (11)

| Tool | Purpose |
| --- | --- |
| `opencinema_generate_movie` | Run 6-agent crew from natural language prompt and persist to SQLite |
| `opencinema_parse_scene` | Parse single-scene shorthand or full `opencinema/v1` JSON |
| `opencinema_list_projects` | List all saved projects in SQLite |
| `opencinema_get_project` | Retrieve a full movie project by `project_id` |
| `opencinema_camera_vault` | Query the 46-move camera vault by category or keyword |
| `opencinema_simulate_physics` | Evaluate deterministic 3D physics at timestamp `t_s` |
| `opencinema_inspect_scene` | Render a frame and run Critic visual inspection (+ optional auto-correct) |
| `opencinema_render_mp4` | Render a project to a real H.264 Rec.709 MP4 via FFmpeg |
| `opencinema_export_blender` | Export standalone Blender 8K Cycles build script (`.py`) |
| `opencinema_export_comfyui` | Generate ComfyUI FLUX and Wan/LTX-Video workflow JSONs |
| `opencinema_sandbox_eval` | Evaluate a procedural math expression inside the AST `CodeSandbox` |

---

## Optional Adapters

### Blender 8K Cycles (`blender_adapter.py`)

Exported scripts (`exports/scene_blender_<id>.py`) work with Blender 3.6, 4.x, and 5.x, automatically map Y-up → Z-up coordinates, configure `deep_ocean` volumetric scatter, import GLB/GLTF avatars, create a hidden 18% gray `AssetSheet_18Gray` collection, bake every camera keyframe onto `scene.timeline_markers`, and embed the full project JSON inside `scene["opencinema_v1"]`.

```powershell
# Interactive review in Blender
blender --python exports\scene_blender_<project_id>.py

# Headless 8K Cycles master render (7680x4320)
blender --background --python exports\scene_blender_<project_id>.py -- --render --res 8k --samples 128 --out .\renders
```

### ComfyUI Neural Workflows (`comfyui_adapter.py`)

Generates API node-graph JSONs for:
- **FLUX / SDXL** 1920×1080 18% neutral mid-gray character turnaround sheets.
- **Wan / LTX-Video** neural shot generation using scene-separated prompts + 4-part camera formulas.

---

## Distributed Agent Network (Harmonicus / Raspberry Pi)

Every agent action, render job, visual inspection, and scene mutation is persisted in SQLite (`data/opencinema.db`), broadcast live over `/ws/events`, and exposed over MCP stdio. A lightweight **Raspberry Pi** node can coordinate jobs, track production history, and route messages while GPU workstations run **Ollama**, **Blender Cycles**, and **ComfyUI**.

---

## Project Structure

```text
OpenCinema/
├── README.md
├── LICENSE                            # MIT License
├── start-opencinema.ps1               # One-click Windows launcher (-Dev for Vite HMR)
├── backend/
│   ├── requirements.txt
│   ├── main.py                        # FastAPI REST API + /ws/events + React SPA server
│   ├── mcp_server.py                  # Stdio JSON-RPC 2.0 MCP server (11 tools)
│   └── opencinema/
│       ├── config.py                  # Paths, defaults (Ollama/ComfyUI URLs, upload exts)
│       ├── sandbox.py                 # PathSandbox + AST-restricted CodeSandbox
│       ├── schema.py                  # Pydantic v2 opencinema/v1 + shorthand normalizer
│       ├── db.py                      # SQLite persistent world & production memory
│       ├── camera_vault.py            # 46 moves (7 categories), aliases, 3D pose baker
│       ├── asset_sheets.py            # 18% neutral gray asset sheets & Rule 7 linter
│       ├── physics.py                 # Deterministic ocean buoyancy & land gravity
│       ├── ollama_client.py           # Local Ollama client (bounded num_ctx/num_predict)
│       ├── crew.py                    # 6-agent AI crew + Critic visual inspection
│       ├── adapters/
│       │   ├── blender_adapter.py     # Blender 3.6/4.x/5.x 8K Cycles script generator
│       │   ├── comfyui_adapter.py     # FLUX / Wan / LTX-Video workflow JSON generators
│       │   └── otio_adapter.py        # Multicam, SFX cues, OpenTimelineIO (.otio)
│       └── render/
│           ├── software_3d.py         # Pure NumPy+Pillow shaded 3D software renderer
│           ├── audio_engine.py        # Windows SAPI TTS + 48kHz stereo SFX + SRT
│           └── compositor.py          # FFmpeg H.264 Rec.709 (-14 LUFS) + mov_text MP4
├── frontend/
│   ├── package.json
│   ├── tsconfig.json
│   ├── vite.config.ts
│   └── src/
│       ├── App.tsx                    # Studio shell & director bar
│       ├── api/client.ts              # Typed REST + WebSocket client
│       ├── types/opencinema.ts        # TypeScript schema types
│       ├── engine/physicsAndCamera.ts # Client-side physics & keyframe interpolation
│       └── components/
│           ├── Viewport3D.tsx         # Interactive Three.js 3D viewport + capture
│           ├── Timeline.tsx           # Scenes, dialogue, B/C-cam & SFX timeline
│           ├── WorkflowGraph.tsx      # Live WebSocket 6-agent node graph
│           ├── CharacterLibrary.tsx   # Persistent cast & GLB/image avatar uploader
│           └── InspectorPanel.tsx     # Scene/Cam, Language JSON, Critic, Render & Adapters
└── tests/
    └── test_opencinema.py             # End-to-end pytest verification suite (11 tests)
```

---

## Testing & Verification

```powershell
# Backend & end-to-end suite (SQLite, physics, sandboxes, Critic auto-correct,
# Blender 8K py_compile, ComfyUI, OTIO, real 10s MP4 + SAPI TTS + SRT via ffprobe,
# live Ollama JSON generation, FastAPI + WebSocket, and real stdio MCP subprocess)
python -m pytest -v tests/test_opencinema.py

# Frontend typecheck & production build
cd frontend
npx tsc --noEmit
npm run build
```

All **11/11** automated backend/integration tests pass and the React + TypeScript frontend builds cleanly with zero errors.

---

## Hardware Guide

| Hardware | Recommended Workload |
| --- | --- |
| **CPU + 8–16 GB RAM** | Three.js / software 3D previs, SAPI TTS, FFmpeg encoding, small LLMs (`qwen2.5:1.5b`) |
| **8 GB GPU VRAM** | Quantized coding/story LLMs (`qwen2.5-coder:7b`), lightweight image workflows |
| **12–16 GB GPU VRAM** | Larger local LLMs, optimized ComfyUI image/video workflows |
| **24 GB+ GPU VRAM** | High-sample Blender Cycles, Wan/LTX-Video neural rendering |
| **Raspberry Pi** | Job orchestration, SQLite registry, MCP/WebSocket routing |

---

## Roadmap

- [x] **Phase 1 — Core Engine:** Prompt-to-scene (`opencinema/v1`), Three.js viewport, 46-move camera animation, real MP4 export with audio & SRT
- [x] **Phase 2 — Persistent Worlds:** SQLite world/character/asset registry, avatar import, deterministic physics
- [x] **Phase 3 — AI Production Crew:** 6 agents (`Writer`, `Architect`, `Director`, `Animator`, `Sound`, `Critic`) + visual inspection & auto-correction + MCP server
- [ ] **Phase 4 — Neural Generation:** Tighter live ComfyUI execution, local voice models (Kokoro/Piper), Whisper transcription
- [ ] **Phase 5 — Professional Studio:** Advanced multi-track compositing, lip-sync alignment, direct Blender live-link
- [ ] **Phase 6 — Distributed Production:** Multi-machine render workers & Raspberry Pi / Harmonicus orchestration

---

## License

Released under the [MIT License](LICENSE).
