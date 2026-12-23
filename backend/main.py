"""
OpenCinema v0.1 — FastAPI Backend Server & WebSocket Event Hub.
Serves REST API (/api/*), live agent event WebSocket (/ws/events),
sandboxed media (/uploads, /exports), and built React SPA (frontend/dist).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, File, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from opencinema import __version__
from opencinema.adapters.blender_adapter import find_blender, generate_blender_script
from opencinema.adapters.comfyui_adapter import (
    check_comfyui,
    generate_flux_asset_sheet_workflow,
    generate_wan_video_workflow,
    queue_workflow,
)
from opencinema.adapters.otio_adapter import GRADE_PRESETS, export_otio
from opencinema.asset_sheets import generate_asset_sheet
from opencinema.camera_vault import CAMERA_CATEGORIES, query_camera_vault
from opencinema.config import (
    ALLOWED_UPLOAD_EXTS,
    DATA_DIR,
    DB_PATH,
    EXPORTS_DIR,
    FRONTEND_DIST,
    RENDERS_DIR,
    UPLOADS_DIR,
    ensure_dirs,
)
from opencinema.crew import ProductionCrew, validate_project
from opencinema.db import Database
from opencinema.limits import MAX_BLENDER_SAMPLES, MAX_DURATION_S, MAX_FPS, MAX_FRAME_BYTES, MAX_HEIGHT, MAX_WIDTH
from opencinema.mcp_tools import McpContext, handle_rpc
from opencinema.ollama_client import OllamaClient
from opencinema.physics import simulate_world_at_time
from opencinema.project_revision import project_sha256
from opencinema.render.audio_engine import list_sapi_voices
from opencinema.render.compositor import (
    find_ffmpeg,
    find_ffprobe,
    finish_frame_session,
    render_project_mp4,
    save_session_frame,
    start_frame_session,
)
from opencinema.render.software_3d import render_frame_pil
from opencinema.cypher_import import append_cypher_scene
from opencinema.cypher_contract import has_reference_binding
from opencinema.sandbox import CodeSandbox, PathSandbox, SandboxViolationError
from opencinema.schema import (
    ENVIRONMENT_DEFAULTS,
    CharacterSpec,
    MovieProject,
    normalize_scene_language,
    recompute_project,
)

ensure_dirs()
db = Database(DB_PATH)
ollama = OllamaClient()
sandbox = PathSandbox({"data": DATA_DIR, "uploads": UPLOADS_DIR, "exports": EXPORTS_DIR, "renders": RENDERS_DIR})

app = FastAPI(title="OpenCinema Studio API", version=__version__)

# ── Local-only access ─────────────────────────────────────────────────────────
# v0.1 answered CORS for any site (allow_origins=["*"] with credentials), so any web page open
# in a browser on this PC could drive the API. Now only this PC's own pages may: the Studio
# (any loopback port, including Vite on 5173). Scripts and agents send no Origin and are fine.
# The Host check stops DNS rebinding (a site whose name resolves to 127.0.0.1).
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
_LOOPBACK_ORIGIN = re.compile(r"https?://(127\.0\.0\.1|localhost|\[::1\])(:\d{1,5})?")
_EXTRA_ORIGINS = {o.strip().rstrip("/") for o in os.environ.get("OPENCINEMA_ALLOWED_ORIGINS", "").split(",") if o.strip()}
_EXTRA_HOSTS = {h.strip().lower() for h in os.environ.get("OPENCINEMA_ALLOWED_HOSTS", "").split(",") if h.strip()}


def origin_allowed(origin: str | None) -> bool:
    return origin is None or bool(_LOOPBACK_ORIGIN.fullmatch(origin)) or origin.rstrip("/") in _EXTRA_ORIGINS


def host_allowed(host_header: str | None) -> bool:
    host = (host_header or "").strip().lower()
    name = host[: host.find("]") + 1] if host.startswith("[") else host.split(":")[0]
    return name in _LOOPBACK_HOSTS or name in _EXTRA_HOSTS


# ── MCP over HTTP: a bearer token kept in the data folder ─────────────────────
MCP_TOKEN_PATH = DATA_DIR / "mcp-token"


def mcp_token() -> str:
    if not MCP_TOKEN_PATH.exists():
        MCP_TOKEN_PATH.write_text(secrets.token_urlsafe(32), encoding="utf-8")
    return MCP_TOKEN_PATH.read_text(encoding="utf-8").strip()


mcp_token()  # made at start-up, so the owner can copy it into an agent's settings


@app.middleware("http")
async def local_only(request: Request, call_next):
    if not host_allowed(request.headers.get("host")):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Unknown host. OpenCinema answers only on this PC."})
    if not origin_allowed(request.headers.get("origin")):
        return JSONResponse(status_code=403, content={"ok": False, "error": "Requests from other sites are refused."})
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=_LOOPBACK_ORIGIN.pattern,
    allow_origins=sorted(_EXTRA_ORIGINS),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["content-type", "authorization", "mcp-protocol-version"],
)


@app.exception_handler(ValueError)
async def value_error_handler(request: Request, exc: ValueError) -> JSONResponse:
    """Bad input (an invalid project_id, a refused render size, a sandbox block) is a 400, not a 500."""
    return JSONResponse(status_code=400, content={"ok": False, "error": str(exc)})


class EventHub:
    def __init__(self) -> None:
        self.clients: list[WebSocket] = []
        self.loop: asyncio.AbstractEventLoop | None = None

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.clients.append(ws)
        self.loop = asyncio.get_running_loop()

    def disconnect(self, ws: WebSocket) -> None:
        if ws in self.clients:
            self.clients.remove(ws)

    async def broadcast(self, event: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        msg = json.dumps(event)
        for ws in list(self.clients):
            try:
                await ws.send_text(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)

    def emit_sync(self, event: dict[str, Any]) -> None:
        if self.loop and self.loop.is_running() and self.clients:
            asyncio.run_coroutine_threadsafe(self.broadcast(event), self.loop)


hub = EventHub()


def _make_crew() -> ProductionCrew:
    return ProductionCrew(db=db, ollama=ollama, emit=hub.emit_sync)


mcp_ctx = McpContext(db=db, crew=_make_crew(), exports_dir=EXPORTS_DIR, renders_dir=RENDERS_DIR)


# ── Request Models ────────────────────────────────────────────────────────────

class GenerateRequest(BaseModel):
    prompt: str = "Create a science-fiction movie about a civilization discovering an intelligent signal beneath the ocean."
    duration_s: float = Field(default=24.0, ge=2.0, le=300.0)
    fps: int = Field(default=24, ge=1, le=MAX_FPS)
    resolution: str = "1080p"
    environment: str | None = None
    use_ollama: bool = True
    ollama_model: str | None = None


class InspectRequest(BaseModel):
    scene_id: str = "S01"
    auto_correct: bool = False
    t_s: float | None = None


class RenderRequest(BaseModel):
    width: int = Field(default=640, ge=16, le=MAX_WIDTH)
    height: int = Field(default=360, ge=16, le=MAX_HEIGHT)
    fps: int | None = Field(default=None, ge=1, le=MAX_FPS)
    max_duration_s: float | None = Field(default=None, gt=0, le=MAX_DURATION_S)
    engine: Literal["software_3d", "sdxl_stills", "blender"] = "software_3d"
    enable_tts: bool = True
    ground_truth: bool = False
    expected_project_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class SandboxEvalRequest(BaseModel):
    expression: str
    context: dict[str, float] = Field(default_factory=dict)


class FrameSessionStart(BaseModel):
    project: dict[str, Any]
    width: int = Field(default=1280, ge=16, le=MAX_WIDTH)
    height: int = Field(default=720, ge=16, le=MAX_HEIGHT)
    fps: int = Field(default=24, ge=1, le=MAX_FPS)


class FrameUpload(BaseModel):
    frame_index: int = Field(ge=0, le=int(MAX_DURATION_S * MAX_FPS))
    image_base64: str = Field(max_length=MAX_FRAME_BYTES * 4 // 3 + 64)


class ExportBlenderRequest(BaseModel):
    resolution: str = "8k"
    engine: str = "CYCLES"
    samples: int = Field(default=128, ge=1, le=MAX_BLENDER_SAMPLES)


# ── Health & Discovery ────────────────────────────────────────────────────────

@app.get("/api/health")
def api_health() -> dict[str, Any]:
    return {
        "ok": True,
        "name": "OpenCinema Studio",
        "version": __version__,
        "schema_version": "opencinema/v1",
        "ollama": ollama.health(),
        "ffmpeg": {"available": bool(find_ffmpeg()), "path": find_ffmpeg()},
        "ffprobe": {"available": bool(find_ffprobe()), "path": find_ffprobe()},
        "blender": {"available": bool(find_blender()), "path": find_blender()},
        "comfyui": check_comfyui(),
        "tts_voices": list_sapi_voices(),
        "environments": list(ENVIRONMENT_DEFAULTS.keys()),
        "grade_presets": list(GRADE_PRESETS.keys()),
    }


@app.get("/api/ollama/models")
def api_ollama_models() -> dict[str, Any]:
    return {"ok": True, **ollama.health()}


@app.get("/api/camera-vault")
def api_camera_vault(category: str = "", query: str = "") -> dict[str, Any]:
    moves = query_camera_vault(category=category, query=query)
    return {"ok": True, "count": len(moves), "categories": CAMERA_CATEGORIES, "moves": moves}


# ── Projects CRUD ─────────────────────────────────────────────────────────────

@app.get("/api/projects")
def api_list_projects() -> dict[str, Any]:
    return {"ok": True, "projects": db.list_projects()}


@app.post("/api/projects")
def api_create_project(payload: dict[str, Any]) -> dict[str, Any]:
    proj = normalize_scene_language(payload)
    saved = db.save_project(proj.model_dump())
    return {"ok": True, "project": saved}


@app.get("/api/projects/{project_id}")
def api_get_project(project_id: str) -> dict[str, Any]:
    data = db.get_project(project_id)
    if not data:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")
    if has_reference_binding(data):
        MovieProject.model_validate(data)
    return {"ok": True, "project": data, "project_sha256": project_sha256(data)}


@app.put("/api/projects/{project_id}")
def api_update_project(project_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    payload["project_id"] = project_id
    proj = normalize_scene_language(payload)
    saved = db.save_project(proj.model_dump())
    return {"ok": True, "project": saved}


@app.delete("/api/projects/{project_id}")
def api_delete_project(project_id: str) -> dict[str, Any]:
    ok = db.delete_project(project_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")
    return {"ok": True, "deleted": project_id}


# ── Generation & Movie Language Parsing ───────────────────────────────────────

@app.post("/api/generate")
def api_generate(req: GenerateRequest) -> dict[str, Any]:
    crew = _make_crew()
    proj = crew.run_pipeline(
        prompt=req.prompt,
        duration_s=req.duration_s,
        fps=req.fps,
        resolution=req.resolution,
        environment=req.environment,
        use_ollama=req.use_ollama,
        ollama_model=req.ollama_model,
    )
    return {"ok": True, "project": proj.model_dump()}


@app.post("/api/parse-scene")
def api_parse_scene(payload: dict[str, Any]) -> dict[str, Any]:
    proj = normalize_scene_language(payload)
    saved = db.save_project(proj.model_dump())
    return {"ok": True, "project": saved}


@app.post("/api/import/cypher")
def api_import_cypher(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload.get("project"), dict) or not isinstance(payload.get("actor_id"), str):
        raise ValueError("A native movie project and actor ID are required.")
    project, report = append_cypher_scene(payload["project"], payload.get("source_json"), payload["actor_id"])
    saved = db.save_project(project.model_dump())
    return {"ok": True, "project": saved, "timing": report}


@app.post("/api/projects/{project_id}/crew")
def api_run_crew(project_id: str, req: GenerateRequest) -> dict[str, Any]:
    existing_raw = db.get_project(project_id)
    existing = MovieProject.model_validate(existing_raw) if existing_raw else None
    crew = _make_crew()
    proj = crew.run_pipeline(
        prompt=req.prompt,
        duration_s=req.duration_s,
        fps=req.fps,
        resolution=req.resolution,
        environment=req.environment,
        use_ollama=req.use_ollama,
        ollama_model=req.ollama_model,
        existing_project=existing,
    )
    return {"ok": True, "project": proj.model_dump()}


# ── Physics State & Critic Visual Inspection ──────────────────────────────────

@app.get("/api/projects/{project_id}/physics")
def api_physics(project_id: str, t_s: float = 0.0) -> dict[str, Any]:
    data = db.get_project(project_id)
    if not data:
        raise HTTPException(status_code=404, detail="Project not found")
    world = data["scenes"][0]["world"] if data.get("scenes") else {"environment": "deep_ocean"}
    state = simulate_world_at_time(data.get("objects", []), data.get("characters", []), world, t_s)
    return {"ok": True, "state": state}


@app.post("/api/projects/{project_id}/inspect")
def api_inspect(project_id: str, req: InspectRequest) -> dict[str, Any]:
    data = db.get_project(project_id)
    if not data:
        raise HTTPException(status_code=404, detail="Project not found")
    proj = MovieProject.model_validate(data)
    scene = next((s for s in proj.scenes if s.id == req.scene_id), proj.scenes[0])
    sample_t = req.t_s if req.t_s is not None else scene.start_s + scene.duration * 0.5

    before_img = render_frame_pil(proj.model_dump(), sample_t, width=480, height=270, show_hud=False, show_subtitles=False)
    frame_name = f"inspect_{project_id}_{scene.id}.png"
    before_path = sandbox.resolve(frame_name, root_name="exports", allowed_exts=[".png"])
    before_img.save(before_path)

    crew = _make_crew()
    report = crew.inspect_scene_frame(proj, scene.id, before_img, auto_correct=req.auto_correct)
    report["frame_url"] = f"/exports/{frame_name}"

    if req.auto_correct and report["auto_corrected"]:
        after_img = render_frame_pil(proj.model_dump(), sample_t, width=480, height=270, show_hud=False, show_subtitles=False)
        after_name = f"inspect_{project_id}_{scene.id}_corrected.png"
        after_path = sandbox.resolve(after_name, root_name="exports", allowed_exts=[".png"])
        after_img.save(after_path)
        after_report = crew.inspect_scene_frame(proj, scene.id, after_img, auto_correct=False)
        report["after"] = {**after_report, "frame_url": f"/exports/{after_name}"}
        report["project"] = proj.model_dump()
    return {"ok": True, "report": report}


# ── Characters, Assets & History ──────────────────────────────────────────────

@app.get("/api/projects/{project_id}/characters")
def api_list_characters(project_id: str) -> dict[str, Any]:
    return {"ok": True, "characters": db.list_characters(project_id)}


@app.post("/api/projects/{project_id}/characters")
def api_upsert_character(project_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    char = CharacterSpec.model_validate({
        **payload,
        "sheet_spec": payload.get("sheet_spec") or generate_asset_sheet(
            kind="character_sheet",
            name=payload.get("name", "Character"),
            description=payload.get("appearance", ""),
            wardrobe=payload.get("wardrobe", ""),
        ),
    })
    saved = db.upsert_character(char.model_dump(), project_id=project_id)
    # Also sync into project document if present
    pdata = db.get_project(project_id)
    if pdata:
        chars = [c for c in pdata.get("characters", []) if c.get("id") != saved["id"]]
        chars.append(saved)
        pdata["characters"] = chars
        db.save_project(pdata)
    return {"ok": True, "character": saved}


@app.post("/api/projects/{project_id}/assets/upload")
async def api_upload_asset(project_id: str, file: UploadFile = File(...), character_id: str = "") -> dict[str, Any]:
    raw_name = Path(file.filename or "asset.bin").name
    ext = Path(raw_name).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTS:
        raise HTTPException(status_code=400, detail=f"Unsupported extension '{ext}'. Allowed: {sorted(ALLOWED_UPLOAD_EXTS)}")
    content = await file.read()
    if len(content) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File exceeds 50MB limit.")
    sha = hashlib.sha256(content).hexdigest()
    asset_id = sha[:12]
    safe_name = f"{asset_id}_{''.join(c if c.isalnum() or c in '._-' else '_' for c in raw_name)}"
    target = sandbox.resolve(safe_name, root_name="uploads", allowed_exts=ALLOWED_UPLOAD_EXTS)
    target.write_bytes(content)

    kind = "model_3d" if ext in (".glb", ".gltf", ".obj") else ("audio" if ext in (".wav", ".mp3") else "image")
    rec = db.record_asset(
        asset_id=asset_id,
        project_id=project_id,
        kind=kind,
        filename=raw_name,
        stored_path=str(target),
        url=f"/uploads/{safe_name}",
        sha256=sha,
        size_bytes=len(content),
    )

    if character_id:
        pdata = db.get_project(project_id)
        if pdata:
            for c in pdata.get("characters", []):
                if c.get("id") == character_id:
                    c["avatar_asset_id"] = asset_id
                    c["avatar_url"] = rec["url"]
                    c["avatar_abs_path"] = str(target)
                    db.upsert_character(c, project_id=project_id)
            db.save_project(pdata)

    return {"ok": True, "asset": rec}


@app.get("/api/projects/{project_id}/history")
def api_history(project_id: str) -> dict[str, Any]:
    return {"ok": True, **db.get_project_history(project_id)}


# ── Local MP4 Rendering ───────────────────────────────────────────────────────

@app.post("/api/projects/{project_id}/render/mp4")
def api_render_mp4(project_id: str, req: RenderRequest) -> dict[str, Any]:
    data = db.get_project(project_id)
    if not data:
        raise HTTPException(status_code=404, detail="Project not found")
    if req.expected_project_sha256 is not None and project_sha256(data) != req.expected_project_sha256:
        raise HTTPException(status_code=409, detail="Project changed before render; refresh before exporting.")
    res = render_project_mp4(
        data,
        width=req.width,
        height=req.height,
        fps=req.fps,
        max_duration_s=req.max_duration_s or MAX_DURATION_S,
        engine=req.engine,
        enable_tts=req.enable_tts,
        ground_truth=req.ground_truth,
        exports_dir=EXPORTS_DIR,
        renders_dir=RENDERS_DIR,
    )
    db.record_render_job(
        project_id=project_id,
        engine=res["engine"],
        status="completed",
        output_path=res["output_path"],
        download_url=res["download_url"],
        duration_s=res["duration_s"],
        width=res["width"],
        height=res["height"],
        fps=res["fps"],
        size_bytes=res["size_bytes"],
        details=res,
    )
    return {"ok": True, "render": res}


@app.post("/api/render/session/start")
def api_render_session_start(req: FrameSessionStart) -> dict[str, Any]:
    return {"ok": True, **start_frame_session(req.project, req.width, req.height, req.fps, EXPORTS_DIR, RENDERS_DIR)}


@app.post("/api/render/session/{session_id}/frame")
def api_render_session_frame(session_id: str, req: FrameUpload) -> dict[str, Any]:
    raw_b64 = req.image_base64
    ext = "png" if "image/png" in raw_b64 else "jpg"
    if "," in raw_b64:
        raw_b64 = raw_b64.split(",", 1)[1]
    data = base64.b64decode(raw_b64, validate=True)
    if len(data) > MAX_FRAME_BYTES:
        raise HTTPException(status_code=413, detail="Frame exceeds 20MB.")
    return {"ok": True, **save_session_frame(session_id, req.frame_index, data, ext=ext)}


@app.post("/api/render/session/{session_id}/finish")
def api_render_session_finish(session_id: str) -> dict[str, Any]:
    res = finish_frame_session(session_id)
    return {"ok": True, "render": res}


# ── Adapters: Blender 8K, ComfyUI, OTIO ───────────────────────────────────────

@app.post("/api/projects/{project_id}/export/blender")
def api_export_blender(project_id: str, req: ExportBlenderRequest) -> dict[str, Any]:
    data = db.get_project(project_id)
    if not data:
        raise HTTPException(status_code=404, detail="Project not found")
    script = generate_blender_script(data, resolution=req.resolution, engine=req.engine, samples=req.samples)
    fname = f"scene_blender_{project_id}.py"
    out_path = sandbox.resolve(fname, root_name="exports", allowed_exts=[".py"])
    out_path.write_text(script, encoding="utf-8")
    return {"ok": True, "filename": fname, "download_url": f"/exports/{fname}", "blender_available": bool(find_blender()), "script": script}


@app.post("/api/projects/{project_id}/export/comfyui")
def api_export_comfyui(project_id: str, queue: bool = False) -> dict[str, Any]:
    data = db.get_project(project_id)
    if not data:
        raise HTTPException(status_code=404, detail="Project not found")
    char_wf = generate_flux_asset_sheet_workflow(data["characters"][0]) if data.get("characters") else {}
    shot_wf = generate_wan_video_workflow(data["scenes"][0]) if data.get("scenes") else {}
    res: dict[str, Any] = {"ok": True, "comfyui": check_comfyui(), "flux_asset_sheet": char_wf, "wan_video": shot_wf}
    if queue and shot_wf:
        res["queue_result"] = queue_workflow(shot_wf)
    return res


@app.post("/api/projects/{project_id}/export/otio")
def api_export_otio(project_id: str) -> dict[str, Any]:
    data = db.get_project(project_id)
    if not data:
        raise HTTPException(status_code=404, detail="Project not found")
    proj = MovieProject.model_validate(data)
    otio = export_otio(proj)
    fname = f"timeline_{project_id}.otio"
    out_path = sandbox.resolve(fname, root_name="exports", allowed_exts=[".otio"])
    out_path.write_text(json.dumps(otio, indent=2), encoding="utf-8")
    return {"ok": True, "filename": fname, "download_url": f"/exports/{fname}", "otio": otio}


# ── Code Sandbox Evaluator ────────────────────────────────────────────────────

@app.post("/api/sandbox/eval")
def api_sandbox_eval(req: SandboxEvalRequest) -> dict[str, Any]:
    try:
        value = CodeSandbox.eval_expression(req.expression, req.context)
        return {"ok": True, "expression": req.expression, "result": value}
    except SandboxViolationError as exc:
        return JSONResponse(status_code=400, content={"ok": False, "error": str(exc), "sandbox_blocked": True})


# ── WebSocket Live Events ─────────────────────────────────────────────────────

@app.post("/mcp")
async def mcp_http(request: Request) -> Any:
    """MCP over streamable HTTP (JSON replies). Needs `Authorization: Bearer <data/mcp-token>`."""
    auth = request.headers.get("authorization", "")
    if not (auth.startswith("Bearer ") and hmac.compare_digest(auth[7:].strip().encode(), mcp_token().encode())):
        return JSONResponse(status_code=401, content={"jsonrpc": "2.0", "id": None, "error": {"code": -32001, "message": "Unauthorized"}},
                            headers={"www-authenticate": "Bearer"})
    if request.headers.get("origin"):
        return JSONResponse(status_code=403, content={"jsonrpc": "2.0", "id": None, "error": {"code": -32001, "message": "MCP is for agents, not web pages."}})
    body = await request.body()
    if len(body) > 4 * 1024 * 1024:
        return JSONResponse(status_code=413, content={"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Request too large"}})
    try:
        msg = json.loads(body)
    except json.JSONDecodeError:
        return JSONResponse(status_code=400, content={"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
    if isinstance(msg, list):
        return JSONResponse(status_code=400, content={"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Batches are not supported"}})
    reply = await asyncio.to_thread(handle_rpc, mcp_ctx, msg)
    if reply is None:
        return Response(status_code=202)
    return JSONResponse(reply)


@app.get("/mcp")
def mcp_http_get() -> Response:
    """No server-sent event stream: every reply comes back on its POST."""
    return Response(status_code=405, headers={"allow": "POST"})


@app.websocket("/ws/events")
async def ws_events(ws: WebSocket) -> None:
    if not origin_allowed(ws.headers.get("origin")) or not host_allowed(ws.headers.get("host")):
        await ws.close(code=1008)
        return
    await hub.connect(ws)
    await ws.send_text(json.dumps({"type": "connected", "service": "OpenCinema", "version": __version__}))
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        hub.disconnect(ws)


# ── Static Mounts & React SPA Fallback ────────────────────────────────────────

app.mount("/exports", StaticFiles(directory=str(EXPORTS_DIR)), name="exports")
app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")

if (FRONTEND_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")


@app.get("/{full_path:path}")
def serve_spa(full_path: str):
    if full_path.startswith("api/") or full_path.startswith("ws/"):
        raise HTTPException(status_code=404, detail="API route not found")
    if FRONTEND_DIST.exists():
        candidate = (FRONTEND_DIST / full_path).resolve()
        if full_path and candidate.is_file() and candidate.is_relative_to(FRONTEND_DIST.resolve()):
            return FileResponse(candidate)
        index = FRONTEND_DIST / "index.html"
        if index.is_file():
            return FileResponse(index)
    return JSONResponse({"ok": True, "service": "OpenCinema API", "note": "Build frontend with npm run build in frontend/ to serve Studio UI."})
