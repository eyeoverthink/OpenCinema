"""IntegrateGait13 rev4 — regression checks for the native movement/gait adapter.

Covers: strict payload validation, trusted-pin binding verification (coordinated
re-signing and altered guard scope rejected), schema integration, exact native playback
positions, clearance report gating, and the doctrine that physical acceptance never
carries forward to an edited track. Negative controls are real attacks, not tautologies.
"""

import copy
import hashlib
import json
import math
import os
from pathlib import Path

import pytest

from backend.opencinema.gait import (
    TRUSTED_REFERENCES,
    clearance_report,
    envelope_at,
    keys_sha256,
    matches_trusted_reference,
    position_at,
    validate_payload,
    verify_gait_binding,
    GaitReferenceBinding,
)
from backend.opencinema.render.software_3d import render_frame_pil
from backend.opencinema.schema import normalize_scene_language

ASSET = Path(os.environ.get("PI_GAIT_REFERENCE", str(Path(__file__).parent.parent / "pilot" / "assets" / "pi-gait-v2-reference.json")))
assert ASSET.is_file(), "Pinned gait fixture missing; restore the tracked fixture or set PI_GAIT_REFERENCE."
assert hashlib.sha256(ASSET.read_bytes()).hexdigest() == "8bd6aeee928026d274a3ae1fdc4ba0222075a0621f5d6fbd87c09414b9f47942", "Pinned gait fixture bytes differ"
REFERENCE = json.loads(ASSET.read_text(encoding="utf-8"))
REFERENCE_JSON = ASSET.read_text(encoding="utf-8")
TAKE_SHA = REFERENCE["source_take_sha256"]
PIN = TRUSTED_REFERENCES["PiLanding07-r5"]

# The reference doorway: slab exposure |z| <= 0.067, half-width 0.44, height 2.1 (meters).
DOOR = {"half_width": 0.44, "height": 2.1, "exposure_z": 0.067, "guard_mm": 17}


def tiny_payload():
    """A minimal structurally valid two-key payload for validation tests."""
    keys = [
        {"t": 0.0, "pos": [0.0, 0.0, -0.5], "bbox": [-0.2, 0.0, -0.7, 0.2, 1.8, -0.3]},
        {"t": 1.0, "pos": [0.0, 0.0, 0.5], "bbox": [-0.2, 0.0, 0.3, 0.2, 1.8, 0.7]},
    ]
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
        "duration_s": 1.0,
        "key_count": 2,
        "keys": keys,
        "keys_sha256": keys_sha256(keys),
    }
    return json.dumps(payload)


def resigned_reference(mutate):
    """The coordinated re-signing attack: mutate the reference payload, then honestly
    recompute the integrity hash so structural validation passes — as a reviewer or a
    drifted pipeline would produce. Returns JSON that is internally consistent."""
    payload = copy.deepcopy(REFERENCE)
    mutate(payload)
    payload["keys_sha256"] = keys_sha256(payload["keys"])
    return json.dumps(payload)


def test_payload_validation_accepts_valid():
    parsed = validate_payload(REFERENCE_JSON)
    assert len(parsed["keys"]) == 889 and parsed["duration_s"] == 10.0
    validate_payload(tiny_payload())


def test_payload_rejects_alteration():
    # any single key edit without rehash breaks the integrity hash
    edited = copy.deepcopy(REFERENCE)
    edited["keys"][400]["pos"][2] += 0.001
    with pytest.raises(ValueError, match="integrity"):
        validate_payload(json.dumps(edited))
    # rounding beyond 6 decimals is itself an alteration signature
    edited = copy.deepcopy(REFERENCE)
    edited["keys"][400]["pos"][2] = 0.1234567
    with pytest.raises(ValueError):
        validate_payload(json.dumps(edited))


