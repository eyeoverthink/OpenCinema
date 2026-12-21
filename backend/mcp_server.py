#!/usr/bin/env python3
"""
OpenCinema v0.1 — Real stdio JSON-RPC 2.0 MCP Server.
Exposes 11 filmmaking tools wired directly to SQLite, the 6-agent AI Production Crew,
46-move camera vault, deterministic physics, Critic visual inspection, Blender 8K
adapter, ComfyUI adapter, OTIO exporter, FFmpeg MP4 renderer, and AST CodeSandbox.

Connect from OpenCode, Claude Code, or Claude Desktop via stdio transport.
NOTE: stdout is strictly reserved for JSON-RPC messages; all logs go to stderr.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from opencinema import __version__
from opencinema.adapters.blender_adapter import generate_blender_script
from opencinema.adapters.comfyui_adapter import generate_flux_asset_sheet_workflow, generate_wan_video_workflow
from opencinema.adapters.otio_adapter import export_otio
from opencinema.camera_vault import query_camera_vault
from opencinema.config import DB_PATH, EXPORTS_DIR, RENDERS_DIR, ensure_dirs
from opencinema.crew import ProductionCrew
from opencinema.db import Database
from opencinema.ollama_client import OllamaClient
from opencinema.physics import simulate_world_at_time
from opencinema.render.compositor import render_project_mp4
from opencinema.render.software_3d import render_frame_pil
from opencinema.sandbox import CodeSandbox
from opencinema.schema import MovieProject, normalize_scene_language

ensure_dirs()
db = Database(DB_PATH)
ollama = OllamaClient()
crew = ProductionCrew(db=db, ollama=ollama)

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
]


def _handle_tool_call(name: str, args: dict[str, Any]) -> Any:
    if name == "opencinema_generate_movie":
        p = crew.run_pipeline(
            prompt=args["prompt"],
            duration_s=float(args.get("duration_s", 24)),
            environment=args.get("environment"),
            use_ollama=bool(args.get("use_ollama", False)),
        )
        return {"project_id": p.project_id, "title": p.title, "scene_count": len(p.scenes), "validation": p.validation}
    if name == "opencinema_parse_scene":
        p = normalize_scene_language(args["scene_json"])
        db.save_project(p.model_dump())
        return {"project_id": p.project_id, "title": p.title, "validation": p.validation}
    if name == "opencinema_list_projects":
        return {"projects": db.list_projects()}
    if name == "opencinema_get_project":
        return db.get_project(args["project_id"]) or {"error": "not found"}
    if name == "opencinema_camera_vault":
        moves = query_camera_vault(args.get("category", ""), args.get("query", ""))
        return {"count": len(moves), "moves": moves}
    if name == "opencinema_simulate_physics":
        data = db.get_project(args["project_id"])
        if not data:
            return {"error": "project not found"}
        return simulate_world_at_time(data.get("objects", []), data.get("characters", []), data["scenes"][0]["world"], float(args.get("t_s", 1.0)))
    if name == "opencinema_inspect_scene":
        data = db.get_project(args["project_id"])
        if not data:
            return {"error": "project not found"}
        proj = MovieProject.model_validate(data)
        sc = next((s for s in proj.scenes if s.id == args.get("scene_id", "S01")), proj.scenes[0])
        img = render_frame_pil(proj.model_dump(), sc.start_s + sc.duration * 0.5, width=480, height=270, show_hud=False)
        return crew.inspect_scene_frame(proj, sc.id, img, auto_correct=bool(args.get("auto_correct", False)))
    if name == "opencinema_render_mp4":
        data = db.get_project(args["project_id"])
        if not data:
            return {"error": "project not found"}
        return render_project_mp4(
            data,
            width=int(args.get("width", 480)),
            height=int(args.get("height", 270)),
            max_duration_s=float(args.get("max_duration_s", 6)),
            exports_dir=EXPORTS_DIR,
            renders_dir=RENDERS_DIR,
        )
    if name == "opencinema_export_blender":
        data = db.get_project(args["project_id"])
        if not data:
            return {"error": "project not found"}
        py = generate_blender_script(data, resolution=args.get("resolution", "8k"))
        out = EXPORTS_DIR / f"mcp_blender_{args['project_id']}.py"
        out.write_text(py, encoding="utf-8")
        return {"file": str(out), "bytes": len(py)}
    if name == "opencinema_export_comfyui":
        data = db.get_project(args["project_id"])
        if not data:
            return {"error": "project not found"}
        return {
            "flux": generate_flux_asset_sheet_workflow(data["characters"][0]) if data.get("characters") else {},
            "wan": generate_wan_video_workflow(data["scenes"][0]) if data.get("scenes") else {},
        }
    if name == "opencinema_sandbox_eval":
        return {"result": CodeSandbox.eval_expression(args["expression"], args.get("context"))}
    raise ValueError(f"Unknown tool: {name}")


def _send(msg: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def main() -> None:
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        req_id = None
        try:
            req = json.loads(raw)
            req_id = req.get("id")
            method = req.get("method", "")
            params = req.get("params") or {}

            if method == "initialize":
                _send({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "opencinema-mcp", "version": __version__},
                    },
                })
            elif method == "notifications/initialized":
                continue
            elif method == "tools/list":
                _send({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
            elif method == "tools/call":
                name = params.get("name", "")
                args = params.get("arguments") or {}
                result = _handle_tool_call(name, args)
                _send({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"content": [{"type": "text", "text": json.dumps(result)}], "isError": False},
                })
            elif req_id is not None:
                _send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}})
        except Exception as exc:
            if req_id is not None:
                _send({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True},
                })


if __name__ == "__main__":
    main()
