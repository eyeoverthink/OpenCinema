"""Optional localized-replay verifier battery. Synthetic fixtures only - no exam material."""
import shutil
import subprocess
import sys
from pathlib import Path
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pilot/tools"))
sys.path.insert(0, str(ROOT / "pilot/graduation"))

from produce import render_project_mp4
from opencinema.schema import normalize_scene_language
from localized_replay import (localized_replay, localized_frame_stats, SCHEMA,
                              LOCALIZED_WINDOW_BUDGET, LOCALIZED_PIXEL_ERROR_THRESHOLD)

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg required")


def fixture(move="static_shot", dur=0.5, pid="localized-fixture"):
    return normalize_scene_language({"schema_version": "opencinema/v1", "project_id": pid,
       "title": "Localized calibration fixture", "fps": 25, "characters": [{"id": "pi", "name": "Pi"}],
       "objects": [{"id": "product-a", "name": "Box", "geometry": "box", "position": [1, 1, .2], "scale": [.4, .4, .4]}],
       "scenes": [{"id": "S01", "duration": dur, "world": {"environment": "gray_asset_stage"},
       "camera": {"target": "product-a", "move_id": move},
       "screen_title": {"brand": "Test", "headline": "Box", "detail": "Fixture", "action": "Inspect"}}]}).model_dump(mode="json")


def render(project, tmp_path, w, h, name="clean.mp4"):
    n = int(project["scenes"][0]["duration"] * project["fps"])
    render_project_mp4(project, width=w, height=h, enable_tts=False, ground_truth=True,
                       exports_dir=tmp_path, renders_dir=tmp_path / "work", out_filename=name)
    return tmp_path / name, n


def decode(movie, w, h, n):
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(movie), "-map", "0:v:0",
                                   "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
    return np.frombuffer(raw, dtype=np.uint8).reshape(n, h, w, 3)


def reencode(frames, w, h, path):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
                    "-r", "25", "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)],
                   input=frames.tobytes(), check=True)


def paint(frames, x, y, size, blend=1.0, color=(255, 0, 255)):
    out = frames.copy()
    for i in range(len(out)):
        patch = out[i][y:y + size, x:x + size].astype(np.float32)
        target = np.array(color, dtype=np.float32)
        patch[:] = patch * (1 - blend) + target * blend
        out[i][y:y + size, x:x + size] = np.clip(patch, 0, 255).astype(np.uint8)
    return out


def tamper_movie(project, tmp_path, w, h, painter, name):
    movie, n = render(project, tmp_path, w, h)
    frames = decode(movie, w, h, n).copy()
    tainted = painter(frames)
    out = tmp_path / name
    reencode(tainted, w, h, out)
    return out, n


def test_clean_render_verifies_720p(tmp_path):
    p = fixture()
    movie, n = render(p, tmp_path, 1280, 720)
    result = localized_replay(p, movie, n, 1280, 720)
    assert result["status"] == "localized-replay-clean"
    assert result["frames_checked"] == n
    assert result["worst_window_max"] < LOCALIZED_WINDOW_BUDGET


def test_clean_reencode_verifies_false_reject_control(tmp_path):
    p = fixture()
    movie, n = render(p, tmp_path, 320, 180)
    frames = decode(movie, 320, 180, n).copy()
    recycled = tmp_path / "recycled.mp4"
    reencode(frames, 320, 180, recycled)
    result = localized_replay(p, recycled, n, 320, 180)
    assert result["status"] == "localized-replay-clean"


def test_8x8_center_solid_refused(tmp_path):
    p = fixture()
    movie, n = tamper_movie(p, tmp_path, 320, 180, lambda f: paint(f, 156, 86, 8), "t-center.mp4")
    result = localized_replay(p, movie, n, 320, 180)
    assert result["status"] == "localized-alteration-detected"
    assert result["first_failures"]


