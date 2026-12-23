"""GaitLoopTransition18 — typed cut-or-sweep evidence contract controls.

Synthetic controls plus the permitted actual fixture (the pinned reference payload,
read-only). Contract discipline: detection is structural, classification is evidence,
and nothing upgrades full-span separation — undetermined until independently proved.
"""
import json
from pathlib import Path

import pytest

from backend.opencinema.gait import keys_sha256, validate_payload, position_at
from backend.opencinema.gait_loop import analyze_loop_transition, frame_samples_inside, LOOP_TRANSITION_SCHEMA
from backend.opencinema.scene_clearance import evaluate_scene_clearance

ASSET = Path(__file__).parent.parent / "pilot" / "assets" / "pi-gait-v2-reference.json"
REFERENCE_JSON = ASSET.read_text(encoding="utf-8")


def make_payload(keys, duration=1.0):
    payload = {
        "schema_version": "opencinema/gait-reference/1",
        "source_take_sha256": "0" * 64,
        "units": "meters",
        "world_transform": "y-up-z-forward-right-handed/identity",
        "envelope_convention": "interval-union-conservative: test",
        "playback_convention": "piecewise-linear",
        "skeletal_playback": "unsupported-software-3d",
        "doorway_guard": {"width_m": 0.88, "height_m": 2.1, "exposure_z_m": 0.067, "guard_mm": 17},
        "reference_clearance": {"min_side_mm": 10.0, "side_at_s": 0.5, "min_headroom_mm": 20.0, "headroom_at_s": 0.5},
        "duration_s": duration, "key_count": len(keys), "keys": keys,
        "keys_sha256": keys_sha256(keys),
    }
    return payload


def wide_bbox(z0, z1):
    return [-0.3, 0.0, z0, 0.3, 1.8, z1]


# ---------- the permitted actual fixture ----------

def test_reference_closure_detected_and_typed():
    parsed = validate_payload(REFERENCE_JSON)
    result = analyze_loop_transition(parsed)
    assert result["schema_version"] == LOOP_TRANSITION_SCHEMA
    assert result["detected"] is True
    assert result["classification"] == "cut-consistent loop-closure encoding"
    sig = result["signature"]
    assert sig["transition_interval"] == [9.983334, 10.0]
    assert sig["displacement_m"] == pytest.approx(2.6, abs=0.01)
    assert sig["implied_speed_mps"] > 100.0
    assert sig["performed_speed_max_mps"] < 1.0
    # the exact coordinator-cited numbers
    assert sig["transition_ms"] == pytest.approx(16.666, abs=0.01)


def test_reference_extraction_evidence_cut_consistent():
    parsed = validate_payload(REFERENCE_JSON)
    evidence = analyze_loop_transition(parsed)["extraction_evidence"]
    assert evidence["midpoint_inside_final_bbox"] is False
    assert evidence["final_bbox_overlaps_loop_start_region"] is True
    assert "cut" in evidence["reading"]


def test_reference_frame_sampling_exact():
    parsed = validate_payload(REFERENCE_JSON)
    sampling = analyze_loop_transition(parsed)["frame_sampling"]["by_fps"]
    # unsampled at standard cinema/broadcast rates — the sweep never reaches the screen
    for fps in ("24", "25", "30", "50", "60"):
        assert sampling[fps]["inside_count"] == 0, fps
    # exactly one frame inside at 120fps — visible artifact at high frame rates
    assert sampling["120"]["inside_count"] == 1
    assert sampling["120"]["inside"][0]["t"] == pytest.approx(9.99167, abs=1e-4)


def test_medium_truth_interpolates_but_is_not_intent():
    parsed = validate_payload(REFERENCE_JSON)
    result = analyze_loop_transition(parsed)
    assert result["medium_truth"]["position_at_interpolates"] is True
    assert "not evidence of production intent" in result["medium_truth"]["reading"]
    # and empirically: the midpoint is mid-scene
    mid = position_at(parsed, 9.99)
    assert -0.5 < mid[2] < 0.5


# ---------- synthetic negative controls ----------

def test_natural_end_not_detected():
    keys = [
        {"t": 0.0, "pos": [0.0, 0.0, -1.0], "bbox": wide_bbox(-1.3, 0.2)},
        {"t": 0.5, "pos": [0.0, 0.0, 0.0], "bbox": wide_bbox(-1.3, 0.4)},
        {"t": 1.0, "pos": [0.0, 0.0, 0.4], "bbox": wide_bbox(0.0, 0.7)},
    ]
    result = analyze_loop_transition(make_payload(keys))
    assert result["detected"] is False


def test_fast_non_closure_final_interval_not_detected():
    """A fast final interval that does NOT return to the exact start position is not a
    loop closure — speed alone never triggers detection."""
    keys = [
        {"t": 0.0, "pos": [0.0, 0.0, -1.0], "bbox": wide_bbox(-1.3, 1.3)},
        {"t": 0.99, "pos": [0.0, 0.0, 1.0], "bbox": wide_bbox(-1.3, 1.3)},
        {"t": 1.0, "pos": [0.0, 0.0, -0.9], "bbox": wide_bbox(-1.3, 1.3)},
    ]
    result = analyze_loop_transition(make_payload(keys))
    assert result["detected"] is False
    # displacement is large (1.9m in 10ms) but final pos != initial pos


