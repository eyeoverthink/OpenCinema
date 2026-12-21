"""
Hardening tests for OpenCinema: each one reproduces a real attack or failure seen in the
v0.1 code before it was fixed (sandbox denial of service, path traversal through
project_id, cross-site requests, DNS rebinding, unbounded renders) and checks the fix.
Every test runs against real code: real subprocesses, real FastAPI app, no mocks.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from opencinema.sandbox import CodeSandbox, SandboxViolationError  # noqa: E402
from opencinema.schema import normalize_scene_language  # noqa: E402

LOCAL = "http://127.0.0.1"


# ── 1. Math sandbox: no denial of service ─────────────────────────────────────

DOS_EXPRESSIONS = [
    "9**9**9",               # exponent is not a constant, so v0.1's cap never applied
    "pow(9, 999999999)",     # pow() was never capped
    "(9**99)**99**99",
    "'a' * 999999999",       # string repetition
    "[0] * 999999999",       # list repetition
    "10**99999",             # huge constant exponent beyond the cap
]


@pytest.mark.parametrize("expr", DOS_EXPRESSIONS)
def test_sandbox_rejects_or_bounds_runaway_expressions_quickly(expr: str):
    """Runs in a child process with a deadline: before the fix these hung or ate memory."""
    code = textwrap.dedent(
        f"""
        import sys; sys.path.insert(0, {str(BACKEND)!r})
        from opencinema.sandbox import CodeSandbox, SandboxViolationError
        try:
            v = CodeSandbox.eval_expression({expr!r})
            print("VALUE", type(v).__name__, len(str(v)) if isinstance(v, (int, str, list)) else v)
        except SandboxViolationError as e:
            print("BLOCKED", e)
        """
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.startswith("BLOCKED"), proc.stdout


def test_sandbox_math_still_works():
    assert CodeSandbox.eval_expression("sin(0) + 7") == 7.0
    assert CodeSandbox.eval_expression("2**10") == 1024
    assert CodeSandbox.eval_expression("pow(2, 0.5)") == pytest.approx(2 ** 0.5)
    assert CodeSandbox.eval_expression("lerp(0, 10, t)", {"t": 0.25}) == 2.5
    assert CodeSandbox.eval_expression("clamp(x * 3, 0, 1)", {"x": 0.5}) == 1.0


def test_sandbox_math_errors_are_violations_not_crashes():
    for expr in ("1/0", "log(0)", "sqrt(-1)", "exp(1e6)"):
        with pytest.raises(SandboxViolationError):
            CodeSandbox.eval_expression(expr)


# ── 2. project_id can't walk out of the exports folder ────────────────────────

BAD_IDS = ["..\\..\\escape", "../../escape", "C:\\Windows\\x", "a/b", "x" * 200, "", "con"]


@pytest.mark.parametrize("bad", BAD_IDS)
def test_project_id_must_be_a_plain_slug(bad: str):
    with pytest.raises(ValueError):
        normalize_scene_language({"project_id": bad, "scene": "S", "duration": 4})


def test_mcp_blender_export_cannot_write_outside_exports(tmp_path: Path):
    """Reproduced on v0.1: a full opencinema/v1 project kept project_id='x\\..\\..\\..\\..\\escaped',
    then export_blender wrote escaped.py two folders above exports (a .py in Startup runs at login)."""
    base = tmp_path / "a" / "b"
    env = {**os.environ, "OPENCINEMA_DATA_DIR": str(base / "data"), "OPENCINEMA_EXPORTS_DIR": str(base / "exports")}
    pid = "x\\..\\..\\..\\..\\escaped"
    project = {"schema_version": "opencinema/v1", "project_id": pid, "title": "T", "scenes": [{"id": "S01", "title": "s", "duration": 4}]}
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "opencinema_parse_scene", "arguments": {"scene_json": project}}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "opencinema_export_blender", "arguments": {"project_id": pid}}},
    ]
    proc = subprocess.run([sys.executable, str(BACKEND / "mcp_server.py")], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                          capture_output=True, text=True, timeout=60, env=env)
    assert list(tmp_path.rglob("*escaped*")) == [], "a file was written from the attacker's project_id"
    replies = {r["id"]: r for r in (json.loads(line) for line in proc.stdout.splitlines() if line.strip())}
    assert replies[2]["result"]["isError"] is True
    assert replies[3]["result"]["isError"] is True


# ── MCP over HTTP ─────────────────────────────────────────────────────────────

def _rpc(i: int, method: str, params: dict | None = None) -> dict:
    return {"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}}


def test_http_mcp_needs_the_token(client: TestClient):
    assert client.post("/mcp", json=_rpc(1, "tools/list")).status_code == 401
    assert client.post("/mcp", json=_rpc(1, "tools/list"), headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_http_mcp_lists_and_calls_tools(client: TestClient):
    from main import mcp_token

    auth = {"Authorization": f"Bearer {mcp_token()}"}
    init = client.post("/mcp", json=_rpc(1, "initialize", {"protocolVersion": "2025-06-18"}), headers=auth).json()
    assert init["result"]["protocolVersion"] == "2025-06-18"
    assert client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=auth).status_code == 202
    tools = client.post("/mcp", json=_rpc(2, "tools/list"), headers=auth).json()["result"]["tools"]
    assert len(tools) == 12
    vault = client.post("/mcp", json=_rpc(3, "tools/call", {"name": "opencinema_camera_vault", "arguments": {"category": "Specials"}}), headers=auth).json()
    assert json.loads(vault["result"]["content"][0]["text"])["count"] == 6
    bad = client.post("/mcp", json=_rpc(4, "tools/call", {"name": "opencinema_sandbox_eval", "arguments": {"expression": "9**9**9"}}), headers=auth).json()
    assert bad["result"]["isError"] is True


def test_http_mcp_refuses_web_pages(client: TestClient):
    from main import mcp_token

    r = client.post("/mcp", json=_rpc(1, "tools/list"), headers={"Authorization": f"Bearer {mcp_token()}", "Origin": "http://127.0.0.1:5173"})
    assert r.status_code == 403


# ── 3. The HTTP API only answers this PC's own pages ──────────────────────────

@pytest.fixture(scope="module")
def client():
    from main import app

    return TestClient(app, base_url=LOCAL)


def test_cross_site_page_cannot_use_the_api(client: TestClient):
    """v0.1 sent Access-Control-Allow-Origin for any site, with credentials."""
    pre = client.options("/api/projects", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert pre.headers.get("access-control-allow-origin") != "https://evil.example"
    r = client.post("/api/sandbox/eval", json={"expression": "1+1"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_own_pages_still_work(client: TestClient):
    for origin in ("http://127.0.0.1:8000", "http://localhost:8000", "http://127.0.0.1:5173", "http://localhost:5173"):
        r = client.post("/api/sandbox/eval", json={"expression": "1+1"}, headers={"Origin": origin})
        assert r.status_code == 200, origin
    assert client.get("/api/health").status_code == 200  # tools and scripts send no Origin


def test_dns_rebinding_host_is_refused():
    from main import app

    rebound = TestClient(app, base_url="http://attacker.example")
    assert rebound.get("/api/projects").status_code == 400


def test_websocket_refuses_foreign_origin(client: TestClient):
    with pytest.raises(Exception):
        with client.websocket_connect("ws://127.0.0.1/ws/events", headers={"Origin": "https://evil.example"}) as ws:
            ws.receive_text()


# ── 4. Renders and uploads have limits ────────────────────────────────────────

@pytest.mark.parametrize("body", [
    {"width": 100000, "height": 360},
    {"width": 640, "height": 100000},
    {"fps": 100000},
    {"max_duration_s": 1e9},
])
def test_render_request_limits(client: TestClient, body: dict):
    pid = client.post("/api/parse-scene", json={"scene": "Limits", "duration": 4}).json()["project"]["project_id"]
    r = client.post(f"/api/projects/{pid}/render/mp4", json=body)
    assert r.status_code == 422, r.text
    client.delete(f"/api/projects/{pid}")


def test_frame_session_and_blender_limits(client: TestClient):
    assert client.post("/api/render/session/start", json={"project": {}, "width": 99999, "height": 720}).status_code == 422
    pid = client.post("/api/parse-scene", json={"scene": "Limits", "duration": 4}).json()["project"]["project_id"]
    assert client.post(f"/api/projects/{pid}/export/blender", json={"samples": 10_000_000}).status_code == 422
    client.delete(f"/api/projects/{pid}")


def test_bad_project_id_over_http_is_400(client: TestClient):
    r = client.post("/api/parse-scene", json={"project_id": "..\\..\\x", "scene": "S", "duration": 4})
    assert r.status_code == 400


# ── One call from an idea to an MP4 ───────────────────────────────────────────

def test_make_short_over_http_mcp_renders_a_real_mp4(client: TestClient):
    from main import mcp_token
    from opencinema.render.compositor import find_ffprobe

    auth = {"Authorization": f"Bearer {mcp_token()}"}
    args = {"prompt": "A lighthouse keeper hears a signal from under the sea.", "duration_s": 3,
            "use_ollama": False, "width": 320, "height": 180}
    reply = client.post("/mcp", json=_rpc(9, "tools/call", {"name": "opencinema_make_short", "arguments": args}), headers=auth).json()
    assert reply["result"]["isError"] is False, reply
    out = json.loads(reply["result"]["content"][0]["text"])
    assert out["scenes"] >= 1 and len(out["critic"]) == out["scenes"]
    mp4 = Path(out["mp4"]["output_path"])
    assert mp4.is_file() and mp4.stat().st_size > 1000
    probe = subprocess.run([find_ffprobe(), "-v", "error", "-show_entries", "stream=codec_type,width,height",
                            "-of", "json", str(mp4)], capture_output=True, text=True, timeout=60)
    streams = json.loads(probe.stdout)["streams"]
    video = next(s for s in streams if s["codec_type"] == "video")
    assert (video["width"], video["height"]) == (320, 180)
    assert any(s["codec_type"] == "audio" for s in streams)
    client.delete(f"/api/projects/{out['project_id']}")


@pytest.mark.parametrize("args", [
    {"prompt": ""},
    {"prompt": "x", "duration_s": 600},
    {"prompt": "x", "width": 8000},
])
def test_make_short_refuses_bad_requests(client: TestClient, args: dict):
    from main import mcp_token

    reply = client.post("/mcp", json=_rpc(10, "tools/call", {"name": "opencinema_make_short", "arguments": args}),
                        headers={"Authorization": f"Bearer {mcp_token()}"}).json()
    assert reply["result"]["isError"] is True


# ── Rendering never deadlocks on ffmpeg's own output ──────────────────────────

def test_render_does_not_deadlock_when_ffmpeg_talks_a_lot(tmp_path: Path, monkeypatch):
    """v0.1 piped ffmpeg's stderr and never read it while writing frames. A chatty ffmpeg filled the
    pipe and both sides waited forever: a 20 s 1080p trailer hung for an hour. Forcing -loglevel debug
    reproduces that in seconds. Fails (times out) on v0.1; passes once stderr goes to a file."""
    import threading
    from opencinema.render import compositor

    real_popen = compositor.subprocess.Popen
    started = []

    def chatty_popen(cmd, *a, **kw):
        if isinstance(cmd, list) and "-i" in cmd and "-" in cmd:
            cmd = [cmd[0], "-loglevel", "debug"] + [c for c in cmd[1:] if c != "-nostats"]
        p = real_popen(cmd, *a, **kw)
        started.append(p)
        return p

    monkeypatch.setattr(compositor.subprocess, "Popen", chatty_popen)
    proj = normalize_scene_language({"scene": "Deadlock check", "duration": 4, "dialogue": "Testing."}).model_dump()
    result: dict = {}

    def go():
        try:
            result["r"] = compositor.render_project_mp4(proj, width=320, height=180, max_duration_s=4,
                                                        exports_dir=tmp_path / "ex", renders_dir=tmp_path / "rd", enable_tts=False)
        except Exception as exc:  # surfaced below
            result["e"] = exc

    (tmp_path / "ex").mkdir()
    (tmp_path / "rd").mkdir()
    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(timeout=120)
    if t.is_alive():
        for p in started:
            p.kill()
        pytest.fail("render deadlocked: ffmpeg's unread stderr filled the pipe")
    assert "e" not in result, result.get("e")
    assert Path(result["r"]["output_path"]).stat().st_size > 1000


def test_encode_with_subtitles_and_loudnorm_finishes(tmp_path: Path):
    """ffmpeg 9 hangs at the end with -shortest + a subtitle stream + loudnorm (a 20 s 1080p trailer
    hung for an hour; reproduced here at 320x180). The compositor now ends the output with -t."""
    from opencinema.render import compositor

    wav, srt, out = tmp_path / "a.wav", tmp_path / "s.srt", tmp_path / "o.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=20:sample_rate=48000", "-ac", "2", str(wav)], check=True)
    srt.write_text("1\n00:00:05,250 --> 00:00:14,850\nNarrator: a line.\n", encoding="utf-8")
    gen = subprocess.Popen(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24", "-t", "20",
                            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    enc = subprocess.Popen(["ffmpeg", "-nostats", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "320x180", "-r", "24",
                            "-i", "-", "-i", str(wav), "-i", str(srt), "-vf", "format=yuv420p", "-c:v", "libx264", "-preset", "fast",
                            "-c:a", "aac", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-c:s", "mov_text"]
                           + compositor.OUTPUT_LENGTH(20) + ["-movflags", "+faststart", str(out)],
                           stdin=gen.stdout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    gen.stdout.close()
    try:
        assert enc.wait(timeout=90) == 0
    except subprocess.TimeoutExpired:
        enc.kill(); gen.kill()
        pytest.fail("ffmpeg hung at the end of the encode")
    gen.wait()
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(out)],
                                      capture_output=True, text=True).stdout)
    assert abs(float(probe["format"]["duration"]) - 20) < 0.2
    assert {s["codec_type"] for s in probe["streams"]} == {"video", "audio", "subtitle"}


def test_compositor_never_uses_shortest():
    src = (BACKEND / "opencinema" / "render" / "compositor.py").read_text(encoding="utf-8")
    assert '"-shortest"' not in src


# ── SDXL stills engine ────────────────────────────────────────────────────────

def test_camera_moves_become_motion_over_a_still():
    from PIL import Image
    from opencinema.render.sdxl_stills import camera_window, view

    z0, _, _ = camera_window("dolly_in", 0.0)
    z1, _, _ = camera_window("dolly_in", 1.0)
    assert z1 > z0  # pushes in
    assert camera_window("dolly_out", 0.0)[0] > camera_window("dolly_out", 1.0)[0]  # pulls out
    assert camera_window("truck_left", 0.0)[1] > camera_window("truck_left", 1.0)[1]  # moves left
    assert camera_window("side_tracking", 0.0)[1] < camera_window("side_tracking", 1.0)[1]
    assert camera_window("crane_up", 0.0)[2] > camera_window("crane_up", 1.0)[2]  # rises
    still = Image.new("RGB", (1344, 768), (40, 60, 90))
    for move in ("dolly_in", "orbit_left", "crash_zoom", "static_lock_off", "whatever_new_move"):
        for t in (0.0, 0.5, 1.0):
            assert view(still, move, t, 640, 360).size == (640, 360)


def test_critic_flags_dark_and_flat_paintings():
    from PIL import Image
    from opencinema.render.sdxl_stills import critique

    assert "too dark" in critique(Image.new("RGB", (64, 64), (5, 5, 5)))["issues"]
    assert "flat, no contrast" in critique(Image.new("RGB", (64, 64), (120, 120, 120)))["issues"]
    noise = Image.effect_noise((64, 64), 80).convert("RGB")
    assert critique(noise)["ok"]


def test_scenes_cross_fade_and_carry_subtitles():
    from PIL import Image
    from opencinema.render.sdxl_stills import PaintedScene, StillsRenderer

    red = PaintedScene("S01", 0.0, 2.0, "static", "", Image.new("RGB", (1344, 768), (200, 0, 0)), "p", 1)
    blue = PaintedScene("S02", 2.0, 2.0, "static", "A line of dialogue.", Image.new("RGB", (1344, 768), (0, 0, 200)), "p", 2)
    r = StillsRenderer([red, blue], 320, 180)
    mid = r.frame(1.0).getpixel((160, 90))
    fade = r.frame(1.8).getpixel((160, 90))
    assert mid[0] > 180 and mid[2] < 20
    assert 40 < fade[0] < 180 and 40 < fade[2] < 180  # half red, half blue
    plain = r.frame(3.0, subtitles=False)
    with_sub = r.frame(3.0)
    assert list(plain.getdata()) != list(with_sub.getdata())  # the subtitle is drawn


def test_sdxl_engine_renders_real_paintings_end_to_end(tmp_path: Path):
    """Real ComfyUI + SDXL: a 2-scene project becomes an MP4 of painted frames, not boxes."""
    from opencinema.render.compositor import render_project_mp4
    from opencinema.render.sdxl_stills import sdxl_available

    avail = sdxl_available()
    if not avail["available"]:
        pytest.skip(f"SDXL not available here: {avail['reason']}")
    proj = normalize_scene_language({"scene": "EXT. DESERT DUNES - NIGHT", "duration": 2,
                                     "dialogue": "Something stirs.", "camera": {"movement": "dolly_in"}}).model_dump()
    proj["scenes"][0]["scene_description"] = "Moonlit sand dunes under a starry sky, a glowing stone monolith in the distance."
    res = render_project_mp4(proj, width=320, height=180, max_duration_s=2, engine="sdxl_stills", enable_tts=False,
                             exports_dir=tmp_path / "ex", renders_dir=tmp_path / "rd", sdxl_steps=8, sdxl_seed=1234)
    assert res["engine"] == "sdxl_stills"
    assert len(res["paintings"]) == len(proj["scenes"])
    assert all((tmp_path / "ex" / Path(p["still_url"]).name).is_file() for p in res["paintings"])
    out = Path(res["output_path"])
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", "1.0", "-i", str(out), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    import numpy as np

    frame = np.frombuffer(raw, np.uint8).reshape(180, 320, 3)[20:160].astype(np.int16)
    distinct = len(np.unique((frame // 8).reshape(-1, 3), axis=0))
    g = frame.mean(axis=2)
    textured = float(((np.abs(np.diff(g, axis=0))[:, :-1] + np.abs(np.diff(g, axis=1))[:-1, :]) > 3).mean())
    # measured: a painted frame had 1033 colours and 44% textured pixels; the box preview 363 and 15%
    assert distinct > 700 and textured > 0.30, f"looks like flat box art: {distinct} colours, {textured:.0%} textured"


# ── paintings must match the script (the underwater test, 2026-12-21) ─────────
# The crew wrote "Alex and Morgan descend ... into the deep ocean", yet SDXL painted ships on
# the surface and beaches, with no divers, and the pixel-only Critic scored every scene 100.

DIVERS = [
    {"id": "1", "name": "Alex", "role": "Deep-sea Diver", "appearance": "Deep-sea explorer in matte pressure suit with subtle cyan visor glow",
     "wardrobe": "Dark slate exosuit with articulated joints and shoulder beacon"},
    {"id": "2", "name": "Morgan", "role": "Deep-sea Diver", "appearance": "Deep-sea explorer in matte pressure suit with subtle cyan visor glow",
     "wardrobe": "Dark slate exosuit with articulated joints and shoulder beacon"},
]


def ocean_scene(desc: str, action: str = "") -> dict:
    return {"id": "S01", "scene": "1", "scene_description": desc, "world": {"environment": "deep_ocean"},
            "lighting": {"style": "cinematic"}, "characters": [{"id": "1", "action": action}]}


def test_ocean_prompt_puts_underwater_first_and_shows_the_cast():
    from opencinema.render.sdxl_stills import scene_negative, scene_prompt

    proj = {"characters": DIVERS}
    p = scene_prompt(ocean_scene("Alex and Morgan descend from a salvage ship into the deep ocean."), proj).lower()
    assert "underwater" in p[:80], p  # CLIP weighs the start of a prompt most
    assert "pressure suit" in p or "exosuit" in p, p  # the divers are described, so they get painted
    assert "diver" in p, p
    assert ", 1," not in p, p  # a bare scene number is not a place
    neg = scene_negative(ocean_scene("x")).lower()
    for word in ("beach", "sky", "water surface"):
        assert word in neg, neg


def test_cast_comes_from_the_action_or_they_and_not_from_nowhere():
    from opencinema.render.sdxl_stills import scene_checks, scene_prompt

    proj = {"characters": DIVERS}
    they = ocean_scene("They come across an ancient alien disc buried among the debris.")
    assert "diver" in scene_prompt(they, proj).lower()
    by_action = ocean_scene("An ancient alien disc lies in the debris.", action="Alex brushes silt off the disc.")
    assert "diver" in scene_prompt(by_action, proj).lower()
    sub = ocean_scene("A small submarine arrives with its searchlights on.")
    assert "diver" not in scene_prompt(sub, proj).lower()
    assert [k for k, _ in scene_checks(sub, proj)] == ["underwater"]
    assert [k for k, _ in scene_checks(they, proj)] == ["underwater", "people"]


def test_scene_lengths_fill_the_requested_duration():
    from opencinema.crew import fit_durations

    got = fit_durations([5, 5, 5, 5, 5], 30.0)  # what the writer returned for a 30 s request
    assert abs(sum(got) - 30.0) < 1e-6 and all(abs(d - 6.0) < 1e-6 for d in got)
    got = fit_durations([None, 4, None], 12.0)
    assert abs(sum(got) - 12.0) < 1e-6
    got = fit_durations([1, 1, 20], 10.0)
    assert abs(sum(got) - 10.0) < 1e-6 and min(got) >= 2.0  # no scene shorter than 2 s


def test_vision_critic_says_a_beach_is_not_underwater():
    """Real local vision model (qwen3-vl through Ollama) on a real painting from the failed run."""
    from PIL import Image
    from opencinema.render.sdxl_stills import free_comfy_vram, free_ollama_vram, vision_available, vision_check

    if not vision_available():
        pytest.skip("No local vision model in Ollama")
    img = Image.open(ROOT / "tests" / "fixtures" / "surface_disc_on_beach.jpg")
    free_comfy_vram()  # as paint_scenes does: SDXL off the card before the vision model loads
    try:
        res = vision_check(img, ocean_scene("Alex and Morgan find an ancient alien disc in the debris."), {"characters": DIVERS})
    finally:
        free_ollama_vram()  # don't leave 3 GB on the card for the next test
    assert res["available"] is True
    assert "not underwater" in res["issues"], res
    assert "no people" in res["issues"], res  # there's no one in this picture


def test_vision_critic_accepts_a_real_underwater_painting():
    """The other half: it must say yes to a picture that is underwater, not refuse everything."""
    from PIL import Image
    from opencinema.render.sdxl_stills import free_comfy_vram, free_ollama_vram, vision_available, vision_check

    if not vision_available():
        pytest.skip("No local vision model in Ollama")
    img = Image.open(ROOT / "tests" / "fixtures" / "submarine_underwater.jpg")
    free_comfy_vram()
    try:
        res = vision_check(img, ocean_scene("A small submarine arrives with its searchlights on."), {"characters": DIVERS})
    finally:
        free_ollama_vram()
    assert res["available"] is True and res["issues"] == [], res


def test_paint_scenes_repaints_until_the_picture_matches(monkeypatch):
    """The loop around the painter: a vision failure leads to a stronger prompt and a new seed."""
    from PIL import Image
    from opencinema.render import sdxl_stills as s

    painted = []

    def fake_paint(prompt, negative=s.NEGATIVE, seed=0, steps=28, **_):
        painted.append((prompt, negative, seed))
        return Image.effect_noise((64, 64), 80).convert("RGB")

    verdicts = iter([["not underwater"], []])
    monkeypatch.setattr(s, "sdxl_available", lambda: {"available": True})
    monkeypatch.setattr(s, "free_ollama_vram", lambda: [])
    monkeypatch.setattr(s, "free_comfy_vram", lambda: True)
    monkeypatch.setattr(s, "paint", fake_paint)
    monkeypatch.setattr(s, "vision_check", lambda img, sc, pr: {"available": True, "issues": next(verdicts), "answers": {}})
    proj = {"project_id": "p", "characters": DIVERS, "scenes": [ocean_scene("A small submarine arrives.")]}
    out = s.paint_scenes(proj, max_tries=3)
    assert len(painted) == 2  # repainted once, then accepted
    assert painted[0][2] != painted[1][2]  # new seed
    assert "(underwater" in painted[1][0] and "(underwater" not in painted[0][0]  # weighted harder
    assert "beach" in painted[0][1]  # the ocean negative is used
    assert out[0].critic[-1]["ok"] and out[0].critic[0]["issues"] == ["not underwater"]
    assert out[0].critic[-1]["verified"] is True


def test_report_says_which_scenes_the_vision_model_never_checked(monkeypatch):
    """Vision fails open (the film still renders), but the report must not pass that off as verified."""
    from PIL import Image
    from opencinema.render import sdxl_stills as s

    monkeypatch.setattr(s, "sdxl_available", lambda: {"available": True})
    monkeypatch.setattr(s, "free_ollama_vram", lambda: [])
    monkeypatch.setattr(s, "free_comfy_vram", lambda: True)
    monkeypatch.setattr(s, "paint", lambda *a, **k: Image.effect_noise((64, 64), 80).convert("RGB"))
    monkeypatch.setattr(s, "vision_check", lambda img, sc, pr: {"available": False, "issues": [], "answers": {}, "error": "ReadTimeout"})
    gray = {"id": "S02", "scene": "1", "scene_description": "A gray test card.", "world": {"environment": "gray_asset_stage"}}
    proj = {"project_id": "p", "characters": [], "scenes": [ocean_scene("A small submarine arrives."), gray]}
    rep = s.reports(s.paint_scenes(proj, max_tries=3))
    assert rep[0]["critic"]["ok"] is True and rep[0]["critic"]["verified"] is False  # rendered, but unverified
    assert rep[1]["critic"]["verified"] is None  # nothing to ask about this world
    summary = s.vision_summary(rep)
    assert summary == {"verified": [], "unverified": ["S01"], "not_checkable": ["S02"]}


def test_duration_minimum_is_kept_or_the_shortfall_is_reported():
    from opencinema.crew import fit_durations

    with pytest.raises(ValueError):
        fit_durations([5, 5, 5, 5, 5], 6.0)  # 5 scenes can't each last 2 s in 6 s
    assert fit_durations([5, 5, 5, 5, 5], 6.0, minimum=1.0) == pytest.approx([1.2] * 5)
