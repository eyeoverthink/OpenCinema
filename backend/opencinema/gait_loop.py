"""Loop-transition evidence for baked gait payloads — typed cut-or-sweep analysis.

GaitLoopTransition18. Determines and documents the safe semantics of a measured final
loop interval — in the authentic reference take, [9.983334, 10], where position resets
to the take start. Three bodies of truth are kept strictly separate:

  MEDIUM TRUTH      — position_at is piecewise-linear and defined for all t: the
                      transition mathematically interpolates backward through the scene.
                      This is encoding reality, not production intent.
  EXTRACTION EVIDENCE — the final key's recorded bbox covers the loop-START region,
                      consistent with wrap-aware extraction treating the transition as
                      a cut (loop restart), and inconsistent with the backward sweep
                      having been measured as performed content.
  FRAME SAMPLING    — what actually reaches the screen: the compositor renders frame i
                      at exactly i/fps. Whether any frame time falls strictly inside the
                      transition decides whether the sweep is visible at all. Computed
                      with exact fraction arithmetic — boundary alignment at 60fps is
                      sub-microsecond and floats are not trusted with it.

The contract is EVIDENCE, not a verdict: full-span separation remains undetermined
until independently proved, regardless of what this analysis types. Nothing here claims
a cut, a sweep verdict, collision, clearance, or skeletal motion.
"""
from __future__ import annotations

import math
from fractions import Fraction
from typing import Any

LOOP_TRANSITION_SCHEMA = "opencinema/loop-transition/1"
STANDARD_FPS = (24, 25, 30, 50, 60, 120)


def _dist(a, b) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def frame_samples_inside(t0: float, t1: float, fps: int, duration: float) -> dict[str, Any]:
    """Exact-arithmetic count of rendered frame times strictly inside (t0, t1), using the
    compositor's timing: frame i at exactly i/fps for i in range(ceil(duration*fps)).
    Boundary-inclusive endpoints count separately — a frame exactly at t0 or t1 samples
    the key positions, not the interpolated transition."""
    total = math.ceil(Fraction(str(duration)) * fps)
    inside = []
    boundary = []
    for i in range(total):
        t = Fraction(i, fps)
        t0f = Fraction(str(t0))
        t1f = Fraction(str(t1))
        if t0f < t < t1f:
            inside.append({"frame": i, "t": float(t)})
        elif t == t0f or t == t1f:
            boundary.append({"frame": i, "t": float(t), "at": "t0" if t == t0f else "t1"})
    return {"fps": fps, "total_frames": total, "inside_count": len(inside),
            "inside": inside[:4], "boundary": boundary[:4]}


