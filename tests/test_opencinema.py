"""
Comprehensive automated verification suite for OpenCinema v0.1.
NO simulated/mocked results: tests real SQLite persistence, real physics, real sandboxes,
real visual frame inspection & auto-correction, real Blender 8K py_compile, real 10s MP4
export with Windows SAPI TTS + SRT + Rec.709 bt709 verified via ffprobe, real FastAPI
TestClient + WebSocket, real stdio MCP JSON-RPC subprocess, and live Ollama integration.
"""

from __future__ import annotations

import json
import os
import py_compile
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from opencinema.adapters.blender_adapter import generate_blender_script
from opencinema.adapters.comfyui_adapter import generate_flux_asset_sheet_workflow, generate_wan_video_workflow
from opencinema.adapters.otio_adapter import export_otio
from opencinema.camera_vault import CAMERA_CATEGORIES, CAMERA_VAULT, eval_camera_pose, resolve_move_id
from opencinema.crew import ProductionCrew, validate_project
from opencinema.db import Database
from opencinema.ollama_client import OllamaClient
from opencinema.physics import simulate_world_at_time
from opencinema.render.compositor import find_ffprobe, render_project_mp4
from opencinema.render.software_3d import render_frame_pil
from opencinema.sandbox import CodeSandbox, PathSandbox, SandboxViolationError
from opencinema.schema import MovieProject, normalize_scene_language

UNDERWATER_SHORTHAND = {
    "scene": "Underwater Discovery",
    "duration": 10,
    "fps": 24,
    "world": {"environment": "deep_ocean", "depth": 4000, "volumetric_fog": True},
    "characters": [{"id": "explorer_01", "action": "discover_signal", "emotion": "astonishment"}],
    "camera": {"lens": 35, "movement": "slow_dolly_in", "target": "ancient_structure"},
    "lighting": {"style": "cinematic", "color": "deep_blue"},
    "dialogue": "We're not alone down here.",
}


def test_underwater_shorthand_normalization():
    proj = normalize_scene_language(UNDERWATER_SHORTHAND)
    assert proj.schema_version == "opencinema/v1"
    assert proj.title == "Underwater Discovery"
    assert proj.total_duration_s == 10.0
    assert proj.scenes[0].camera.move_id == "dolly_in"
    assert proj.scenes[0].world.environment == "deep_ocean"
    assert proj.scenes[0].world.depth == 4000
    assert proj.scenes[0].dialogue == "We're not alone down here."
    assert len(proj.scenes[0].camera.keyframes_3d) >= 10
    assert proj.validation["valid"] is True


def test_camera_vault_46_moves_and_aliases():
    assert len(CAMERA_VAULT) == 46
    assert len(CAMERA_CATEGORIES) == 7
    assert resolve_move_id("slow_dolly_in") == "dolly_in"
    for move in CAMERA_VAULT:
        for t in (0.0, 0.5, 1.0):
            pose = eval_camera_pose(move["id"], t)
            assert len(pose["pos"]) == 3
            assert all(abs(v) < 1000 for v in pose["pos"])
            assert 5.0 < pose["fov_deg"] < 130.0


def test_deterministic_physics_ocean_vs_land():
    objs = [{"id": "probe", "geometry": "sphere", "position": [0.0, 3.0, 0.0], "scale": [0.5, 0.5, 0.5], "physics": {"dynamic": True, "mass": 2.0, "buoyancy": 1.0, "drag": 0.6, "bob_amplitude": 0.15, "bob_freq": 1.0}}]
    ocean = simulate_world_at_time(objs, [], {"environment": "deep_ocean", "fluid_density": 1.025}, 2.0)
    land = simulate_world_at_time(objs, [], {"environment": "scifi_observatory", "fluid_density": 0.0}, 2.0)
    # Buoyant ocean probe stays elevated near y=3, while land probe falls to floor (y=0.25)
    assert ocean["objects"]["probe"]["position"][1] > 2.5
    assert land["objects"]["probe"]["position"][1] <= 0.6


