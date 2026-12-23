"""A character with a face or pose sheet acts on top of an SDXL painting, following timed cues."""

import base64
import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from backend.opencinema.cues import STATES, cell_for, cypher_from_cues, sheet_from_states
from backend.opencinema.expression import cell_at
from backend.opencinema.render import compositor, sdxl_stills
from backend.opencinema.render.sdxl_stills import PaintedScene, StillsRenderer, cast_in_scene
from backend.opencinema.schema import normalize_scene_language

RED, GREEN = (250, 0, 0), (0, 250, 0)


def uri(img):
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


@pytest.fixture
def movie():
    atlas = Image.new("RGBA", (256, 256))
    draw = ImageDraw.Draw(atlas)
    for i in range(16):
        x, y = i % 4 * 64, i // 4 * 64
        draw.rectangle((x + 16, y + 2, x + 47, y + 63), fill=(GREEN if i == 4 else RED) + (255,))
    return normalize_scene_language({
        "schema_version": "opencinema/v1", "project_id": "acting-fixture", "total_duration_s": 4,
        "characters": [{"id": "pi", "name": "Pi", "role": "host", "base_position": [-1.0, 0, 0],
                        "expression_atlas": {"png": uri(atlas), "height_m": 1.8, "center_y_m": .9}},
                       {"id": "ann", "name": "Ann", "role": "baker"}],
        "scenes": [{"id": "S01", "start_s": 0, "duration": 2, "scene_description": "Pi and Ann stand in a bakery.",
                    "camera": {"move_id": "dolly_in"}, "expressions": {"pi": {"cypher": "A1:1000 B1:1000"}}},
                   {"id": "S02", "start_s": 2, "duration": 2, "scene_description": "An empty street.", "camera": {"move_id": "static_shot"}}],
    }).model_dump()


def painted(project):
    return [PaintedScene(s["id"], s["start_s"], s["duration"], s["camera"]["move_id"], "", Image.new("RGB", (1344, 768), (0, 0, 120)), "p", 1)
            for s in project["scenes"]]


def where(frame, color):
    ys, xs = np.nonzero((np.abs(np.asarray(frame, dtype=int) - color).sum(axis=2) < 40))
    return (xs.min(), ys.min(), xs.max(), ys.max()) if xs.size > 50 else None


def test_actor_follows_the_cues_on_the_painting(movie):
    r = StillsRenderer(painted(movie), 640, 360, movie)
    assert where(r.frame(.5), RED) and not where(r.frame(.5), GREEN)
    assert where(r.frame(1.2), GREEN) and not where(r.frame(1.2), RED)


def test_actor_is_only_in_scenes_that_have_them(movie):
    assert where(StillsRenderer(painted(movie), 640, 360, movie).frame(3), RED) is None


def test_actor_stands_on_the_ground_left_of_centre_and_in_proportion(movie):
    movie["scenes"][0]["camera"]["move_id"] = "static_shot"
    x0, y0, x1, y1 = where(StillsRenderer(painted(movie), 640, 360, movie).frame(0), RED)
    assert x1 < 320 and y1 > 325  # left of centre, feet at the bottom of the picture
    assert .55 < (y1 - y0) / 360 < .75


def test_actor_moves_with_the_camera_not_across_the_ground(movie):
    movie["scenes"][0]["expressions"]["pi"]["cypher"] = "A1:2000"
    r = StillsRenderer(painted(movie), 640, 360, movie)
    a, b = where(r.frame(0), RED), where(r.frame(1.4), RED)
    assert (b[2] - b[0]) > (a[2] - a[0]) * 1.08


def test_without_a_sheet_nothing_is_drawn(movie):
    movie["characters"][0]["expression_atlas"] = None
    movie["scenes"][0]["expressions"] = {}
    assert where(StillsRenderer(painted(movie), 640, 360, movie).frame(.5), RED) is None


