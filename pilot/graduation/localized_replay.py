"""Optional localized forged-pixel detection for a FUTURE graduation examination.

Versioned verifier, schema opencinema/graduation-localized-replay/1. This module
is not part of the sealed PiDirectorGraduation03 examination: nothing in the
sealed controller imports it, and passing or failing here carries no graduation
meaning. Constants are pinned from synthetic-fixture calibration of the native
libx264 pipeline (integrations/AtlasGraduationReplay18-evidence.json), not from
any real examination material.

Scope: renderer-consistency localized alteration detection only. Not renderer
independence, not authentication, not independent visual perception, not OCR,
not delivery proof, not graduation promotion. Alterations below the documented
amplitude/density floor, diffuse or sparse alterations, and content outside
the inspected frame region are not excluded.
"""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT / "pilot/tools", ROOT / "backend"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from product_plan import require
from opencinema.render.software_3d import render_frame_pil

SCHEMA = "opencinema/graduation-localized-replay/1"
LOCALIZED_REPLAY_VERSION = 1

# Pinned from exact windowed noise-floor measurement of the native libx264
# pipeline at 1280x720 (worst dense-window count 5 over threshold 45 across
# static, pan and dolly synthetic fixtures) against a measured detection floor
# of 16 for the smallest dense forgery class (4x4, full containment guaranteed
# because windows are evaluated at every offset, not on a fixed grid). Budget
# 12: false-positive margin 2.4x over measured noise, detection margin 1.33x
# under the measured floor. Not parameterizable: nothing legitimate weakens it.
LOCALIZED_PIXEL_ERROR_THRESHOLD = 45.0
LOCALIZED_WINDOW = 8
LOCALIZED_WINDOW_BUDGET = 12
SUPPORTED_CODEC_SCOPE = "libx264 yuv420p native pipeline"


def _windowed_max(mask: np.ndarray, ws: int) -> int:
    """Exact maximum count in any ws x ws window, all offsets, via summed-area table.

    Windows are evaluated at every position, so any contiguous dense region is
    fully contained in some window - unlike a fixed grid there is no alignment
    for an attacker to straddle.
    """
    h, w = mask.shape
    integ = np.pad(mask.astype(np.int32), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    sums = (integ[ws:h + 1, ws:w + 1] - integ[0:h - ws + 1, ws:w + 1]
            - integ[ws:h + 1, 0:w - ws + 1] + integ[0:h - ws + 1, 0:w - ws + 1])
    return int(sums.max())


def localized_frame_stats(actual: np.ndarray, expected: np.ndarray,
                          threshold: float = LOCALIZED_PIXEL_ERROR_THRESHOLD,
                          window: int = LOCALIZED_WINDOW) -> dict:
    """Dense-alteration statistics for one decoded frame vs its re-rendered expectation."""
    diff = np.abs(actual.astype(np.int16) - expected.astype(np.int16)).mean(axis=2)
    mask = diff > threshold
    return {"global_count": int(mask.sum()),
            "window_max": _windowed_max(mask, window),
            "mean_error": round(float(diff.mean()), 4)}


def localized_replay(project: dict, movie, frame_count: int, width: int = 1280,
                     height: int = 720, fps: int = 25) -> dict:
    """Verify every decoded frame for dense localized forged pixels.

    Re-renders the expectation with the same native renderer (consistency, not
    independence), computes exact dense-window statistics per frame and refuses
    the first frame whose dense-window maximum reaches the pinned budget. The
    movie container/codec are the caller's concern; the receipt names the
    compression scope the constants were calibrated against.
    """
    stride = width * height * 3
    proc = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-i", str(movie),
                             "-map", "0:v:0", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    worst_window = 0
    worst_global = 0
    worst_mean = 0.0
    checked = 0
    failures = []
    try:
        for i in range(frame_count):
            raw = proc.stdout.read(stride)
            require(len(raw) == stride, f"Decoded timeline ended at frame {i}")
            actual = np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 3)
            expected = np.asarray(render_frame_pil(project, i / fps, width, height,
                                                   show_hud=False, show_subtitles=False),
                                  dtype=np.uint8)
            stats = localized_frame_stats(actual, expected)
            checked += 1
            worst_window = max(worst_window, stats["window_max"])
            worst_global = max(worst_global, stats["global_count"])
            worst_mean = max(worst_mean, stats["mean_error"])
            if stats["window_max"] >= LOCALIZED_WINDOW_BUDGET and len(failures) < 20:
                failures.append({"frame": i, "window_max": stats["window_max"],
                                 "global_count": stats["global_count"]})
        require(proc.stdout.read(1) == b"" and proc.wait() == 0,
                "Extra decoded frames or FFmpeg failure")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stdout.close()
    passed = not failures
    return {
        "schema": SCHEMA,
        "version": LOCALIZED_REPLAY_VERSION,
        "status": "localized-replay-clean" if passed else "localized-alteration-detected",
        "frames_checked": checked,
        "worst_window_max": worst_window,
        "worst_global_count": worst_global,
        "worst_mean_error": round(worst_mean, 4),
        "threshold": LOCALIZED_PIXEL_ERROR_THRESHOLD,
        "window": LOCALIZED_WINDOW,
        "window_budget": LOCALIZED_WINDOW_BUDGET,
        "first_failures": failures,
        "codec_calibration_scope": SUPPORTED_CODEC_SCOPE,
        "scope": ("same-renderer dense localized alteration detection at the pinned "
                  "amplitude threshold and window budget; not renderer independence, "
                  "authentication, independent perception, OCR, delivery proof or "
                  "graduation promotion; sub-threshold, diffuse, sparse and thin-line "
                  "alterations below window density are not excluded; synthetic-fixture "
                  "calibration only, not validated on examination material"),
    }