def test_sqlite_persistence_across_connections(tmp_path: Path):
    db_file = tmp_path / "test_oc.db"
    db1 = Database(db_file)
    proj = normalize_scene_language(UNDERWATER_SHORTHAND)
    db1.save_project(proj.model_dump())
    db1.upsert_character(proj.characters[0].model_dump(), project_id=proj.project_id)
    db1.add_memory(proj.project_id, "test", "k", {"v": 42})
    db1.log_agent_run(project_id=proj.project_id, agent_name="Writer", status="done", summary="ok")

    db2 = Database(db_file)
    loaded = db2.get_project(proj.project_id)
    assert loaded is not None and loaded["title"] == "Underwater Discovery"
    chars = db2.list_characters(proj.project_id)
    assert len(chars) >= 1 and chars[0]["id"] == "explorer_01"
    hist = db2.get_project_history(proj.project_id)
    assert len(hist["agent_runs"]) == 1 and len(hist["memory_entries"]) == 1


def test_path_and_code_sandboxes(tmp_path: Path):
    ps = PathSandbox({"data": tmp_path / "data"})
    ok = ps.resolve("sub/file.png", root_name="data", allowed_exts=[".png"])
    assert ok.is_relative_to((tmp_path / "data").resolve())

    with pytest.raises(SandboxViolationError):
        ps.resolve("../../outside.txt", root_name="data")
    with pytest.raises(SandboxViolationError):
        ps.resolve("C:/Windows/System32/cmd.exe", root_name="data")
    with pytest.raises(SandboxViolationError):
        ps.resolve("bad.exe", root_name="data", allowed_exts=[".png"])

    assert abs(CodeSandbox.eval_expression("sin(pi / 2) * 3.0 + clamp(t, 0, 1)", {"t": 2.5}) - 4.0) < 1e-6

    for payload in [
        "__import__('os').system('echo hi')",
        "open('secret.txt').read()",
        "(1).__class__.__bases__",
        "eval('1+1')",
        "lambda x: x",
    ]:
        with pytest.raises(SandboxViolationError):
            CodeSandbox.eval_expression(payload)


def test_critic_visual_inspection_and_auto_correction(tmp_path: Path):
    proj = normalize_scene_language(UNDERWATER_SHORTHAND)
    # Intentionally underexpose scene
    proj.scenes[0].lighting.key_intensity = 0.05
    proj.scenes[0].lighting.ambient_intensity = 0.02

    dark_img = render_frame_pil(proj.model_dump(), 2.0, width=320, height=180, show_hud=False, show_subtitles=False)
    crew = ProductionCrew(db=Database(tmp_path / "vis.db"))
    report_before = crew.inspect_scene_frame(proj, "S01", dark_img, auto_correct=True)
    assert any(i["code"] == "UNDEREXPOSED" for i in report_before["issues"])
    assert report_before["auto_corrected"] is True

    bright_img = render_frame_pil(proj.model_dump(), 2.0, width=320, height=180, show_hud=False, show_subtitles=False)
    report_after = crew.inspect_scene_frame(proj, "S01", bright_img, auto_correct=False)
    assert report_after["metrics"]["mean_luma"] > report_before["metrics"]["mean_luma"] + 5.0


def test_adapters_blender_comfyui_otio(tmp_path: Path):
    proj = normalize_scene_language(UNDERWATER_SHORTHAND)
    py_src = generate_blender_script(proj, resolution="8k", engine="CYCLES", samples=128)
    assert "7680" in py_src and "4320" in py_src and "opencinema_v1" in py_src
    script_file = tmp_path / "scene_blender.py"
    script_file.write_text(py_src, encoding="utf-8")
    py_compile.compile(str(script_file), doraise=True)

    flux = generate_flux_asset_sheet_workflow(proj.characters[0].model_dump())
    wan = generate_wan_video_workflow(proj.scenes[0].model_dump())
    assert "KSampler" in json.dumps(flux) and "KSampler" in json.dumps(wan)

    otio = export_otio(proj)
    assert otio["OTIO_SCHEMA"] == "Timeline.1"
    assert len(otio["tracks"]["children"]) == 2


