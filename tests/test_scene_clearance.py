"""PiSceneClearance17 — coverage battery for scene-aware root-motion clearance evidence.

Revised after independent coordinator replay: includes the coordinator's two replayed
controls as permanent negative tests — (1) structural bbox+rehash does not establish a
conservative swept envelope, and untrusted/unproven records never imply contact
impossible; (2) exact face-touching AABBs are overlap, never separated. Trust grading,
containment enforcement, renderer-transform exactness and abstain classes covered.
"""
import copy
import json
import math
from pathlib import Path

import pytest

from backend.opencinema.gait import keys_sha256, validate_payload, envelope_at, position_at
from backend.opencinema.physics import simulate_world_at_time
from backend.opencinema.scene_clearance import (
    evaluate_scene_clearance, object_enclosure_aabb, box_separation_mm,
    interval_containment_failures,
)
from backend.opencinema.render.software_3d import _box_faces
from backend.opencinema.schema import normalize_scene_language

ASSET = Path(__file__).parent.parent / "pilot" / "assets" / "pi-gait-v2-reference.json"
REFERENCE_JSON = ASSET.read_text(encoding="utf-8")


def dishonest_tiny_payload():
    """The coordinator's replay control fixture: anchors z=-0.5→+0.5 over t=0→1, but the
    recorded interval bboxes do NOT cover the swept path. Structurally valid, rehashes
    clean — and nonconservative. Kept as a permanent negative control."""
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
        "duration_s": 1.0, "key_count": 2, "keys": keys,
        "keys_sha256": keys_sha256(keys),
    }
    return json.dumps(payload)


def honest_tiny_payload():
    """Same anchors, but the interval bbox conservatively covers the swept path."""
    keys = [
        {"t": 0.0, "pos": [0.0, 0.0, -0.5], "bbox": [-0.2, 0.0, -0.75, 0.2, 1.8, 0.75]},
        {"t": 1.0, "pos": [0.0, 0.0, 0.5], "bbox": [-0.2, 0.0, -0.75, 0.2, 1.8, 0.75]},
    ]
    payload = json.loads(dishonest_tiny_payload())
    payload["keys"] = keys
    payload["keys_sha256"] = keys_sha256(keys)
    return json.dumps(payload)


def touching_payload():
    """The coordinator's face-touching control: both key bboxes identical,
    [-.25,0,-1,.25,1.5,1]."""
    keys = [
        {"t": 0.0, "pos": [0.0, 0.5, 0.0], "bbox": [-0.25, 0.0, -1.0, 0.25, 1.5, 1.0]},
        {"t": 1.0, "pos": [0.0, 0.5, 0.0], "bbox": [-0.25, 0.0, -1.0, 0.25, 1.5, 1.0]},
    ]
    payload = json.loads(dishonest_tiny_payload())
    payload["keys"] = keys
    payload["keys_sha256"] = keys_sha256(keys)
    return json.dumps(payload)


def doorway_project(jamb_x=0.62, extra_objects=None, jamb_overrides=None):
    jambs = [
        {"id": "jamb_l", "name": "Jamb L", "geometry": "pillar", "position": [-jamb_x, 1.05, 0.0], "scale": [0.36, 2.1, 0.134]},
        {"id": "jamb_r", "name": "Jamb R", "geometry": "pillar", "position": [jamb_x, 1.05, 0.0], "scale": [0.36, 2.1, 0.134]},
    ]
    if jamb_overrides:
        for override in jamb_overrides:
            jambs[override["index"]].update(override["fields"])
    objects = jambs + (extra_objects or [])
    return {
        "schema_version": "opencinema/v1", "project_id": "clearance-fixture",
        "characters": [{"id": "pi", "name": "Pi", "base_position": [0, 0, -1.3]}],
        "objects": objects,
        "scenes": [{"id": "S01", "duration": 10.0, "fps": 25,
                    "world": {"environment": "gray_asset_stage"},
                    "camera": {"target": "pi", "move_id": "static_shot"},
                    "movements": {"pi": {"payload": REFERENCE_JSON,
                                         "reference_binding": {"actor_id": "pi", "scene_id": "S01"}}}}],
    }


