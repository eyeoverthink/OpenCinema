"""
OpenCinema MCP tools, shared by the stdio server (backend/mcp_server.py) and the
authenticated HTTP endpoint (POST /mcp in backend/main.py).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opencinema import __version__
from opencinema.adapters.blender_adapter import generate_blender_script
from opencinema.adapters.comfyui_adapter import generate_flux_asset_sheet_workflow, generate_wan_video_workflow
from opencinema.camera_vault import query_camera_vault
from opencinema.crew import ProductionCrew
from opencinema.cypher_import import append_cypher_scene
from opencinema.db import Database
from opencinema.limits import MAX_DURATION_S, check_render
from opencinema.physics import simulate_world_at_time
from opencinema.render.compositor import render_project_mp4
from opencinema.render.software_3d import render_frame_pil
from opencinema.sandbox import CodeSandbox, PathSandbox
from opencinema.schema import MovieProject, check_project_id, normalize_scene_language

SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")


@dataclass
class McpContext:
    db: Database
    crew: ProductionCrew
    exports_dir: Path
    renders_dir: Path

    def __post_init__(self) -> None:
        self.sandbox = PathSandbox({"exports": self.exports_dir})


TOOLS: list[dict[str, Any]] = [
    {
        "name": "opencinema_generate_movie",
        "description": "Generate a validated opencinema/v1 movie project from natural language using the 6-agent crew.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string"},
                "duration_s": {"type": "number", "default": 24},
                "environment": {"type": "string"},
                "use_ollama": {"type": "boolean", "default": False},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "opencinema_parse_scene",
        "description": "Parse single-scene shorthand or full opencinema/v1 JSON into a persisted MovieProject.",
        "inputSchema": {"type": "object", "properties": {"scene_json": {"type": "object"}}, "required": ["scene_json"]},
    },
    {
        "name": "opencinema_import_cypher",
        "description": "Append a reference-only Cypher rehearsal to a COPY of a saved native movie. Requires the pinned Pi atlas. Preserves instructions; reports off-grid timing; not source voice or identity proof.",
        "inputSchema": {"type": "object", "properties": {
            "project_id": {"type": "string"}, "actor_id": {"type": "string", "enum": ["pi"]},
            "source_json": {"type": "string", "maxLength": 250000}},
            "required": ["project_id", "actor_id", "source_json"], "additionalProperties": False},
    },
    {
        "name": "opencinema_list_projects",
        "description": "List all saved movie projects in SQLite.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "opencinema_get_project",
        "description": "Retrieve a full movie project by project_id.",
        "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}}, "required": ["project_id"]},
    },
    {
        "name": "opencinema_camera_vault",
        "description": "Query the 46-move camera vault by category or keyword.",
        "inputSchema": {
            "type": "object",
            "properties": {"category": {"type": "string"}, "query": {"type": "string"}},
        },
    },
    {
        "name": "opencinema_simulate_physics",
        "description": "Evaluate deterministic 3D physics state of a project at timestamp t_s.",
        "inputSchema": {
            "type": "object",
            "properties": {"project_id": {"type": "string"}, "t_s": {"type": "number", "default": 1.0}},
            "required": ["project_id"],
        },
    },
    {
        "name": "opencinema_inspect_scene",
        "description": "Render a real frame for a scene and run Critic visual inspection (+ optional auto-correction).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "scene_id": {"type": "string", "default": "S01"},
                "auto_correct": {"type": "boolean", "default": False},
            },
            "required": ["project_id"],
        },
    },
    {
        "name": "opencinema_render_mp4",
        "description": "Render a project to a real H.264 Rec.709 MP4 with audio & subtitles via FFmpeg.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "max_duration_s": {"type": "number", "default": 6},
                "width": {"type": "integer", "default": 480},
                "height": {"type": "integer", "default": 270},
            },
            "required": ["project_id"],
        },
    },
    {
        "name": "opencinema_export_blender",
        "description": "Generate standalone Blender 3.6/4.x/5.x Cycles 8K Python build script.",
        "inputSchema": {
            "type": "object",
            "properties": {"project_id": {"type": "string"}, "resolution": {"type": "string", "default": "8k"}},
            "required": ["project_id"],
        },
    },
    {
        "name": "opencinema_export_comfyui",
        "description": "Generate ComfyUI FLUX asset-sheet and Wan/LTX-Video neural workflow JSONs.",
        "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}}, "required": ["project_id"]},
    },
    {
        "name": "opencinema_sandbox_eval",
        "description": "Safely evaluate a procedural math expression inside the AST CodeSandbox.",
        "inputSchema": {
            "type": "object",
            "properties": {"expression": {"type": "string"}, "context": {"type": "object"}},
            "required": ["expression"],
        },
    },
    {
        "name": "opencinema_make_short",
        "description": (
            "One call from an idea to a finished MP4: the 6-agent crew writes and plans the project, the Critic "
            "checks a frame of every scene and auto-corrects lighting and camera, then it renders an MP4 with "
            "dialogue, music and subtitles. Returns the project_id, the MP4 path and URL, and the Critic's report. "
            "With engine sdxl (the default when ComfyUI runs) each scene is a real SDXL painting; allow 1-2 minutes per scene."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "What the short is about."},
                "duration_s": {"type": "number", "default": 10, "minimum": 2, "maximum": 60},
                "environment": {"type": "string", "description": "Optional, e.g. deep_ocean; detected from the prompt if left out."},
                "use_ollama": {"type": "boolean", "default": True, "description": "Write with the local Ollama crew; false uses the built-in templates (fast, offline)."},
                "width": {"type": "integer", "default": 640, "minimum": 16, "maximum": 1920},
                "height": {"type": "integer", "default": 360, "minimum": 16, "maximum": 1080},
                "render": {"type": "boolean", "default": True, "description": "false: plan and check only, no MP4."},
                "engine": {"type": "string", "enum": ["auto", "sdxl", "preview"], "default": "auto",
                           "description": "sdxl: real painted frames from local ComfyUI SDXL (about 1-2 min per scene), moved by each scene's camera move. "
                                          "preview: fast box-shape layout preview. auto: sdxl when ComfyUI is ready, else preview (and it says so)."},
            },
            "required": ["prompt"],
        },
    },
]

MAKE_SHORT_MAX_S = 60.0


def make_short(ctx: McpContext, args: dict[str, Any]) -> dict[str, Any]:
    prompt = str(args.get("prompt") or "").strip()
    if not prompt or len(prompt) > 4000:
        raise ValueError("prompt is required (up to 4000 characters).")
    duration = float(args.get("duration_s", 10))
    if not (2.0 <= duration <= MAKE_SHORT_MAX_S):
        raise ValueError(f"duration_s must be between 2 and {MAKE_SHORT_MAX_S:g} for a short.")
    width, height = int(args.get("width", 640)), int(args.get("height", 360))
    if not (16 <= width <= 1920 and 16 <= height <= 1080):
        raise ValueError("A short renders at up to 1920x1080.")

    proj = ctx.crew.run_pipeline(
        prompt=prompt,
        duration_s=duration,
        environment=args.get("environment"),
        use_ollama=bool(args.get("use_ollama", True)),
    )
    critic = []
    for scene in proj.scenes:
        mid = scene.start_s + scene.duration * 0.5
        frame = render_frame_pil(proj.model_dump(), mid, width=480, height=270, show_hud=False, show_subtitles=False)
        report = ctx.crew.inspect_scene_frame(proj, scene.id, frame, auto_correct=True)
        critic.append({k: report[k] for k in ("scene_id", "score", "issues", "auto_corrected")})
    ctx.db.save_project(proj.model_dump())  # keep the Critic's corrections

    out: dict[str, Any] = {
        "project_id": proj.project_id,
        "title": proj.title,
        "logline": proj.logline,
        "scenes": len(proj.scenes),
        "validation": proj.validation,
        "writer": getattr(ctx.crew, "last_writer", None),  # "deterministic" = the canned story, not the model
        "critic": critic,
    }
    if args.get("render", True):
        wanted = str(args.get("engine") or "auto")
        if wanted not in {"auto", "sdxl", "preview"}:
            raise ValueError("engine must be auto, sdxl or preview.")
        engine = "software_3d"
        if wanted in {"auto", "sdxl"}:
            from .render.sdxl_stills import sdxl_available

            avail = sdxl_available()
            if avail["available"]:
                engine = "sdxl_stills"
            elif wanted == "sdxl":
                raise ValueError(f"SDXL isn't available: {avail['reason']}")
            else:
                out["engine_note"] = f"Rendered as a box-shape layout preview, because SDXL isn't available: {avail['reason']}"
        render = render_project_mp4(
            proj.model_dump(), width=width, height=height, max_duration_s=duration, engine=engine,
            exports_dir=ctx.exports_dir, renders_dir=ctx.renders_dir,
        )
        out["engine"] = render["engine"]
        if render.get("paintings"):
            out["paintings"] = [{k: p[k] for k in ("scene_id", "move", "still_url", "repaints")} | {"critic": p["critic"]} for p in render["paintings"]]
            from .render.sdxl_stills import vision_summary

            out["vision"] = vision_summary(render["paintings"])  # checked vs couldn't check, never blurred
            if render.get("cast_references"):
                out["cast_references"] = render["cast_references"]  # one portrait per character, used in every scene
        out["mp4"] = {k: render[k] for k in ("output_path", "download_url", "srt_url", "duration_s", "width", "height", "fps", "size_bytes", "tts_lines")}
        out["open_in_studio"] = f"http://127.0.0.1:8000{render['download_url']}"
    return out


def handle_tool_call(ctx: McpContext, name: str, args: dict[str, Any]) -> Any:
    if "project_id" in args:
        args = {**args, "project_id": check_project_id(args["project_id"])}
    if name == "opencinema_make_short":
        return make_short(ctx, args)
    if name == "opencinema_generate_movie":
        p = ctx.crew.run_pipeline(
            prompt=args["prompt"],
            duration_s=min(max(float(args.get("duration_s", 24)), 2.0), MAX_DURATION_S),
            environment=args.get("environment"),
            use_ollama=bool(args.get("use_ollama", False)),
        )
        return {"project_id": p.project_id, "title": p.title, "scene_count": len(p.scenes), "validation": p.validation}
    if name == "opencinema_parse_scene":
        p = normalize_scene_language(args["scene_json"])
        ctx.db.save_project(p.model_dump())
        return {"project_id": p.project_id, "title": p.title, "validation": p.validation}
    if name == "opencinema_import_cypher":
        original = ctx.db.get_project(args["project_id"])
        if original is None:
            raise ValueError("Source movie project not found.")
        project, timing = append_cypher_scene(original, args.get("source_json"), args.get("actor_id"))
        ctx.db.save_project(project.model_dump())
        return {"project_id": project.project_id, "scene_id": project.scenes[-1].id,
                "title": project.title, "timing": timing}
    if name == "opencinema_list_projects":
        return {"projects": ctx.db.list_projects()}
    if name == "opencinema_get_project":
        return ctx.db.get_project(args["project_id"]) or {"error": "not found"}
    if name == "opencinema_camera_vault":
        moves = query_camera_vault(args.get("category", ""), args.get("query", ""))
        return {"count": len(moves), "moves": moves}
    if name == "opencinema_simulate_physics":
        data = ctx.db.get_project(args["project_id"])
        if not data:
            return {"error": "project not found"}
        return simulate_world_at_time(data.get("objects", []), data.get("characters", []), data["scenes"][0]["world"], float(args.get("t_s", 1.0)))
    if name == "opencinema_inspect_scene":
        data = ctx.db.get_project(args["project_id"])
        if not data:
            return {"error": "project not found"}
        proj = MovieProject.model_validate(data)
        sc = next((s for s in proj.scenes if s.id == args.get("scene_id", "S01")), proj.scenes[0])
        img = render_frame_pil(proj.model_dump(), sc.start_s + sc.duration * 0.5, width=480, height=270, show_hud=False)
        return ctx.crew.inspect_scene_frame(proj, sc.id, img, auto_correct=bool(args.get("auto_correct", False)))
    if name == "opencinema_render_mp4":
        data = ctx.db.get_project(args["project_id"])
        if not data:
            return {"error": "project not found"}
        size = check_render(
            width=int(args.get("width", 480)),
            height=int(args.get("height", 270)),
            max_duration_s=float(args.get("max_duration_s", 6)),
        )
        return render_project_mp4(data, **size, exports_dir=ctx.exports_dir, renders_dir=ctx.renders_dir)
    if name == "opencinema_export_blender":
        data = ctx.db.get_project(args["project_id"])
        if not data:
            return {"error": "project not found"}
        py = generate_blender_script(data, resolution=args.get("resolution", "8k"))
        out = ctx.sandbox.resolve(f"mcp_blender_{args['project_id']}.py", root_name="exports", allowed_exts=[".py"])
        out.write_text(py, encoding="utf-8")
        return {"file": str(out), "bytes": len(py)}
    if name == "opencinema_export_comfyui":
        data = ctx.db.get_project(args["project_id"])
        if not data:
            return {"error": "project not found"}
        return {
            "flux": generate_flux_asset_sheet_workflow(data["characters"][0]) if data.get("characters") else {},
            "wan": generate_wan_video_workflow(data["scenes"][0]) if data.get("scenes") else {},
        }
    if name == "opencinema_sandbox_eval":
        return {"result": CodeSandbox.eval_expression(args["expression"], args.get("context"))}
    raise ValueError(f"Unknown tool: {name}")



def handle_rpc(ctx: McpContext, req: Any) -> dict[str, Any] | None:
    """One JSON-RPC 2.0 message in, its reply out (None for notifications)."""
    if not isinstance(req, dict) or req.get("jsonrpc") != "2.0" or not isinstance(req.get("method"), str):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    req_id = req.get("id")
    method = req["method"]
    params = req.get("params") or {}
    if req_id is None:  # notification: no reply
        return None
    try:
        if method == "initialize":
            asked = params.get("protocolVersion") if isinstance(params, dict) else None
            version = asked if asked in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[0]
            return {"jsonrpc": "2.0", "id": req_id, "result": {
                "protocolVersion": version,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "opencinema-mcp", "version": __version__},
            }}
        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
        if method == "tools/call":
            name = params.get("name", "")
            args = params.get("arguments") or {}
            if not isinstance(args, dict):
                raise ValueError("arguments must be an object")
            result = handle_tool_call(ctx, name, args)
            return {"jsonrpc": "2.0", "id": req_id, "result": {
                "content": [{"type": "text", "text": json.dumps(result)}], "isError": False}}
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}
    except Exception as exc:  # a tool's own failure is a result the agent can read
        return {"jsonrpc": "2.0", "id": req_id, "result": {
            "content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True}}