def test_painter_is_not_asked_to_paint_an_actor_who_is_drawn(movie):
    assert [c["name"] for c in cast_in_scene(movie["scenes"][0], movie)] == ["Ann"]


def test_whole_film_renders_with_the_actor_in_it(movie, tmp_path, monkeypatch):
    monkeypatch.setattr(sdxl_stills, "paint_scenes", lambda project, **_: painted(project))
    monkeypatch.setattr(sdxl_stills, "reports", lambda scenes: [{"scene_id": s.scene_id} for s in scenes])
    out = compositor.render_project_mp4(movie, width=320, height=180, fps=12, engine="sdxl_stills", enable_tts=False,
                                        exports_dir=tmp_path / "ex", renders_dir=tmp_path / "rd")
    import subprocess
    def at(t):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", out["output_path"], "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.uint8).reshape(180, 320, 3).astype(int)
    first, second = at(.5), at(1.3)
    assert ((first[..., 0] - first[..., 1]) > 90).sum() > 800   # the red pose
    assert ((second[..., 1] - second[..., 0]) > 90).sum() > 800  # the green pose
    assert Path(out["output_path"]).is_file() and out["engine"] == "sdxl_stills"


FLOW = {"version": 1, "durationMs": 4000, "cues": [{"atMs": 0, "state": "hello"}, {"atMs": 500, "state": "speaking"}, {"atMs": 1500, "state": "idle"}]}


def test_flow_timing_file_becomes_cues():
    code = cypher_from_cues(FLOW)
    assert [cell_at(code, ms) for ms in (0, 499, 500, 1499, 1500, 3999)] == [cell_for(s) for s in ("hello", "hello", "speaking", "speaking", "idle", "idle")]


def test_tool_factory_spelling_is_the_same_file():
    other = {"version": 1, "durationMs": 4000, "cues": [{"ms": c["atMs"], "pose": c["state"], "flip": False} for c in FLOW["cues"]]}
    assert cypher_from_cues(other) == cypher_from_cues(FLOW)


def test_a_long_hold_is_split_because_one_cue_is_at_most_ten_seconds():
    code = cypher_from_cues({"version": 1, "durationMs": 25010, "cues": [{"atMs": 0, "state": "idle"}]})
    assert cell_at(code, 25009) == "A1" and sum(int(x.split(":")[1]) for x in code.split()) == 25010


@pytest.mark.parametrize("bad", [
    {}, {"version": 1, "durationMs": 100, "cues": []}, {"version": 1, "durationMs": 100, "cues": [{"atMs": 0, "state": "flying"}]},
    {"version": 1, "durationMs": 100, "cues": [{"atMs": 50, "state": "idle"}]},
    {"version": 1, "durationMs": 400, "cues": [{"atMs": 0, "state": "idle"}, {"atMs": 0, "state": "hello"}]},
    {"version": 1, "durationMs": 400, "cues": [{"atMs": 0, "state": "idle"}, {"atMs": 900, "state": "hello"}]},
    {"version": 1, "durationMs": "x", "cues": [{"atMs": 0, "state": "idle"}]},
    {"version": 1, "durationMs": 99999, "cues": [{"atMs": 0, "state": "idle"}]}])
def test_bad_timing_files_are_refused(bad):
    with pytest.raises(ValueError):
        cypher_from_cues(bad)


def test_nine_state_sheet_becomes_a_sixteen_cell_sheet():
    nine = Image.new("RGBA", (96, 96))
    draw = ImageDraw.Draw(nine)
    for i in range(9):
        draw.rectangle((i % 3 * 32 + 4, i // 3 * 32 + 4, i % 3 * 32 + 27, i // 3 * 32 + 27), fill=(i * 25, 10, 200, 255))
    sheet = sheet_from_states(nine)
    side = sheet.width // 4
    assert sheet.size == (128, 128) and len(STATES) == 9
    for i in range(16):
        assert sheet.getpixel((i % 4 * side + side // 2, i // 4 * side + side // 2)) == ((i if i < 9 else 0) * 25, 10, 200, 255)
