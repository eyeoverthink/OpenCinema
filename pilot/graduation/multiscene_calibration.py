"""Reproducible multi-scene synthetic noise calibration for localized_replay.

Measures the dense-window noise floor of the native renderer plus libx264
pipeline across a three-scene composition with hard cuts and camera motion -
the shape exam content actually has, which single-scene fixtures do not
represent. Synthetic fixtures only: no examination material, no real student
content, no customer data. This harness measures noise; it does not grade,
score, or certify anything, and it is not part of the sealed examination.

The exact windowed statistic is imported from localized_replay - deliberately
not duplicated - so the calibration always measures what the verifier enforces.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT / "pilot/tools", ROOT / "backend", ROOT / "pilot/graduation"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from produce import render_project_mp4
from opencinema.schema import normalize_scene_language
from opencinema.render.software_3d import render_frame_pil
from localized_replay import (_windowed_max, LOCALIZED_PIXEL_ERROR_THRESHOLD,
                              LOCALIZED_WINDOW, LOCALIZED_WINDOW_BUDGET)

CALIBRATION_SCHEMA = "opencinema/multiscene-calibration/1"


def multiscene_fixture(moves=("static_shot", "pan_right", "dolly_in"), scene_seconds=1.0):
    """Three chained scenes with hard cuts and mixed camera motion. Synthetic only."""
    scenes = []
    for i, move in enumerate(moves):
        scenes.append({"id": f"S{i + 1:02d}", "duration": scene_seconds,
            "world": {"environment": "gray_asset_stage"},
            "camera": {"target": "product-a", "move_id": move},
            "screen_title": {"brand": "Test", "headline": "Box", "detail": "Fixture",
                             "action": "Inspect" if i == len(moves) - 1 else ""}})
    return normalize_scene_language({"schema_version": "opencinema/v1",
       "project_id": "multiscene-calibration-fixture",
       "title": "Multi-scene calibration fixture", "fps": 25,
       "characters": [{"id": "pi", "name": "Pi"}],
       "objects": [{"id": "product-a", "name": "Box", "geometry": "box",
                    "position": [1, 1, .2], "scale": [.4, .4, .4]}],
       "scenes": scenes}).model_dump(mode="json")


def measure(workdir, width=1280, height=720, fps=25, scene_seconds=1.0):
    """Render, decode and measure exact dense-window noise per frame. Returns the report."""
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    project = multiscene_fixture(scene_seconds=scene_seconds)
    frames_per_scene = int(round(scene_seconds * fps))
    frame_count = frames_per_scene * len(project["scenes"])
    started = time.time()
    render_project_mp4(project, width=width, height=height, enable_tts=False, ground_truth=True,
                       exports_dir=workdir, renders_dir=workdir / "work", out_filename="clean.mp4")
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(workdir / "clean.mp4"),
                                   "-map", "0:v:0", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(frame_count, height, width, 3)
    threshold = LOCALIZED_PIXEL_ERROR_THRESHOLD
    per_frame = []
    histogram = {}
    worst = 0
    worst_frames = []
    worst_global = 0
    for i in range(frame_count):
        expected = np.asarray(render_frame_pil(project, i / fps, width, height,
                                               show_hud=False, show_subtitles=False), dtype=np.uint8)
        diff = np.abs(frames[i].astype(np.int16) - expected.astype(np.int16)).mean(axis=2)
        mask = diff > threshold
        windowed = _windowed_max(mask, LOCALIZED_WINDOW)
        global_count = int(mask.sum())
        per_frame.append({"frame": i, "window_max": windowed, "global_count": global_count})
        histogram[windowed] = histogram.get(windowed, 0) + 1
        if windowed > worst:
            worst, worst_frames = windowed, [i]
        elif windowed == worst and windowed > 0:
            worst_frames.append(i)
        worst_global = max(worst_global, global_count)
    cuts = [frames_per_scene * k for k in range(1, len(project["scenes"]))]
    cut_window = {}
    for cut in cuts:
        for f in range(max(0, cut - 2), min(frame_count, cut + 3)):
            cut_window[str(f)] = per_frame[f]["window_max"]
    zero_density = histogram.get(0, 0)
    return {
        "schema": CALIBRATION_SCHEMA,
        "synthetic_only": True,
        "width": width, "height": height, "fps": fps,
        "scene_count": len(project["scenes"]), "frames": frame_count,
        "frames_per_scene": frames_per_scene, "cut_frames": cuts,
        "threshold": threshold, "window": LOCALIZED_WINDOW, "window_budget": LOCALIZED_WINDOW_BUDGET,
        "worst_window_max": worst, "worst_window_frames": worst_frames[:12],
        "worst_global_count": worst_global,
        "zero_density_frames": zero_density,
        "zero_density_fraction": round(zero_density / frame_count, 4),
        "histogram_window_max": {str(k): histogram[k] for k in sorted(histogram)},
        "cut_adjacent_window_max": cut_window,
        "keyframe_tail_isolated": worst_frames == [0],
        "budget_margin_over_noise": round(LOCALIZED_WINDOW_BUDGET / max(worst, 1), 2),
        "per_frame": per_frame,
        "measurement_seconds": round(time.time() - started, 1),
        "scope": ("synthetic-fixture noise calibration of the native renderer plus libx264 "
                  "pipeline for the optional localized_replay verifier; scenes share subject "
                  "arrangement so inter-frame prediction is easy and more violent content "
                  "variation is unmeasured; not examination material, not a certification, "
                  "not graduation evidence"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--scene-seconds", type=float, default=1.0)
    args = parser.parse_args()
    report = measure(args.out.parent / "multiscene-work", args.width, args.height,
                     scene_seconds=args.scene_seconds)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("frames", "worst_window_max", "zero_density_frames",
                                             "budget_margin_over_noise", "keyframe_tail_isolated")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