def test_payload_rejects_structural_defects():
    base = json.loads(tiny_payload())
    def corrupt(mutate, patch_integrity=True):
        p = copy.deepcopy(base)
        mutate(p)
        if patch_integrity:
            p["keys_sha256"] = keys_sha256(p["keys"])
        return json.dumps(p)
    with pytest.raises(ValueError):
        validate_payload(corrupt(lambda p: p.update(schema_version="bogus"), patch_integrity=False))
    with pytest.raises(ValueError):
        validate_payload(corrupt(lambda p: p.pop("skeletal_playback"), patch_integrity=False))
    with pytest.raises(ValueError):  # guard scope missing entirely
        validate_payload(corrupt(lambda p: p.pop("doorway_guard"), patch_integrity=False))
    with pytest.raises(ValueError):  # guard scope with arbitrary junk content
        validate_payload(corrupt(lambda p: p.update(doorway_guard={"anything": "goes"}), patch_integrity=False))
    with pytest.raises(ValueError):  # clearance record missing
        validate_payload(corrupt(lambda p: p.pop("reference_clearance"), patch_integrity=False))
    with pytest.raises(ValueError):  # non-monotonic
        validate_payload(corrupt(lambda p: p["keys"].__setitem__(1, {**p["keys"][1], "t": 0.0})))
    with pytest.raises(ValueError):  # inverted envelope
        validate_payload(corrupt(lambda p: p["keys"][0].update(bbox=[0.3, 0.0, -0.7, 0.2, 1.8, -0.3])))
    with pytest.raises(ValueError):  # envelope not containing anchor
        validate_payload(corrupt(lambda p: p["keys"][0].update(bbox=[0.3, 0.0, -0.7, 0.4, 1.8, -0.3])))
    with pytest.raises(ValueError):  # keys beyond duration
        validate_payload(corrupt(lambda p: p["keys"][-1].update(t=2.0)))


def test_binding_verification_exact_reference():
    binding = GaitReferenceBinding(actor_id="pi", scene_id="S01")
    verify_gait_binding(binding, REFERENCE_JSON, "pi", "S01")
    with pytest.raises(ValueError, match="actor or scene"):
        verify_gait_binding(binding, REFERENCE_JSON, "decoy", "S01")


def test_negative_control_coordinated_resigning_rejected():
    """The rev3-return attack: edit one key by a micron, honestly recompute the keys hash,
    present the result with a reference binding. Structural validation passes — but the
    trusted registry pin does not move, so the binding must reject it."""
    resigned = resigned_reference(lambda p: p["keys"][400]["pos"].__setitem__(2, round(p["keys"][400]["pos"][2] + 0.000001, 6)))
    validate_payload(resigned)  # structurally valid, honestly hashed — proves the attack reaches the binding
    binding = GaitReferenceBinding(actor_id="pi", scene_id="S01")
    with pytest.raises(ValueError, match="never carries"):
        verify_gait_binding(binding, resigned, "pi", "S01")
    # and the clearance report must refuse verified status for it
    assert clearance_report(resigned)["status"] == "unverified"


def test_negative_control_altered_guard_rejected():
    """Alter the doorway guard metadata to an arbitrary object; keep keys exactly intact.
    Structural validation now requires strict guard shape, and the binding requires exact
    scope equality with the trusted pin."""
    # arbitrary object — rejected at structural validation already
    altered = copy.deepcopy(REFERENCE)
    altered["doorway_guard"] = {"width_m": 999}
    with pytest.raises(ValueError, match="guard"):
        validate_payload(json.dumps(altered))
    # well-formed but widened guard — passes structure, fails the trusted pin
    altered = copy.deepcopy(REFERENCE)
    altered["doorway_guard"] = {"width_m": 1.2, "height_m": 2.1, "exposure_z_m": 0.067, "guard_mm": 17}
    resigned = json.dumps(altered)  # keys untouched — integrity hash still valid
    validate_payload(resigned)
    binding = GaitReferenceBinding(actor_id="pi", scene_id="S01")
    with pytest.raises(ValueError, match="guard scope altered"):
        verify_gait_binding(binding, resigned, "pi", "S01")
    assert clearance_report(resigned)["status"] == "unverified"


