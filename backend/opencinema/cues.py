"""Timing files from the EyeOverThink Flow tools (Beat Maker, Pose Director, Lip Sync, Expression, Motion
Blender) and their nine-state sheets, turned into OpenCinema's expression cues and 4 by 4 sheets."""

from __future__ import annotations

from typing import Any

from PIL import Image

from .expression import CELLS, compile_cypher

STATES = ("idle", "thinking", "working", "waiting", "speaking", "done", "error", "walk", "hello")  # sheet order, row by row
LONGEST_CUE_MS = 10_000


def cell_for(state: str) -> str:
    if state not in STATES:
        raise ValueError(f"Unknown state {str(state)[:30]!r}. Use one of: {', '.join(STATES)}.")
    return CELLS[STATES.index(state)]


def cypher_from_cues(track: dict[str, Any]) -> str:
    """{"version":1,"durationMs":4000,"cues":[{"atMs":0,"state":"hello"},...]} becomes "A1:500 B1:...".
    The Tool Factory spells the same thing {"ms", "pose"}."""
    cues = track.get("cues") if isinstance(track, dict) else None
    end = track.get("durationMs") if isinstance(track, dict) else None
    if not isinstance(cues, list) or not cues or not all(isinstance(c, dict) for c in cues):
        raise ValueError("The timing file has no cues.")
    times = [c.get("atMs", c.get("ms")) for c in cues]
    if any(isinstance(t, bool) or not isinstance(t, (int, float)) for t in (end, *times)):
        raise ValueError("Cue times and the duration must be numbers of milliseconds.")
    times = [round(t) for t in times] + [round(end)]
    if times[0] != 0 or any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError("Cues must start at 0, be in order, and end before the duration.")
    tokens = []
    for cue, start, stop in zip(cues, times, times[1:]):
        cell, left = cell_for(cue.get("state", cue.get("pose"))), stop - start
        while left > LONGEST_CUE_MS:  # keep the last piece long enough to be a legal cue
            step = min(LONGEST_CUE_MS, left - 20)
            tokens.append(f"{cell}:{step}")
            left -= step
        tokens.append(f"{cell}:{left}")
    code = " ".join(tokens)
    compile_cypher(code)  # refuses cues that are too short and takes over a minute
    return code


def sheet_from_states(nine: Image.Image) -> Image.Image:
    """A 3 by 3 sheet of the nine states as the 4 by 4 sheet OpenCinema uses. Spare cells repeat idle."""
    if nine.width != nine.height or nine.width % 3:
        raise ValueError("Use a square 3 by 3 sheet.")
    side, rgba = nine.width // 3, nine.convert("RGBA")
    out = Image.new("RGBA", (side * 4, side * 4))
    for i in range(16):
        n = i if i < 9 else 0
        out.paste(rgba.crop((n % 3 * side, n // 3 * side, (n % 3 + 1) * side, (n // 3 + 1) * side)), (i % 4 * side, i // 4 * side))
    return out
