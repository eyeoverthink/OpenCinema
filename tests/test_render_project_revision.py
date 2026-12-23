"""Project revision receipts: exact saved snapshot, not asset or media authenticity."""
import copy
import io
import json
import shutil
import sqlite3

import pytest
from PIL import Image
from fastapi import HTTPException
from backend import main
from backend.opencinema.db import Database
from backend.opencinema.project_revision import project_sha256
from backend.opencinema.schema import normalize_scene_language
from backend.opencinema.render.compositor import (
    start_frame_session, save_session_frame, finish_frame_session,
)


def fixture_project():
    return normalize_scene_language({
        "schema_version": "opencinema/v1",
        "project_id": "companion-check",
        "title": "Initial",
        "fps": 25,
        "characters": [{"id": "pi", "name": "Pi"}],
        "scenes": [{"id": "S01", "duration": 1, "camera": {"target": "pi"}}],
    }).model_dump(mode="json")


def test_digest_key_order_and_revision():
    project = fixture_project()
    assert project_sha256(project) == project_sha256(json.loads(json.dumps(project, sort_keys=True)))
    edited = copy.deepcopy(project)
    edited["scenes"][0]["camera"]["target"] = "different"
    assert edited["project_id"] == project["project_id"]
    assert project_sha256(edited) != project_sha256(project)


def test_native_receipt_and_same_id_conflict(tmp_path, monkeypatch):
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg required")
    dbpath = tmp_path / "project.db"
    monkeypatch.setattr(main, "db", Database(dbpath))
    monkeypatch.setattr(main, "EXPORTS_DIR", tmp_path / "exports")
    monkeypatch.setattr(main, "RENDERS_DIR", tmp_path / "renders")
    project = fixture_project()
    main.db.save_project(project)
    pid = project["project_id"]
    digest = main.api_get_project(pid)["project_sha256"]
    req = main.RenderRequest(width=160, height=90, max_duration_s=.2,
                             enable_tts=False, expected_project_sha256=digest)
    result = main.api_render_mp4(pid, req)["render"]
    assert result["project_sha256"] == digest
    assert result["project_sha256_scope"] == "native-render-input-project"
    with sqlite3.connect(dbpath) as db:
        details = json.loads(db.execute("SELECT details_json FROM render_jobs").fetchone()[0])
    assert details["project_sha256"] == digest
    project["title"] = "Edited under same ID"
    main.db.save_project(project)
    assert main.api_get_project(pid)["project_sha256"] != digest
    with pytest.raises(HTTPException) as error:
        main.api_render_mp4(pid, req)
    assert error.value.status_code == 409
    with sqlite3.connect(dbpath) as db:
        assert db.execute("SELECT count(*) FROM render_jobs").fetchone()[0] == 1


def test_browser_receipt_disclaims_pixel_provenance(tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg required")
    project = fixture_project()
    exports = tmp_path / "exports"
    exports.mkdir()
    sess = start_frame_session(project, 160, 90, 25, exports, tmp_path / "renders")
    raw = io.BytesIO()
    Image.new("RGB", (160, 90), (60, 70, 80)).save(raw, format="PNG")
    for i in range(13):
        save_session_frame(sess["session_id"], i, raw.getvalue(), "png")
    result = finish_frame_session(sess["session_id"], enable_tts=False)
    assert result["project_sha256"] == sess["project_sha256"] == project_sha256(project)
    assert result["project_sha256_scope"] == "declared-browser-capture-project"


def test_concurrent_edit_keeps_exact_render_snapshot_receipt(tmp_path, monkeypatch):
    """A second writer changes the same ID mid-encode; native output must retain the old digest."""
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg required")
    from pydantic import ValidationError
    from test_gait_tracks import REFERENCE_JSON
    project = normalize_scene_language({
        "schema_version": "opencinema/v1", "project_id": "companion-gait-race", "fps": 25,
        "characters": [{"id": "pi", "name": "Pi", "base_position": [0, 0, -1.3]}],
        "scenes": [{"id": "S01", "duration": 10.0, "camera": {"target": "pi"},
                    "movements": {"pi": {"payload": REFERENCE_JSON,
                    "reference_binding": {"actor_id": "pi", "scene_id": "S01"}}}}],
    }).model_dump(mode="json")
    dbpath = tmp_path / "race.db"
    monkeypatch.setattr(main, "db", Database(dbpath))
    monkeypatch.setattr(main, "EXPORTS_DIR", tmp_path / "exports")
    monkeypatch.setattr(main, "RENDERS_DIR", tmp_path / "renders")
    main.db.save_project(project)
    pid = project["project_id"]
    before = main.api_get_project(pid)
    digest = before["project_sha256"]
    real_render = main.render_project_mp4
    def render_during_edit(snapshot, **kwargs):
        assert project_sha256(snapshot) == digest
        updated = copy.deepcopy(snapshot)
        updated["title"] = "Edited during encoding"
        main.db.save_project(updated)
        return real_render(snapshot, **kwargs)
    monkeypatch.setattr(main, "render_project_mp4", render_during_edit)
    req = {"expected_project_sha256": digest, "width": 160, "height": 90,
           "fps": 25, "max_duration_s": .12, "enable_tts": False}
    rendered = main.api_render_mp4(pid, main.RenderRequest(**req))["render"]
    assert rendered["project_sha256"] == digest
    assert rendered["project_sha256_scope"] == "native-render-input-project"
    assert rendered["size_bytes"] > 0
    # PiSceneClearance17 revised: scene evidence is measured per-track, trust-graded.
    # The default world evaluates the static monolith and honestly abstains on dynamic
    # objects — measurements never carry reference provenance without verification.
    scene_ev = rendered["movement_evidence"]["scene_clearance"]
    assert isinstance(scene_ev, dict) and "S01:pi" in scene_ev
    evaluation = scene_ev["S01:pi"]
    assert evaluation["schema_version"] == "opencinema/scene-clearance/2"
    assert evaluation["status"] in ("evaluated", "partial", "abstained")
    assert evaluation["units"] == "millimeters"
    if evaluation["status"] != "abstained":
        assert "distinct from the trusted fixed-take source proof" in evaluation["scope"]
    assert rendered["movement_evidence"]["skeletal_playback"] == "unsupported"
    assert main.api_get_project(pid)["project_sha256"] != digest
    with pytest.raises(HTTPException) as conflict:
        main.api_render_mp4(pid, main.RenderRequest(**req))
    assert conflict.value.status_code == 409
    with pytest.raises(ValidationError):
        main.RenderRequest(**{**req, "expected_project_sha256": "invalid"})
    with sqlite3.connect(dbpath) as db:
        rows = db.execute("SELECT details_json FROM render_jobs").fetchall()
    assert len(rows) == 1
    assert json.loads(rows[0][0])["project_sha256"] == digest