def tiny_project(payload, obj):
    return {
        "schema_version": "opencinema/v1", "project_id": "tiny-fixture",
        "characters": [{"id": "pi", "name": "Pi", "base_position": [0, 0, -0.5]}],
        "objects": [obj],
        "scenes": [{"id": "S01", "duration": 1.0, "fps": 25,
                    "world": {"environment": "gray_asset_stage"},
                    "camera": {"target": "pi", "move_id": "static_shot"},
                    "movements": {"pi": {"payload": payload, "reference_binding": None}}}],
    }


# ---------- coordinator replay controls — permanent negative tests ----------

def test_coordinator_control_dishonest_record_never_separated():
    """Coordinator replay control 1: anchors cross z=0 through a box at the origin, but the
    recorded bboxes skip the sweep. Structural bbox+rehash must NOT establish a conservative
    envelope: no separated class, no contact-impossible implication — containment must bite."""
    box = {"id": "centerbox", "geometry": "box", "position": [0, 0, 0], "scale": [0.125, 0.125, 0.125]}
    result = evaluate_scene_clearance(dishonest_tiny_payload(), tiny_project(dishonest_tiny_payload(), box), "S01", trusted=True)
    findings = result["objects"]
    assert findings, "object must appear in results"
    cls = findings[0]["class"]
    assert cls != "separated"
    assert cls in ("undetermined-nonconservative-coverage", "envelope-overlap")
    text = json.dumps(result)
    assert "contact impossible" not in text or "NEVER implies contact impossible" in text
    assert result["containment"]["nonconservative_interval_count"] >= 1


def test_coordinator_control_face_touching_is_overlap():
    """Coordinator replay control 2: exact face-touching AABBs — object center [.375,.5,0],
    scale [.25,.25,.25] against env [-.25,0,-1,.25,1.5,1] — must be overlap/undetermined,
    never separated with -0.0mm."""
    obj = {"id": "toucher", "geometry": "box", "position": [0.375, 0.5, 0.0], "scale": [0.25, 0.25, 0.25]}
    result = evaluate_scene_clearance(touching_payload(), tiny_project(touching_payload(), obj), "S01", trusted=True)
    findings = result["objects"]
    assert findings[0]["class"] == "envelope-overlap"
    assert "undetermined" in findings[0]["meaning"]
    # and the raw measurement is not positive
    sep = box_separation_mm([-0.25, 0.0, -1.0, 0.25, 1.5, 1.0], object_enclosure_aabb(obj))
    assert sep <= 0.0


def test_zero_touch_never_positive_separation_class():
    """Any zero or negative-zero separation composes to overlap — mutation guard on the
    IEEE -0.0 edge that produced 'separated -0.0mm' in the replayed candidate."""
    eps = [0.0, -0.0]
    for value in eps:
        assert not (value > 0.0)
    obj = {"id": "exact", "geometry": "box", "position": [0.375, 0.5, 0.0], "scale": [0.25, 0.25, 0.25]}
    result = evaluate_scene_clearance(touching_payload(), tiny_project(touching_payload(), obj), "S01")
    assert all(o["class"] != "separated" for o in result["objects"])
    assert all(o["class"] != "indicated-separated-unproven" for o in result["objects"])


# ---------- trust grading ----------