def test_negative_control_altered_clearance_record_rejected():
    """Inflate the clearance record to fake a better bound — keys and guard untouched."""
    altered = copy.deepcopy(REFERENCE)
    altered["reference_clearance"]["min_side_mm"] = 99.0
    binding = GaitReferenceBinding(actor_id="pi", scene_id="S01")
    with pytest.raises(ValueError, match="clearance record altered"):
        verify_gait_binding(binding, json.dumps(altered), "pi", "S01")
    assert clearance_report(json.dumps(altered))["status"] == "unverified"


def test_unknown_reference_structurally_impossible():
    """There is no way to name a reference outside the trusted registry."""
    with pytest.raises(Exception):
        GaitReferenceBinding(actor_id="pi", scene_id="S01", reference_id="PiLanding07-r4")
    with pytest.raises(Exception):
        GaitReferenceBinding(actor_id="pi", scene_id="S01", reference_id="attacker-controlled")


def test_binding_has_no_user_supplied_approval():
    """The binding carries no acceptance field and no hash fields — approval cannot be
    declared, only derived. Extra fields are forbidden."""
    with pytest.raises(Exception):
        GaitReferenceBinding(actor_id="pi", scene_id="S01", acceptance="PiLanding07-r5-verified")
    with pytest.raises(Exception):
        GaitReferenceBinding(actor_id="pi", scene_id="S01", reference_keys_sha256="0" * 64)


def test_clearance_report_gating():
    """The verified fixed-take continuous bound attaches only on exact trusted match."""
    report = clearance_report(REFERENCE_JSON)
    assert report["status"] == "verified"
    assert report["sampled_clearance"]["min_side_mm"] == 42.602
    assert report["continuous_side_lower_bound_mm"] == 39.663073
    assert report["continuous_headroom_bound"] == "not established"
    assert report["scene_clearance"].startswith("unverified")
    assert report["scope"] == "doorway-guard-fixed"
    # a structurally valid but unknown payload is honestly unverified
    report = clearance_report(tiny_payload())
    assert report["status"] == "unverified"
    assert "continuous_clearance" not in report


def test_playback_math_exactness():
    parsed = validate_payload(REFERENCE_JSON)
    # key-exact positions
    for key in (parsed["keys"][0], parsed["keys"][400], parsed["keys"][-1]):
        assert position_at(parsed, key["t"]) == pytest.approx(key["pos"], abs=1e-9)
    # mid-interval interpolation matches the piecewise-linear medium exactly
    a, b = parsed["keys"][400], parsed["keys"][401]
    mid_t = (a["t"] + b["t"]) / 2
    expected = [(pa + pb) / 2 for pa, pb in zip(a["pos"], b["pos"])]
    assert position_at(parsed, mid_t) == pytest.approx(expected, abs=1e-9)
    # envelope is stepwise and contains the instantaneous anchor everywhere probed
    for probe in (5.425, 6.0, 7.35):
        env = envelope_at(parsed, probe)
        pos = position_at(parsed, probe)
        assert all(env[i] - 1e-9 <= pos[i] <= env[i + 3] + 1e-9 for i in range(3))
    # canonical hash reproduces the extraction-side hash — cross-checked against the
    # independently pinned registry value, not against itself
    assert keys_sha256(parsed["keys"]) == PIN["keys_sha256"] == REFERENCE["keys_sha256"]
    assert matches_trusted_reference(parsed, "PiLanding07-r5")


@pytest.fixture
def movie():
    return {
        "schema_version": "opencinema/v1", "project_id": "gait-fixture",
        "characters": [{"id": "pi", "name": "Pi", "base_position": [0, 0, -1.3]}],
        "objects": [
            # the fixed reference doorway: two jambs at x=±0.44, exposed slab |z|<0.067
            {"id": "jamb_l", "name": "Jamb L", "geometry": "pillar", "position": [-0.62, 1.05, 0.0],
             "scale": [0.36, 2.1, 0.134]},
            {"id": "jamb_r", "name": "Jamb R", "geometry": "pillar", "position": [0.62, 1.05, 0.0],
             "scale": [0.36, 2.1, 0.134]},
        ],
        "scenes": [{"id": "S01", "duration": 10.0, "fps": 25,
                    "world": {"environment": "gray_asset_stage"},
                    "camera": {"target": "pi", "move_id": "static_shot"},
                    "movements": {"pi": {
                        "payload": REFERENCE_JSON,
                        "reference_binding": {"actor_id": "pi", "scene_id": "S01"}}}}],
    }


