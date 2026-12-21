"""Limits for work a request or an agent can start. Out-of-range values are refused, not clamped."""

from __future__ import annotations

MAX_WIDTH = 3840
MAX_HEIGHT = 2160
MAX_FPS = 60
MAX_DURATION_S = 300.0
MAX_BLENDER_SAMPLES = 4096
MAX_FRAME_BYTES = 20 * 1024 * 1024  # one uploaded browser frame


def check_render(width: int, height: int, max_duration_s: float | None = None, fps: int | None = None) -> dict:
    if not (16 <= width <= MAX_WIDTH and 16 <= height <= MAX_HEIGHT):
        raise ValueError(f"Render size must be between 16x16 and {MAX_WIDTH}x{MAX_HEIGHT}.")
    if fps is not None and not (1 <= fps <= MAX_FPS):
        raise ValueError(f"fps must be between 1 and {MAX_FPS}.")
    if max_duration_s is not None and not (0 < max_duration_s <= MAX_DURATION_S):
        raise ValueError(f"max_duration_s must be between 0 and {MAX_DURATION_S:g}.")
    out: dict = {"width": width, "height": height, "max_duration_s": max_duration_s}
    if fps is not None:
        out["fps"] = fps
    return out