def test_unproven_record_downgraded_even_when_disjoint():
    """An unproven record with honestly disjoint geometry yields indication only — the
    output must never imply contact impossible."""
    far = {"id": "farbox", "geometry": "box", "position": [5.0, 1.0, 5.0], "scale": [0.5, 0.5, 0.5]}
    result = evaluate_scene_clearance(honest_tiny_payload(), tiny_project(honest_tiny_payload(), far), "S01", trusted=False)
    entry = next(o for o in result["objects"] if o["object_id"] == "farbox")
    assert entry["class"] == "indicated-separated-unproven"
    assert entry["record_trust"] == "unproven-record"
    assert "NEVER implies contact impossible" in entry["meaning"]
    assert result["record_trust"] == "unproven-record"


def test_trusted_record_supports_separation_measurement():
    far = {"id": "farbox", "geometry": "box", "position": [5.0, 1.0, 5.0], "scale": [0.5, 0.5, 0.5]}
    proj = doorway_project(extra_objects=[far]); proj["scenes"][0]["duration"] = 9.5
    result = evaluate_scene_clearance(REFERENCE_JSON, proj, "S01", trusted=True)
    entry = next(o for o in result["objects"] if o["object_id"] == "farbox")
    assert entry["class"] == "separated"
    assert entry["record_trust"] == "trusted-reference"
    assert "extraction measurement" in entry["meaning"]
    assert entry["min_separation_mm"] > 0


def test_measurement_numbers_identical_across_trust_but_claims_differ():
    """Measurement is content; claims need provenance. Same record, same scene: identical
    numbers, different claim strength."""
    far = {"id": "farbox", "geometry": "box", "position": [5.0, 1.0, 5.0], "scale": [0.5, 0.5, 0.5]}
    proj = doorway_project(extra_objects=[far]); proj["scenes"][0]["duration"] = 9.5
    trusted_result = evaluate_scene_clearance(REFERENCE_JSON, proj, "S01", trusted=True)
    unproven_result = evaluate_scene_clearance(REFERENCE_JSON, proj, "S01", trusted=False)
    t_entry = next(o for o in trusted_result["objects"] if o["object_id"] == "farbox")
    u_entry = next(o for o in unproven_result["objects"] if o["object_id"] == "farbox")
    assert t_entry["min_separation_mm"] == u_entry["min_separation_mm"]
    assert t_entry["at_t"] == u_entry["at_t"]
    assert t_entry["class"] == "separated"
    assert u_entry["class"] == "indicated-separated-unproven"


# ---------- reference doorway with honest containment composition ----------

def test_reference_doorway_conservative_coverage_measured():
    """The authentic reference payload passes containment on every performed interval; the
    loop-closure artifact interval [9.983,10] fails honestly. Jambs therefore read
    undetermined-nonconservative-coverage with the conservative-coverage measurement carried
    as information — the honest full-span truth of the current record."""
    result = evaluate_scene_clearance(REFERENCE_JSON, doorway_project(), "S01", trusted=True)
    assert result["status"] == "evaluated"
    assert result["units"] == "millimeters"
    containment = result["containment"]
    assert containment["nonconservative_interval_count"] >= 1
    by_id = {o["object_id"]: o for o in result["objects"]}
    for oid in ("jamb_l", "jamb_r"):
        assert by_id[oid]["class"] == "undetermined-nonconservative-coverage"
        info = by_id[oid]["informational_separation_over_conservative_coverage_mm"]
        assert 35.0 < info < 60.0
        assert "NOT a scene-span separation claim" in by_id[oid]["informational_scope"]


def test_scene_shorter_than_closure_evaluates_clean():
    """A scene ending before the loop-closure artifact has full conservative coverage:
    trusted record supports measured separation."""
    project = doorway_project()
    project["scenes"][0]["duration"] = 9.5
    result = evaluate_scene_clearance(REFERENCE_JSON, project, "S01", trusted=True)
    assert result["containment"]["nonconservative_interval_count"] == 0
    by_id = {o["object_id"]: o for o in result["objects"]}
    for oid in ("jamb_l", "jamb_r"):
        assert by_id[oid]["class"] == "separated"
        assert 35.0 < by_id[oid]["min_separation_mm"] < 60.0