def test_schema_accepts_reference_gait(movie):
    project = normalize_scene_language(movie)
    assert "pi" in project.scenes[0].movements


def test_schema_accepts_unbound_movement_as_unverified(movie):
    """A valid payload without a binding is a legitimate unverified movement track."""
    unbound = copy.deepcopy(movie)
    unbound["scenes"][0]["movements"]["pi"] = {"payload": tiny_payload()}
    unbound["scenes"][0]["duration"] = 1.0
    project = normalize_scene_language(unbound)
    take = project.scenes[0].movements["pi"]
    assert take.reference_binding is None
    assert clearance_report(take.payload)["status"] == "unverified"


def test_schema_rejects_track_defects(movie):
    # unknown actor
    corrupt = copy.deepcopy(movie)
    corrupt["scenes"][0]["movements"] = {"decoy": corrupt["scenes"][0]["movements"]["pi"]}
    with pytest.raises(ValueError, match="no actor"):
        normalize_scene_language(corrupt)
    # duration mismatch — cutting the take is a temporal edit and must not carry acceptance
    corrupt = copy.deepcopy(movie)
    corrupt["scenes"][0]["duration"] = 9.5
    with pytest.raises(ValueError, match="source duration"):
        normalize_scene_language(corrupt)
    # binding scene mismatch
    corrupt = copy.deepcopy(movie)
    corrupt["scenes"][0]["movements"]["pi"]["reference_binding"]["scene_id"] = "S02"
    with pytest.raises(ValueError):
        normalize_scene_language(corrupt)


def test_schema_rejects_coordinated_resigning(movie):
    """The full attack at project level: retimed payload, honestly re-hashed, binding
    claiming the trusted reference. Rejected — acceptance never travels with an edit."""
    corrupt = copy.deepcopy(movie)
    payload = copy.deepcopy(REFERENCE)
    payload["keys"] = [{**k, "t": round(k["t"] * 0.98, 6)} for k in payload["keys"]]
    payload["keys_sha256"] = keys_sha256(payload["keys"])
    corrupt["scenes"][0]["movements"]["pi"]["payload"] = json.dumps(payload)
    with pytest.raises(ValueError, match="never carries"):
        normalize_scene_language(corrupt)


def test_native_render_positions_exact(movie):
    """Ground-truth entity positions in the native render match the reference trajectory."""
    exam = normalize_scene_language(movie).model_dump()
    parsed = validate_payload(REFERENCE_JSON)
    checked = 0
    for probe_t in (0.0, 3.5, 5.425, 7.35, 9.96):
        truth = {}
        render_frame_pil(exam, probe_t, 320, 180, ground_truth=truth)
        entity = next(item for item in truth["entities"] if item["id"] == "pi")
        expected = position_at(parsed, probe_t)
        for axis in range(3):
            assert abs(entity["position_m"][axis] - expected[axis]) < 1e-6, (
                f"axis {axis} at {probe_t}: {entity['position_m'][axis]} vs {expected[axis]}")
        checked += 1
    assert checked == 5


def test_static_character_unaffected(movie):
    """Without the movement track the same character stays at base position (no regression)."""
    plain = copy.deepcopy(movie)
    del plain["scenes"][0]["movements"]
    exam = normalize_scene_language(plain).model_dump()
    truth = {}
    render_frame_pil(exam, 5.0, 320, 180, ground_truth=truth)
    entity = next(item for item in truth["entities"] if item["id"] == "pi")
    assert abs(entity["position_m"][2] - (-1.3)) < 0.02  # base z, modulo breathing on y only
    assert abs(entity["position_m"][0] - 0.0) < 1e-6


