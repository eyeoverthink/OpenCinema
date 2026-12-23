"""Native Cypher reference importer: no source portrait or speech claims."""
import base64
import copy
import hashlib
import io
import json
from pathlib import Path

import pytest
from PIL import Image

from backend.opencinema.cypher_contract import IDS, LABELS, OPS, validate_source, timing_report
from backend.opencinema.cypher_import import append_cypher_scene
from backend.opencinema.render.software_3d import render_frame_pil
from backend.opencinema.schema import normalize_scene_language

ROOT = Path(__file__).resolve().parents[1]


def make_bundle():
    cells = {}
    for i, cell in enumerate(IDS):
        y, x = divmod(i, 4)
        cells[cell] = dict(id=cell, row=y, col=x, x=x*256, y=y*256, w=256, h=256,
                           label=LABELS[i], op=OPS[i], hotswapped=False)
    cues = []
    clock = 0
    for cell, duration in [("A1", 41), ("A1", 23), ("A3", 20), ("D2", 76)]:
        c = cells[cell]
        cues.append(dict(cellId=cell, startMs=clock, durationMs=duration,
                         cropRect=[c[k] for k in ("x", "y", "w", "h")], label=c["label"]))
        clock += duration
    code = " ".join(f"{c['cellId']}:{c['durationMs']}" for c in cues)
    return dict(schema_version="1.0-flipbook-cypher-project-bundle", tts_script="Example text, not audio.",
                filter_config={"paddingRatio": 0.1}, zero_vision_blueprint=None,
                cypher_sequence=dict(cypher=code, total_duration_ms=clock, step_count=len(cues), timeline=cues),
                sprite_manifest=dict(schema_version="1.0-flipbook-sprite-cypher",
                                     grid=dict(rows=4, cols=4, cell_size_px=256, atlas_width_px=1024, atlas_height_px=1024),
                                     active_cypher=code, cells=cells))


@pytest.fixture
def movie():
    atlas = (ROOT / "pilot/assets/pi-256.png").read_bytes()
    return dict(schema_version="opencinema/v1", project_id="native-test", fps=25, title="Native production",
                characters=[dict(id="pi", name="Pi", base_position=[0,0,0],
                                 expression_atlas=dict(png="data:image/png;base64,"+base64.b64encode(atlas).decode()))],
                objects=[dict(id="prop", name="Prop", position=[3,0,0])],
                scenes=[dict(id="S01", duration=1.0, world=dict(environment="gray_asset_stage"),
                             camera=dict(target="pi", move_id="static_shot"))])


def import_bundle(movie, bundle=None):
    return append_cypher_scene(movie, json.dumps(bundle if bundle is not None else make_bundle()), "pi")


def test_native_scene_appends_without_replacing_production(movie):
    copy_before = copy.deepcopy(movie)
    project, report = import_bundle(movie)
    assert movie == copy_before
    assert project.project_id != movie["project_id"]
    assert [scene.id for scene in project.scenes[:-1]] == ["S01"]
    scene = project.scenes[-1]
    assert scene.duration == .16 and scene.start_s == 1.0
    assert scene.voice_wav is None and scene.dialogue == ""
    bound = scene.expressions["pi"].reference_binding
    assert bound.source_atlas == bound.source_audio == "not-carried"
    assert bound.speech_alignment == "unverified"
    assert report["cue_count"] == 4
    assert report["off_grid_boundaries_ms"] == [41, 64, 84]
    assert report["unsampled_cue_indices"] == [1]
    assert normalize_scene_language(project.model_dump()).model_dump() == project.model_dump()


