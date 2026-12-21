# OpenCinema v0.1

Fully local, open-source, modular AI movie production studio combining **React + TypeScript + Three.js**, **Python + FastAPI + SQLite**, **Ollama**, **FFmpeg**, a **stdio MCP server**, deterministic **3D physics**, a **6-agent AI Production Crew**, **Critic visual inspection + auto-correction**, **AST & path sandboxes**, and optional **Blender 8K Cycles** + **ComfyUI** adapters.

Zero paid APIs or cloud services required.

## Quickstart (Windows)

```powershell
# Launch OpenCinema Studio (serves built React UI + FastAPI + WebSocket)
.\start-opencinema.ps1

# Developer mode (FastAPI :8000 + Vite HMR :5173)
.\start-opencinema.ps1 -Dev
```

## Run Full Automated Verification Suite

```powershell
pytest -v tests/test_opencinema.py
```

## Connect from OpenCode / Claude Code / Claude Desktop (MCP)

Add `backend/mcp_server.py` as a stdio MCP server:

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

Exposed MCP tools (11):
- `opencinema_generate_movie`, `opencinema_parse_scene`, `opencinema_list_projects`, `opencinema_get_project`
- `opencinema_camera_vault`, `opencinema_simulate_physics`, `opencinema_inspect_scene`
- `opencinema_render_mp4`, `opencinema_export_blender`, `opencinema_export_comfyui`, `opencinema_sandbox_eval`

## Movie Programming Language (`opencinema/v1`)

Both full multi-scene `MovieProject` documents and concise single-scene shorthand are accepted and persisted cleanly:

```json
{
  "scene": "Underwater Discovery",
  "duration": 12,
  "fps": 24,
  "world": { "environment": "deep_ocean", "depth": 4000, "volumetric_fog": true },
  "characters": [{ "id": "explorer_01", "action": "discover_signal", "emotion": "astonishment" }],
  "camera": { "lens": 35, "movement": "slow_dolly_in", "target": "ancient_structure" },
  "lighting": { "style": "cinematic", "color": "deep_blue" },
  "dialogue": "We're not alone down here."
}
```

## Architecture & Engine Adapters

1. **Procedural Rendering (Built-In):** Interactive Three.js WebGL viewport + pure NumPy/Pillow shaded 3D software renderer (`backend/opencinema/render/software_3d.py`) for instant local previews without a GPU.
2. **Physical Rendering (Optional):** Standalone Blender 3.6/4.x/5.x Cycles 8K script (`backend/opencinema/adapters/blender_adapter.py`) with `deep_ocean` volumetric scatter, 3-point lighting, GLB avatar import, and baked camera keyframes.
3. **Neural Rendering (Optional):** ComfyUI FLUX/SDXL 18% gray turnaround & Wan/LTX-Video workflow JSON generators (`backend/opencinema/adapters/comfyui_adapter.py`).
4. **Audio & Subtitles:** Local Windows SAPI spoken dialogue TTS (passed safely via env vars) mixed with 48kHz stereo procedural music/SFX (`-4 dB` ambience ducking during speech), `-14 LUFS` FFmpeg normalization, Rec.709 `bt709` color space, and `mov_text` soft SRT subtitles.
5. **Security:** `PathSandbox` jails all filesystem access inside configured workspace roots; `CodeSandbox` enforces strict AST allow-listing for procedural math expressions.

## Connecting to Raspberry Pi / Harmonicus Agent Network

Because every agent event, render job, visual inspection, and scene mutation is persisted in SQLite (`data/opencinema.db`) and broadcast over WebSocket (`/ws/events`) + exposed via MCP (`backend/mcp_server.py`), a lightweight Raspberry Pi orchestrator can coordinate jobs and subscribe to production state while desktop GPUs run Ollama, Blender Cycles, and ComfyUI.