def test_narrowed_doorway_is_inconclusive_never_collision():
    result = evaluate_scene_clearance(REFERENCE_JSON, doorway_project(jamb_x=0.52), "S01", trusted=True)
    by_id = {o["object_id"]: o for o in result["objects"]}
    for oid in ("jamb_l", "jamb_r"):
        assert by_id[oid]["class"] == "envelope-overlap"
        assert "NOT a collision" in by_id[oid]["meaning"]
        assert "undetermined" in by_id[oid]["meaning"]
        assert by_id[oid]["overlap_interval_count"] > 0


def test_center_obstruction_is_inconclusive():
    project = doorway_project(jamb_overrides=[{"index": 1, "fields": {"position": [0.0, 1.05, 0.0]}}])
    result = evaluate_scene_clearance(REFERENCE_JSON, project, "S01", trusted=True)
    by_id = {o["object_id"]: o for o in result["objects"]}
    assert by_id["jamb_r"]["class"] == "envelope-overlap"


# ---------- renderer exactness and abstain classes (unchanged doctrine) ----------

def test_enclosure_matches_renderer_box_faces_exactly():
    cases = [
        {"position": [1.0, 2.0, -1.0], "scale": [0.5, 1.5, 0.3], "rotation": [0.3, -0.7, 0.0]},
        {"position": [0.0, 1.0, 0.0], "scale": [2.0, 0.5, 1.0], "rotation": [-1.1, 2.2, 0.0]},
        {"position": [-0.6, 0.8, 2.0], "scale": [0.36, 2.1, 0.134], "rotation": [0.0, 0.0, 0.0]},
    ]
    for case in cases:
        obj = {"id": "probe", "geometry": "pillar", **case}
        aabb = object_enclosure_aabb(obj)
        for face_verts, _n in _box_faces(case["position"], case["scale"], tuple(case["rotation"])):
            for vx, vy, vz in face_verts:
                assert aabb[0] - 1e-9 <= vx <= aabb[3] + 1e-9
                assert aabb[1] - 1e-9 <= vy <= aabb[4] + 1e-9
                assert aabb[2] - 1e-9 <= vz <= aabb[5] + 1e-9


def test_rotated_asymmetric_object_evaluated():
    oblique = {"id": "oblique", "name": "Oblique", "geometry": "box",
               "position": [1.5, 0.5, 0.8], "scale": [0.8, 1.0, 0.4], "rotation": [0.4, 0.9, 0.0]}
    result = evaluate_scene_clearance(REFERENCE_JSON, doorway_project(extra_objects=[oblique]), "S01", trusted=True)
    oblique_result = next(o for o in result["objects"] if o["object_id"] == "oblique")
    assert oblique_result["class"] in ("separated", "undetermined-nonconservative-coverage", "envelope-overlap")


def test_abstention_classes():
    dyn = {"id": "swinger", "geometry": "box", "position": [0, 1, 0], "scale": [1, 1, 1],
           "physics": {"dynamic": True}}
    result = evaluate_scene_clearance(REFERENCE_JSON, doorway_project(extra_objects=[dyn]), "S01", trusted=True)
    assert result["status"] == "partial"
    assert any(a["object_id"] == "swinger" and "dynamic" in a["reason"] for a in result["abstentions"])
    ring = {"id": "halo", "geometry": "ring", "position": [0, 2, 0], "scale": [1, 1, 1]}
    result = evaluate_scene_clearance(REFERENCE_JSON, doorway_project(extra_objects=[ring]), "S01", trusted=True)
    assert any(a["object_id"] == "halo" and "ring" in a["reason"] for a in result["abstentions"])
    zrot = {"id": "zrot", "geometry": "box", "position": [2, 1, 2], "scale": [1, 1, 1], "rotation": [0.0, 0.0, 0.5]}
    result = evaluate_scene_clearance(REFERENCE_JSON, doorway_project(extra_objects=[zrot]), "S01", trusted=True)
    assert any(a["object_id"] == "zrot" and "z-rotation" in a["reason"] for a in result["abstentions"])
    broken = {"id": "broken", "geometry": "box", "position": [2, 1, 2], "scale": [0, 1, 1]}
    result = evaluate_scene_clearance(REFERENCE_JSON, doorway_project(extra_objects=[broken]), "S01", trusted=True)
    assert any(a["object_id"] == "broken" for a in result["abstentions"])
    result = evaluate_scene_clearance(REFERENCE_JSON, doorway_project(), "S99", trusted=True)
    assert result["status"] == "abstained"


