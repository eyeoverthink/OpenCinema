"""Regression checks for the native project, atlas mapping, and occlusion evidence."""

import base64
import copy
import io
from pathlib import Path

from PIL import Image, ImageDraw
import pytest

from backend.opencinema.expression import cell_at, compile_cypher
from backend.opencinema.render.software_3d import render_frame_pil
from backend.opencinema.schema import normalize_scene_language


@pytest.fixture
def movie():
    atlas = Image.new("RGBA", (64, 64))
    draw = ImageDraw.Draw(atlas)
    for index in range(16):
        x, y = index % 4 * 16, index // 4 * 16
        draw.rectangle((x + 1, y + 1, x + 14, y + 14), (index * 15, 130, 230, 255))
    buf = io.BytesIO()
    atlas.save(buf, format="PNG")
    return {
        "schema_version": "opencinema/v1", "project_id": "atlas-fixture",
        "characters": [{"id": "pi", "name": "Pi", "base_position": [0, 0, 0],
                        "expression_atlas": {"png": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()}}],
        "objects": [{"id": "screen", "name": "Screen", "position": [0, 1.56, -1], "scale": [3, 3, .2]}],
        "scenes": [{"id": "S01", "duration": .2, "world": {"environment": "gray_asset_stage"},
                    "camera": {"target": "pi", "move_id": "static_shot"},
                    "expressions": {"pi": {"cypher": "A1:40 A3:40 D2:120"}}}],
    }


def test_project_rejects_invalid_track(movie):
    for cypher in ("A5:40", "A1:10", "A1:200 B1:60"):
        corrupt = copy.deepcopy(movie)
        corrupt["scenes"][0]["expressions"]["pi"]["cypher"] = cypher
        with pytest.raises(ValueError):
            normalize_scene_language(corrupt)
    for actor in ("decoy", ""):
        corrupt = copy.deepcopy(movie)
        corrupt["scenes"][0]["expressions"] = {actor: {"cypher": "A1:40"}}
        with pytest.raises(ValueError):
            normalize_scene_language(corrupt)


def test_renderer_visibility_and_expression(movie):
    exam = normalize_scene_language(movie).model_dump()
    first, second, occluded = {}, {}, {}
    a = render_frame_pil(exam, .039, 320, 180, ground_truth=first)
    b = render_frame_pil(exam, .040, 320, 180, ground_truth=second)
    assert a.tobytes() != b.tobytes()
    actors = [next(entity for entity in frame["entities"] if entity["id"] == "pi") for frame in (first,second)]
    assert [actor["expression"] for actor in actors] == ["A1","A3"]
    assert actors[0]["bbox_px"] == actors[1]["bbox_px"] and actors[0]["visible_pixels"] > 500
    exam["objects"][0]["position"][2] = 1
    render_frame_pil(exam, .04, 320, 180, ground_truth=occluded)
    hidden = next(item for item in occluded["entities"] if item["id"] == "pi")
    assert hidden["visible_pixels"] == 0 and hidden["bbox_px"] is None


def test_inclusive_cue_boundaries():
    assert compile_cypher("a1:40 -> A3:40, D2:120")[0] == (40,80,200)
    assert [cell_at("A1:40 A3:40", ms) for ms in (0,39,40,79,80)] == ["A1","A1","A3","A3","A3"]
