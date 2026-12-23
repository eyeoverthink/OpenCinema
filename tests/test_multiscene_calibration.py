"""Multi-scene calibration harness reproduction tests. Synthetic fixtures only."""
import shutil
import sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pilot/tools"))
sys.path.insert(0, str(ROOT / "pilot/graduation"))

from multiscene_calibration import measure, multiscene_fixture, CALIBRATION_SCHEMA
from localized_replay import LOCALIZED_WINDOW_BUDGET

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg required")


def test_fixture_shape_three_scenes_hard_cuts():
    p = multiscene_fixture()
    assert len(p["scenes"]) == 3
    moves = {s["camera"]["move_id"] for s in p["scenes"]}
    assert len(moves) == 3, "scenes should vary camera motion"
    assert p["scenes"][-1]["screen_title"]["action"] == "Inspect"
    assert all(not s["screen_title"]["action"] for s in p["scenes"][:-1])


@pytest.fixture(scope="module")
def report720(tmp_path_factory):
    return measure(tmp_path_factory.mktemp("calib720"), 1280, 720)


def test_noise_floor_holds_budget_margin_720p(report720):
    """Full-scale reproduction: 75 frames, three scenes, hard cuts, mixed motion.
    Assertions are margin-based, not exact-value pinned: noise behavior may drift
    slightly across FFmpeg/libx264 versions, but the budget margin is the claim."""
    report = report720
    assert report["schema"] == CALIBRATION_SCHEMA
    assert report["frames"] == 75
    assert report["worst_window_max"] < LOCALIZED_WINDOW_BUDGET, (
        f"dense noise {report['worst_window_max']} reached budget {LOCALIZED_WINDOW_BUDGET}")
    assert report["budget_margin_over_noise"] >= 1.5
    assert report["zero_density_fraction"] >= 0.9, (
        f"only {report['zero_density_fraction']} zero-density frames - noise profile changed")


def test_cut_adjacent_frames_carry_no_dense_noise(report720):
    """Hard scene cuts do not materialize dense encode noise in this fixture class."""
    report = report720
    assert report["cut_frames"] == [25, 50]
    for frame, count in report["cut_adjacent_window_max"].items():
        assert count < LOCALIZED_WINDOW_BUDGET, f"frame {frame} dense noise {count} at cut boundary"


def test_report_carries_honest_scope(tmp_path):
    report = measure(tmp_path, 320, 180)
    assert report["synthetic_only"] is True
    assert "not examination material" in report["scope"]
    assert "not a certification" in report["scope"]
    assert "inter-frame prediction is easy" in report["scope"]
    assert report["worst_window_max"] < LOCALIZED_WINDOW_BUDGET


def test_small_scale_reproduction_fast(tmp_path):
    report = measure(tmp_path, 320, 180)
    assert report["frames"] == 75
    assert report["worst_window_max"] < LOCALIZED_WINDOW_BUDGET
    assert len(report["per_frame"]) == 75
    assert all(set(row) == {"frame", "window_max", "global_count"} for row in report["per_frame"])