def test_sphere_literal_is_measured_as_rendered_box():
    ball = {"id": "ball", "geometry": "sphere", "position": [0.45, 1.0, 0.0], "scale": [0.3, 0.3, 0.3]}
    aabb = object_enclosure_aabb({**ball})
    verts = _box_faces(ball["position"], ball["scale"], (0.0, 0.0, 0.0))[0][0]
    for vx, vy, vz in verts:
        assert aabb[0] - 1e-9 <= vx <= aabb[3] + 1e-9


def test_monolith_seam_enclosed():
    mono = {"id": "mono", "geometry": "monolith", "position": [0, 1.0, 0], "scale": [1.0, 2.0, 0.5]}
    aabb = object_enclosure_aabb(mono)
    assert aabb[5] >= 0.5 * 0.52 + 0.03 - 1e-9
    plain = {"id": "plain", "geometry": "box", "position": [0, 1.0, 0], "scale": [1.0, 2.0, 0.5]}
    aabb_plain = object_enclosure_aabb(plain)
    assert aabb_plain[5] == pytest.approx(0.25, abs=1e-9)


def test_containment_check_catches_endpoint_escape():
    """Direct containment unit control: a record whose bbox misses the interval-end anchor
    must fail; an honest swept record must pass."""
    dishonest = validate_payload(dishonest_tiny_payload())
    failures = interval_containment_failures(dishonest, 1.0)
    assert failures, "dishonest record must fail containment"
    honest = validate_payload(honest_tiny_payload())
    assert interval_containment_failures(honest, 1.0) == []


def test_edit_invalidation_scope():
    movie = doorway_project()
    payload = json.loads(REFERENCE_JSON)
    payload["keys"] = [{**k, "t": round(k["t"] * 0.98, 6)} for k in payload["keys"]]
    payload["keys_sha256"] = keys_sha256(payload["keys"])
    corrupt = copy.deepcopy(movie)
    corrupt["scenes"][0]["movements"]["pi"]["payload"] = json.dumps(payload)
    with pytest.raises(ValueError, match="never carries"):
        normalize_scene_language(corrupt)
    result = evaluate_scene_clearance(honest_tiny_payload(), tiny_project(honest_tiny_payload(), {"id": "x", "geometry": "box", "position": [5, 5, 5], "scale": [1, 1, 1]}), "S01")
    assert result["record_trust"] == "unproven-record"


def test_units_and_distinction_explicit():
    result = evaluate_scene_clearance(REFERENCE_JSON, doorway_project(), "S01", trusted=True)
    assert result["units"] == "millimeters"
    assert "distinct from the trusted fixed-take source proof" in result["scope"]
    assert "no skeleton" in result["scope"]


# Coordinator replay on published PiConvergence18: renderer state is the trust boundary.
def test_direct_trusted_flag_cannot_promote_synthetic_payload():
    far = {"id": "farbox", "geometry": "box", "position": [5.0, 1.0, 5.0], "scale": [0.5, 0.5, 0.5]}
    r = evaluate_scene_clearance(honest_tiny_payload(), tiny_project(honest_tiny_payload(), far), "S01", trusted=True)
    assert r["record_trust"] == "unproven-record"
    assert r["objects"][0]["class"] == "indicated-separated-unproven"