def test_8x8_corner_solid_refused(tmp_path):
    p = fixture()
    movie, n = tamper_movie(p, tmp_path, 320, 180, lambda f: paint(f, 2, 2, 8), "t-corner.mp4")
    assert localized_replay(p, movie, n, 320, 180)["status"] == "localized-alteration-detected"


def test_4x4_solid_floor_class_refused(tmp_path):
    p = fixture()
    movie, n = tamper_movie(p, tmp_path, 320, 180, lambda f: paint(f, 200, 120, 4), "t-4x4.mp4")
    assert localized_replay(p, movie, n, 320, 180)["status"] == "localized-alteration-detected"


def test_16x16_subtle40_refused(tmp_path):
    p = fixture()
    movie, n = tamper_movie(p, tmp_path, 320, 180, lambda f: paint(f, 100, 100, 16, blend=0.4), "t-subtle.mp4")
    assert localized_replay(p, movie, n, 320, 180)["status"] == "localized-alteration-detected"


def test_checkerboard_density_refused(tmp_path):
    def checker(frames):
        out = frames.copy()
        for i in range(len(out)):
            for yy in range(8):
                for xx in range(8):
                    if (xx + yy) % 2 == 0:
                        out[i][100 + yy, 100 + xx] = [255, 0, 255]
        return out
    p = fixture()
    movie, n = tamper_movie(p, tmp_path, 320, 180, checker, "t-checker.mp4")
    assert localized_replay(p, movie, n, 320, 180)["status"] == "localized-alteration-detected"


def test_subthreshold_25blend_boundary_documented(tmp_path):
    """A 25-percent blend attenuates below the pinned threshold after compression.
    This boundary is deliberate documented scope, test-enforced: if future hardening
    closes it, this test must flip consciously."""
    p = fixture()
    movie, n = tamper_movie(p, tmp_path, 320, 180, lambda f: paint(f, 156, 86, 8, blend=0.25), "t-weak.mp4")
    result = localized_replay(p, movie, n, 320, 180)
    assert result["status"] == "localized-replay-clean"
    assert "sub-threshold" in result["scope"]


def test_truncated_movie_refused(tmp_path):
    p = fixture()
    movie, n = render(p, tmp_path, 320, 180)
    with pytest.raises(ValueError, match="Decoded timeline ended"):
        localized_replay(p, movie, n + 3, 320, 180)


def test_receipt_version_scope_and_no_promotion(tmp_path):
    p = fixture()
    movie, n = render(p, tmp_path, 320, 180)
    result = localized_replay(p, movie, n, 320, 180)
    assert result["schema"] == SCHEMA == "opencinema/graduation-localized-replay/1"
    assert result["version"] == 1
    assert result["threshold"] == LOCALIZED_PIXEL_ERROR_THRESHOLD
    assert "libx264" in result["codec_calibration_scope"]
    for phrase in ("not renderer independence", "not", "graduation promotion",
                   "synthetic-fixture calibration"):
        assert phrase in result["scope"]
    assert "sparse" in result["scope"] and "thin-line" in result["scope"]


def test_sealed_controller_does_not_import_this_verifier():
    """The sealed graduation controller must remain independent of this optional module."""
    for name in ("exam.py", "frame_replay.py", "control.py"):
        text = (ROOT / "pilot/graduation" / name).read_text(encoding="utf-8")
        assert "localized_replay" not in text, f"sealed controller file {name} references the optional verifier"


def test_windowed_statistic_exact_dense_containment():
    """Any contiguous dense region is fully contained in some window: a 4x4 dense
    block scores its full 16 regardless of alignment - no grid straddle exists."""
    frame_a = np.zeros((32, 32, 3), dtype=np.uint8)
    frame_b = frame_a.copy()
    for ox, oy in ((0, 0), (3, 3), (5, 27), (27, 5)):
        probe = frame_b.copy()
        probe[oy:oy + 4, ox:ox + 4] = 255
        stats = localized_frame_stats(probe, frame_a)
        assert stats["window_max"] == 16, f"offset {ox},{oy} diluted to {stats['window_max']}"