def analyze_loop_transition(parsed: dict[str, Any]) -> dict[str, Any]:
    """Analyze the final key transition of a validated gait payload for exact loop-closure
    signature and type the evidence. Detection is structural: final key position
    baked-identical to the first key position (exact equality, no tolerance) and final key
    time at the payload duration. Speed and extraction consistency are evidence, not gates."""
    keys = parsed["keys"]
    duration = float(parsed["duration_s"])
    base = {"schema_version": LOOP_TRANSITION_SCHEMA,
            "consequence": "evidence only — full-span separation remains undetermined until independently proved; not a cut verdict, sweep verdict, collision, clearance, or skeletal claim"}
    if len(keys) < 2:
        return {**base, "detected": False, "reason": "fewer than two keys — no transition"}
    first, prev, last = keys[0], keys[-2], keys[-1]
    exact_pos = list(first["pos"]) == list(last["pos"])
    final_t_is_duration = abs(float(last["t"]) - duration) < 1e-9
    dt = float(last["t"]) - float(prev["t"])
    displacement = _dist(prev["pos"], last["pos"])
    speed = displacement / dt if dt > 0 else math.inf
    performed_speeds = []
    for i in range(len(keys) - 2):
        a, b = keys[i], keys[i + 1]
        span = float(b["t"]) - float(a["t"])
        if span > 0:
            performed_speeds.append(_dist(a["pos"], b["pos"]) / span)
    performed_max = max(performed_speeds) if performed_speeds else 0.0

    # detection is structural only: final key position baked-identical to the first key
    # and final key time at the payload duration. Speed and extraction consistency are
    # evidence, not gates — a performed return-to-start is a loop closure too, and its
    # extraction evidence will read differently.
    detected = exact_pos and final_t_is_duration and dt > 0
    signature = {
        "final_pos_equals_initial": exact_pos,
        "final_t_equals_duration": final_t_is_duration,
        "transition_interval": [round(float(prev["t"]), 6), round(float(last["t"]), 6)],
        "transition_ms": round(dt * 1000.0, 3),
        "displacement_m": round(displacement, 4),
        "implied_speed_mps": round(speed, 2),
        "performed_speed_max_mps": round(performed_max, 4),
    }
    if not detected:
        return {**base, "detected": False, "signature": signature,
                "reason": "no exact loop-closure signature — final interval is ordinary performed content for evidence purposes"}

    # extraction evidence: does the final key's recorded bbox cover the interpolated
    # transition midpoint? If not, extraction never measured the backward sweep — the
    # bbox is consistent with wrap-aware cut semantics (covering the loop restart).
    mid_t = (float(prev["t"]) + float(last["t"])) / 2.0
    from .gait import position_at
    mid_pos = position_at(parsed, mid_t)
    fb = last.get("bbox", [])
    mid_inside = len(fb) == 6 and all(fb[j] - 1e-9 <= mid_pos[j] <= fb[j + 3] + 1e-9 for j in range(3))
    first_bb = first.get("bbox", [])
    bbox_overlap_start = False
    if len(fb) == 6 and len(first_bb) == 6:
        bbox_overlap_start = all(fb[j] <= first_bb[j + 3] + 1e-9 and first_bb[j] <= fb[j + 3] + 1e-9 for j in range(3))
    extraction_evidence = {
        "transition_midpoint": [round(v, 4) for v in mid_pos],
        "midpoint_inside_final_bbox": mid_inside,
        "final_bbox_overlaps_loop_start_region": bbox_overlap_start,
        "reading": ("final key bbox does not cover the interpolated sweep and overlaps the loop-start "
                    "region — consistent with wrap-aware extraction treating the transition as a cut; "
                    "the backward sweep was never measured as performed content"
                    if not mid_inside and bbox_overlap_start else
                    "final key bbox is inconsistent with pure cut semantics — extraction reading ambiguous"),
    }

    sampling = {str(fps): frame_samples_inside(float(prev["t"]), float(last["t"]), fps, duration)
                for fps in STANDARD_FPS}
    sampled_any = any(v["inside_count"] for v in sampling.values())
    medium_truth = {
        "position_at_interpolates": True,
        "reading": ("piecewise-linear playback mathematically traverses the transition backward through "
                    "the scene — encoding reality, not evidence of production intent"),
        "sampled_at_standard_fps": sampled_any,
    }

    cut_consistent = (not mid_inside) and bbox_overlap_start
    classification = ("cut-consistent loop-closure encoding" if cut_consistent
                      else "loop-closure encoding with ambiguous extraction evidence")
    return {**base, "detected": True, "signature": signature,
            "extraction_evidence": extraction_evidence,
            "medium_truth": medium_truth,
            "frame_sampling": {"method": "exact fraction arithmetic — frame i at exactly i/fps",
                               "by_fps": sampling},
            "classification": classification,
            "limits": [
                "detection types the encoding, never the intent — a performed return to start is indistinguishable structurally",
                "frame sampling evidence depends on fps/scene-duration alignment; nonstandard rates are outside the standard set",
                "even where unsampled, the continuous medium contains the interpolation — physical continuity claims are outside this layer",
            ]}