def test_nondynamic_bobbing_must_abstain_even_with_authentic_reference():
    parsed = validate_payload(REFERENCE_JSON)
    t = .3
    b = envelope_at(parsed, t)
    low = min(k["bbox"][1] for k in parsed["keys"] if k["t"] <= .5)
    obj = {"id": "bobbing", "geometry": "box", "position": [(b[0]+b[3])/2, low-.06, (b[2]+b[5])/2],
           "scale": [.1,.1,.1], "rotation": [0,0,0],
           "physics": {"dynamic": False, "bob_amplitude": .1, "bob_freq": math.pi/(2*t)}}
    world = {"environment": "gray_asset_stage", "fluid_density": 0}
    project = {"scenes": [{"id": "S01", "duration": .5, "world": world}], "objects": [obj]}
    state = simulate_world_at_time([obj], [], world, t)["objects"]["bobbing"]
    assert box_separation_mm(b, object_enclosure_aabb({**obj, **state})) < 0
    r = evaluate_scene_clearance(REFERENCE_JSON, project, "S01", trusted=True)
    assert r["status"] == "abstained" and not r["objects"]
    assert "bobbing" in r["abstentions"][0]["reason"]


def test_underwater_default_bobbing_is_not_static_in_raw_renderer_contract():
    obj = {"id": "ocean", "geometry": "box", "position": [5., 1., 5.], "scale": [.5,.5,.5], "physics": {"dynamic": False}}
    p = tiny_project(honest_tiny_payload(), obj)
    p["scenes"][0]["world"] = {"environment": "deep_ocean"}
    r = evaluate_scene_clearance(honest_tiny_payload(), p, "S01")
    assert r["status"] == "abstained" and "bobbing" in r["abstentions"][0]["reason"]
    # Explicitly disabled bobbing remains static, even in an underwater scene.
    obj["physics"]["bob_amplitude"] = 0
    assert evaluate_scene_clearance(honest_tiny_payload(), p, "S01")["objects"][0]["class"] == "indicated-separated-unproven"


def test_renderer_rounding_turns_positive_raw_gap_into_face_touch():
    obj = {"id": "rounded", "geometry": "box", "position": [.37501,.5,0], "scale": [.25,.25,.25]}
    p = tiny_project(touching_payload(), obj)
    envelope = validate_payload(touching_payload())["keys"][0]["bbox"]
    assert box_separation_mm(envelope, object_enclosure_aabb(obj)) > 0
    state = simulate_world_at_time([obj], [], p["scenes"][0]["world"], 0)["objects"]["rounded"]
    assert box_separation_mm(envelope, object_enclosure_aabb({**obj, **state})) == 0
    assert evaluate_scene_clearance(touching_payload(), p, "S01")["objects"][0]["class"] == "envelope-overlap"


def test_duplicate_renderer_object_ids_abstain():
    obj = {"id": "duplicate", "geometry": "box", "position": [5.,1.,5.], "scale": [.5,.5,.5]}
    p = tiny_project(honest_tiny_payload(), obj)
    p["objects"].append({**obj, "position": [0.,1.,0.]})
    r = evaluate_scene_clearance(honest_tiny_payload(), p, "S01")
    assert r["status"] == "abstained" and len(r["abstentions"]) == 2


# ---------- clip-boundary renderer-state correction — independent replay r5/r6 controls ----------
# Independent replay falsification (PiSceneClearance17 r5 follow-up): software_3d active-scene
# selection defaults a missing scene duration to 10 seconds, so a durationless scene plays its
# movement over [start, start+10). The verifier defaulted the same span to ZERO — measuring only
# the first key interval and reporting trusted `separated` over content the native renderer never
# stops playing. Reproduced with the authentic reference: object on the actor's t=5 path read
# `separated` 330.723mm while the rendered frame at gt=5 intersects it. These controls pin the
# corrected binding; overlap remains UNDETERMINED, never a collision finding.