def test_real_10s_mp4_export_with_tts_and_srt_verified_by_ffprobe(tmp_path: Path):
    proj = normalize_scene_language(UNDERWATER_SHORTHAND)
    res = render_project_mp4(
        proj.model_dump(),
        width=480,
        height=270,
        fps=12,
        max_duration_s=10.0,
        enable_tts=True,
        exports_dir=tmp_path / "exports",
        renders_dir=tmp_path / "renders",
    )
    out = Path(res["output_path"])
    assert out.exists() and out.stat().st_size > 20_000
    assert res["subtitle_count"] >= 1
    if os.name == "nt":
        assert res["tts_lines"] >= 1

    ffprobe = find_ffprobe()
    assert ffprobe is not None
    probe = subprocess.run(
        [ffprobe, "-v", "quiet", "-print_format", "json", "-show_streams", "-show_format", str(out)],
        capture_output=True,
        text=True,
        check=True,
    )
    meta = json.loads(probe.stdout)
    streams = meta["streams"]
    codecs = {s.get("codec_name") for s in streams}
    assert "h264" in codecs
    assert "aac" in codecs
    assert "mov_text" in codecs
    v_stream = next(s for s in streams if s.get("codec_type") == "video")
    assert v_stream.get("color_space") == "bt709"
    assert float(meta["format"]["duration"]) >= 8.5


def test_live_ollama_health_and_json():
    client = OllamaClient()
    h = client.health()
    if not h["available"]:
        pytest.skip("Ollama daemon not running")
    fast_model = client.pick_model("qwen2.5:1.5b", h["models"])
    out = client.generate_json(
        'Return JSON: {"scene": "Ocean Test", "ok": true}',
        model=fast_model,
        timeout=45.0,
        num_predict=64,
    )
    assert isinstance(out["data"], dict) and out["data"].get("ok") is True

    crew = ProductionCrew(ollama=client)
    proj = crew.run_pipeline(
        prompt="Discovering an intelligent signal beneath the deep ocean.",
        duration_s=12.0,
        environment="deep_ocean",
        use_ollama=True,
        ollama_model=fast_model,
    )
    assert proj.schema_version == "opencinema/v1"
    assert len(proj.scenes) >= 1
    assert proj.validation["valid"] is True


def test_fastapi_endpoints_and_websocket_and_spa():
    sys.path.insert(0, str(BACKEND))
    from main import app

    client = TestClient(app, base_url="http://127.0.0.1")
    r_root = client.get("/")
    assert r_root.status_code == 200

    health = client.get("/api/health").json()
    assert health["ok"] is True and health["ffmpeg"]["available"] is True

    vault = client.get("/api/camera-vault?category=Specials").json()
    assert vault["count"] == 6

    parsed = client.post("/api/parse-scene", json=UNDERWATER_SHORTHAND).json()
    assert parsed["ok"] is True
    pid = parsed["project"]["project_id"]

    insp = client.post(f"/api/projects/{pid}/inspect", json={"scene_id": "S01", "auto_correct": False}).json()
    assert insp["ok"] is True and "mean_luma" in insp["report"]["metrics"]

    sb_ok = client.post("/api/sandbox/eval", json={"expression": "sin(0) + 7"}).json()
    assert sb_ok["result"] == 7.0
    sb_bad = client.post("/api/sandbox/eval", json={"expression": "__import__('os')"})
    assert sb_bad.status_code == 400

    with client.websocket_connect("ws://127.0.0.1/ws/events") as ws:
        hello = json.loads(ws.receive_text())
        assert hello["type"] == "connected"

    assert client.delete(f"/api/projects/{pid}").status_code == 200


def test_mcp_stdio_server_real_subprocess():
    proc = subprocess.Popen(
        [sys.executable, str(BACKEND / "mcp_server.py")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdin and proc.stdout
    try:
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n")
        proc.stdin.flush()
        r1 = json.loads(proc.stdout.readline())
        assert r1["result"]["serverInfo"]["name"] == "opencinema-mcp"

        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}) + "\n")
        proc.stdin.flush()
        r2 = json.loads(proc.stdout.readline())
        assert len(r2["result"]["tools"]) == 12

        proc.stdin.write(json.dumps({
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "opencinema_camera_vault", "arguments": {"category": "Specials"}},
        }) + "\n")
        proc.stdin.flush()
        r3 = json.loads(proc.stdout.readline())
        payload = json.loads(r3["result"]["content"][0]["text"])
        assert payload["count"] == 6
    finally:
        proc.terminate()
        proc.wait(timeout=5)