@pytest.mark.parametrize("defect", ["label", "operation", "hot_swap", "crop", "timeline", "totals", "bool", "merge", "active"])
def test_source_rejects_defects(movie, defect):
    b = make_bundle()
    m, s = b["sprite_manifest"], b["cypher_sequence"]
    if defect == "label":
        m["cells"]["A1"]["label"], m["cells"]["A4"]["label"] = m["cells"]["A4"]["label"], m["cells"]["A1"]["label"]
        for c in s["timeline"]:
            c["label"] = m["cells"][c["cellId"]]["label"]
    elif defect == "operation":
        m["cells"]["A3"]["op"] = "neutral"
    elif defect == "hot_swap":
        m["cells"]["A1"]["hotswapped"] = True
    elif defect == "crop":
        s["timeline"][0]["cropRect"][0] = 256
    elif defect == "timeline":
        s["timeline"][1]["startMs"] += 1
    elif defect == "totals":
        s["total_duration_ms"] += 1
    elif defect == "bool":
        m["cells"]["A1"]["row"] = False
    elif defect == "merge":
        s["timeline"][0]["durationMs"] += 23
        del s["timeline"][1]
    else:
        m["active_cypher"] += " A1:30"
    with pytest.raises(ValueError):
        import_bundle(movie, b)


def test_duplicate_source_keys_rejected():
    source = json.dumps(make_bundle())
    with pytest.raises(ValueError, match="Duplicate"):
        validate_source(source.replace('"tts_script":', '"tts_script": "other", "tts_script":', 1))


def test_valid_other_atlas_rejected(movie):
    other = (ROOT / "pilot/assets/muse-154.png").read_bytes()
    movie["characters"][0]["expression_atlas"]["png"] = "data:image/png;base64," + base64.b64encode(other).decode()
    with pytest.raises(ValueError, match="approved Pi"):
        import_bundle(movie)


@pytest.mark.parametrize("defect", ["recipe", "cue", "scene", "voice", "duration", "substitution", "resigned-map"])
def test_saved_bound_project_rejects_tamper(movie, defect):
    result, _ = import_bundle(movie)
    raw = result.model_dump()
    scene = raw["scenes"][-1]
    track = scene["expressions"]["pi"]
    binding = track["reference_binding"]
    if defect == "recipe":
        binding["source_json"] += " "
    elif defect == "cue":
        track["cypher"] = "A1:160"
    elif defect == "scene":
        scene["id"] = "copy"
    elif defect == "voice":
        scene["dialogue"] = "invented speech"
    elif defect == "duration":
        scene["duration"] = .2
    elif defect == "substitution":
        other = (ROOT / "pilot/assets/muse-154.png").read_bytes()
        raw["characters"][0]["expression_atlas"]["png"] = "data:image/png;base64," + base64.b64encode(other).decode()
        binding["reference_atlas_sha256"] = hashlib.sha256(other).hexdigest()
    else:
        b = json.loads(binding["source_json"])
        b["sprite_manifest"]["cells"]["A1"]["label"] = "Swapped"
        for c in b["cypher_sequence"]["timeline"]:
            if c["cellId"] == "A1":
                c["label"] = "Swapped"
        binding["source_json"] = json.dumps(b)
        binding["source_sha256"] = hashlib.sha256(binding["source_json"].encode()).hexdigest()
    with pytest.raises(ValueError):
        normalize_scene_language(raw)


def test_native_renderer_uses_imported_cells(movie):
    project, _ = import_bundle(movie)
    raw = project.model_dump()
    out = []
    for t in [1.0, 1.040, 1.041, 1.064, 1.083, 1.084]:
        truth = {}
        render_frame_pil(raw, t, 320, 180, ground_truth=truth)
        actor = next(c for c in truth["entities"] if c["id"] == "pi")
        out.append(actor["expression"])
        assert actor["visible_pixels"] > 0
    assert out == ["A1", "A1", "A1", "A3", "A3", "D2"]


def test_rational_grid_and_same_cell_boundary():
    parsed = validate_source(json.dumps(make_bundle()))
    assert len(parsed["cues"]) == 4
    assert timing_report(parsed, 25, 0)["unsampled_cue_indices"] == [1]
    assert timing_report(parsed, 25, 5)["off_grid_boundaries_ms"] == [0,41,64,84,160]