def _midpath_object():
    """Object straddling the authentic reference path at t=5.0, clear of the t=0 dwell."""
    p5 = position_at(validate_payload(REFERENCE_JSON), 5.0)
    return {"id": "midpath", "geometry": "box", "position": [round(p5[0], 4), 0.9, round(p5[2], 4)],
            "scale": [1.0, 1.8, 0.6], "rotation": [0, 0, 0],
            "physics": {"dynamic": False, "bob_amplitude": 0}}


def _durationless_project(obj):
    return {
        "schema_version": "opencinema/v1", "project_id": "durationless-fixture",
        "characters": [{"id": "pi", "name": "Pi", "base_position": [0, 0, -0.5]}],
        "objects": [obj],
        "scenes": [{"id": "S01", "fps": 25,
                    "world": {"environment": "gray_asset_stage"},
                    "camera": {"target": "pi", "move_id": "static_shot"},
                    "movements": {"pi": {"payload": REFERENCE_JSON, "reference_binding": None}}}],
    }


def test_durationless_scene_span_matches_renderer_ten_second_default():
    """Negative regression control for the independent-replay falsification: the durationless
    scene renders the full 10s reference take, so the object on the t=5 path MUST read
    envelope-overlap — never `separated`, and overlap remains undetermined, not collision."""
    p = _durationless_project(_midpath_object())
    assert "duration" not in p["scenes"][0]
    r = evaluate_scene_clearance(REFERENCE_JSON, p, "S01", trusted=True)
    classes = [o["class"] for o in r["objects"]]
    assert classes == ["envelope-overlap"], f"renderer-state mismatch survived: {classes}"
    assert "NOT a collision finding" in r["objects"][0]["meaning"]


def test_durationless_scene_is_exactly_equivalent_to_explicit_ten_seconds():
    """The renderer default binding is exact: a durationless scene must evaluate identically
    to the same scene with duration 10.0 — object placement, classes and measurements alike."""
    obj = _midpath_object()
    a = evaluate_scene_clearance(REFERENCE_JSON, _durationless_project(obj), "S01", trusted=True)
    p10 = _durationless_project(obj)
    p10["scenes"][0]["duration"] = 10.0
    b = evaluate_scene_clearance(REFERENCE_JSON, p10, "S01", trusted=True)
    assert a["objects"] == b["objects"]
    assert a["containment"]["nonconservative_interval_count"] == b["containment"]["nonconservative_interval_count"]


def test_explicit_short_duration_truncation_is_honest_not_a_regression():
    """Positive control: a scene that REALLY ends at 0.5s never renders the actor at t=5 —
    `separated` there is honest truncation, and the correction must not disturb it."""
    obj = _midpath_object()
    p = _durationless_project(obj)
    p["scenes"][0]["duration"] = 0.5
    r = evaluate_scene_clearance(REFERENCE_JSON, p, "S01", trusted=True)
    assert r["objects"][0]["class"] == "separated"
    assert r["objects"][0]["record_trust"] == "trusted-reference"


def test_durationless_scene_distant_object_still_evaluates_full_span():
    """Positive control: with the span corrected, a distant object in a durationless scene
    measures separation over the full take rather than silently clearing it at t=0 only —
    and the nonconservative loop-closure interval is containment-flagged, never a span claim."""
    far = {"id": "far", "geometry": "box", "position": [4.0, 0.9, 0.0], "scale": [0.5, 1.8, 0.5],
           "rotation": [0, 0, 0], "physics": {"dynamic": False, "bob_amplitude": 0}}
    r = evaluate_scene_clearance(REFERENCE_JSON, _durationless_project(far), "S01", trusted=True)
    assert r["objects"][0]["class"] == "undetermined-nonconservative-coverage"
    # full-span coverage means the loop-closure interval is inside the evaluated span
    assert r["containment"]["nonconservative_interval_count"] >= 1