def test_performed_return_detected_but_extraction_differs():
    """A slow performed return to the exact start IS structurally a loop closure —
    detection is honest about the encoding — but an honest swept record puts the
    transition midpoint inside the final bbox, so extraction evidence reads ambiguous,
    NOT cut-consistent. The contract distinguishes encoding from extraction semantics."""
    keys = [
        {"t": 0.0, "pos": [0.0, 0.0, -1.0], "bbox": wide_bbox(-1.3, -0.7)},
        {"t": 0.5, "pos": [0.0, 0.0, 0.5], "bbox": wide_bbox(-1.3, 0.8)},
        {"t": 1.0, "pos": [0.0, 0.0, -1.0], "bbox": wide_bbox(-1.3, 0.8)},
    ]
    result = analyze_loop_transition(make_payload(keys))
    assert result["detected"] is True
    assert result["classification"] != "cut-consistent loop-closure encoding"
    assert result["extraction_evidence"]["midpoint_inside_final_bbox"] is True


def test_exact_boundary_frame_counts_as_boundary_not_inside():
    """Exact-arithmetic control: a frame landing exactly on the interval endpoint samples
    the key position, not the transition — it must not count as inside. Float arithmetic
    cannot be trusted with this; the implementation uses Fraction."""
    # interval (0.02, 0.04): at 50fps frame 1 is exactly t=0.02, frame 2 exactly t=0.04
    result = frame_samples_inside(0.02, 0.04, 50, 1.0)
    assert result["inside_count"] == 0
    boundary_frames = {b["frame"] for b in result["boundary"]}
    assert 1 in boundary_frames and 2 in boundary_frames
    # interval (0.021, 0.039): frame at 0.03 IS strictly inside
    result2 = frame_samples_inside(0.021, 0.039, 100, 1.0)
    assert result2["inside_count"] == 1
    assert result2["inside"][0]["frame"] == 3


def test_contract_never_upgrades_full_span():
    """The decisive composition control: even with cut-consistent classification, the
    scene-clearance composition is unchanged — full-span jambs remain
    undetermined-nonconservative-coverage. Evidence is not a verdict."""
    project = {
        "schema_version": "opencinema/v1", "project_id": "loop-fixture",
        "characters": [{"id": "pi", "name": "Pi", "base_position": [0, 0, -1.3]}],
        "objects": [
            {"id": "jamb_l", "name": "Jamb L", "geometry": "pillar", "position": [-0.62, 1.05, 0.0], "scale": [0.36, 2.1, 0.134]},
        ],
        "scenes": [{"id": "S01", "duration": 10.0, "fps": 25,
                    "world": {"environment": "gray_asset_stage"},
                    "camera": {"target": "pi", "move_id": "static_shot"},
                    "movements": {"pi": {"payload": REFERENCE_JSON, "reference_binding": None}}}],
    }
    result = evaluate_scene_clearance(REFERENCE_JSON, project, "S01", trusted=True)
    jamb = next(o for o in result["objects"] if o["object_id"] == "jamb_l")
    assert jamb["class"] == "undetermined-nonconservative-coverage"
    # the typed evidence rides along without changing composition
    assert result["loop_transition"]["detected"] is True
    assert result["loop_transition"]["classification"] == "cut-consistent loop-closure encoding"
    assert "evidence only" in result["loop_transition"]["consequence"]
    assert "undetermined until independently proved" in result["loop_transition"]["consequence"]


def test_scene_evidence_carries_block_even_when_undetected():
    keys = [
        {"t": 0.0, "pos": [0.0, 0.0, -1.0], "bbox": wide_bbox(-1.3, 1.3)},
        {"t": 1.0, "pos": [0.0, 0.0, 0.4], "bbox": wide_bbox(-1.3, 1.3)},
    ]
    payload = json.dumps(make_payload(keys))
    project = {
        "schema_version": "opencinema/v1", "project_id": "x",
        "characters": [{"id": "pi", "name": "Pi", "base_position": [0, 0, -1.0]}],
        "objects": [{"id": "far", "geometry": "box", "position": [5, 5, 5], "scale": [1, 1, 1]}],
        "scenes": [{"id": "S01", "duration": 1.0, "fps": 25, "camera": {"target": "pi"},
                    "movements": {"pi": {"payload": payload, "reference_binding": None}}}],
    }
    result = evaluate_scene_clearance(payload, project, "S01")
    assert result["loop_transition"]["detected"] is False
    assert result["loop_transition"]["schema_version"] == LOOP_TRANSITION_SCHEMA


def test_consequence_strings_carry_no_verdict_language():
    parsed = validate_payload(REFERENCE_JSON)
    result = analyze_loop_transition(parsed)
    consequence = result["consequence"]
    assert "not a cut verdict" in consequence
    assert "collision" in consequence and "clearance" in consequence  # named only as negations
    assert "not a cut verdict, sweep verdict, collision, clearance, or skeletal claim" in consequence