def test_doorway_clearance_reproduces_reference(movie):
    """The exact reference clearance scope, reproduced on the native playback lattice:
    swept exposure window with interval-union envelopes; guard passes; values match."""
    exam = normalize_scene_language(movie).model_dump()
    parsed = validate_payload(REFERENCE_JSON)
    fps = exam["scenes"][0]["fps"]
    frames = round(exam["scenes"][0]["duration"] * fps)
    min_side, min_head = math.inf, math.inf
    exposed = 0
    for frame in range(frames + 1):
        t = frame / fps
        env = envelope_at(parsed, t)
        if env[2] <= DOOR["exposure_z"] and env[5] >= -DOOR["exposure_z"]:
            exposed += 1
            min_side = min(min_side, DOOR["half_width"] - env[3], DOOR["half_width"] + env[0])
            min_head = min(min_head, DOOR["height"] - env[4])
    assert exposed > 0
    ref = PIN["sampled_clearance"]
    # reproduction within one frame-lattice step of the extraction lattice (120 Hz keys vs 25 fps)
    assert abs(min_side * 1000 - ref["min_side_mm"]) < 1.0, f"side {min_side*1000} vs {ref['min_side_mm']}"
    assert abs(min_head * 1000 - ref["min_headroom_mm"]) < 1.0, f"head {min_head*1000} vs {ref['min_headroom_mm']}"
    # the fixed doorway guard passes with margin
    assert min_side * 1000 > DOOR["guard_mm"], "side clearance below the 17mm guard"
    assert min_head * 1000 > DOOR["guard_mm"], "headroom clearance below the 17mm guard"



def test_pin_report_cannot_mutate_registry():
    report=clearance_report(REFERENCE_JSON)
    report['doorway_guard']['width_m']=999
    report['sampled_clearance']['min_side_mm']=999
    parsed=validate_payload(REFERENCE_JSON); parsed['keys'][0]['pos'][2]=999
    again=clearance_report(REFERENCE_JSON)
    assert again['doorway_guard']['width_m']==0.88
    assert again['sampled_clearance']['min_side_mm']==42.602
    assert validate_payload(REFERENCE_JSON)['keys'][0]['pos'][2]!=999


def test_approval_looking_payload_fields_rejected():
    """Do not allow a naive downstream consumer to mistake injected approval fields for proof."""
    for field in ("verified", "acceptance", "status"):
        altered = copy.deepcopy(REFERENCE)
        altered[field] = "verified"
        with pytest.raises(ValueError, match="Unexpected gait payload fields"):
            validate_payload(json.dumps(altered))


def test_edited_envelope_description_cannot_inherit_reference():
    altered = copy.deepcopy(REFERENCE)
    altered["envelope_convention"] = "interval-union-conservative: fabricated 999 subdivisions"
    source = json.dumps(altered)
    validate_payload(source)  # usable only as an unverified general payload
    assert clearance_report(source)["status"] == "unverified"
    with pytest.raises(ValueError, match="Trusted gait record metadata differs"):
        verify_gait_binding(GaitReferenceBinding(actor_id="pi", scene_id="S01"), source, "pi", "S01")


def test_other_descriptive_metadata_is_pinned_and_formatting_is_not():
    formatted = json.dumps(REFERENCE, indent=4, sort_keys=True)
    assert clearance_report(formatted)["status"] == "verified"
    altered = copy.deepcopy(REFERENCE)
    altered["anchor_node"] = "different-node"
    assert clearance_report(json.dumps(altered))["status"] == "unverified"


def test_duplicate_fields_and_wrong_key_count_rejected():
    duplicate = REFERENCE_JSON.replace('"key_count":', '"key_count": 889, "key_count":', 1)
    assert duplicate != REFERENCE_JSON
    with pytest.raises(ValueError, match="Duplicate gait payload field"):
        validate_payload(duplicate)
    altered = copy.deepcopy(REFERENCE)
    altered["key_count"] = 888
    with pytest.raises(ValueError, match="key_count"):
        validate_payload(json.dumps(altered))
