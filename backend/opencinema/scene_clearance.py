"""Scene-aware root-motion clearance evidence — honest conservative separation measurement.

PiSceneClearance17 implementation candidate, revised after independent coordinator replay.

Epistemic foundations (test-enforced):
- The per-key envelope record is an extraction measurement, not a proven continuous bound
  (see gait.envelope_at). Structural validity plus rehash does NOT establish a conservative
  swept envelope — a record whose interval bboxes fail to contain the swept anchor path is
  nonconservative no matter how well-formed its JSON is.
- INTERVAL CONTAINMENT is therefore checked at minimum: the piecewise-linear anchor path
  (position_at — the exact medium of the baked track) at every interval endpoint must lie
  inside that interval's recorded bbox. Intervals failing containment are nonconservative:
  no separation evidence is derived from them, and contact within them is UNDETERMINED.
- TRUST GRADES the strength of every positive claim. A payload carrying verified
  trusted-reference status (exact registry match, revalidated at the render boundary)
  supports separation measurements of the authentic extraction record. An unproven record
  — unbound, unverified, or merely structural — yields indications only: they NEVER imply
  contact impossible, because the envelope itself is unattested.
- Zero and touching separations are OVERLAP: exact face contact means contact is not
  impossible. Only strictly positive Euclidean gaps support separation classes.

Measurement classes:
  separated                             — trusted record, all in-span intervals conservative,
                                          strictly positive gap everywhere: the authentic
                                          recorded proxy envelope cannot contact the object
                                          enclosure. Scoped: extraction record measurement,
                                          never a continuous-performance or skeleton proof.
  indicated-separated-unproven          — same geometry, unproven record: measured indication
                                          only — NEVER implies contact impossible.
  envelope-overlap                      — bboxes intersect or touch on at least one interval:
                                          contact UNDETERMINED. Never a collision finding,
                                          never a clearance.
  undetermined-nonconservative-coverage — no overlap measured, but at least one in-span
                                          interval fails containment: contact undetermined
                                          there. Separation over conservative coverage is
                                          reported as information only, never as a span claim.
  abstained                             — dynamic objects, ring geometry, nonzero z-rotation
                                          (not rendered), missing/invalid data, or a payload
                                          whose record is structurally nonconservative.

This evidence is scene-relative measurement of rendered proxy geometry, distinct from the
trusted fixed-take source proof: it carries no skeleton or force claim, never promotes or
verifies anything by itself, and never transfers the fixed-take reference clearance to the
current scene.
"""
from __future__ import annotations

import math
from typing import Any

from .gait import validate_payload, position_at, clearance_report
from .physics import simulate_world_at_time

SCENE_CLEARANCE_SCHEMA = "opencinema/scene-clearance/2"
SUPPORTED_BOX_GEOMETRIES = {"monolith", "box", "pillar", "sphere", "submersible"}
# renderer dispatches every non-ring geometry to the same box primitive — including the
# schema's "sphere" literal. The enclosure must cover what is RENDERED, not what the
# geometry name suggests; treating a "sphere" as a tighter sphere would understate the
# rendered collision volume at the corners.


def _rot_x(v, angle):
    c, s = math.cos(angle), math.sin(angle)
    return (v[0], v[1] * c - v[2] * s, v[1] * s + v[2] * c)


def _rot_y(v, angle):
    c, s = math.cos(angle), math.sin(angle)
    return (v[0] * c + v[2] * s, v[1], -v[0] * s + v[2] * c)


def object_enclosure_aabb(obj: dict[str, Any]) -> list[float]:
    """Conservative world AABB of a static object exactly as the native renderer draws it:
    scale is full dimensions, rotation applies X then Y in radians, rot[2] is not
    rendered. Monolith emissive seam protrudes the +z face and is enclosed
    unconditionally (conservative regardless of intensity)."""
    center = [float(v) for v in obj.get("position", [0.0, 0.0, 0.0])]
    scale = [float(v) for v in obj.get("scale", [1.0, 1.0, 1.0])]
    rot = [float(v) for v in obj.get("rotation", [0.0, 0.0, 0.0])]
    hx, hy, hz = scale[0] * 0.5, scale[1] * 0.5, scale[2] * 0.5
    lo = [math.inf] * 3
    hi = [-math.inf] * 3

    def enclose(px, py, pz):
        for i, v in enumerate((px, py, pz)):
            lo[i] = min(lo[i], v)
            hi[i] = max(hi[i], v)

    def emit_box(box_center, half, rotation):
        for dx in (-half[0], half[0]):
            for dy in (-half[1], half[1]):
                for dz in (-half[2], half[2]):
                    v = _rot_x((dx, dy, dz), rotation[0])
                    v = _rot_y(v, rotation[1])
                    enclose(v[0] + box_center[0], v[1] + box_center[1], v[2] + box_center[2])

    emit_box(center, (hx, hy, hz), rot)
    if obj.get("geometry", "monolith") == "monolith":
        # glowing seam: center z + scale_z*0.52, size (0.12, scale_y*0.72, 0.06), no rotation
        seam_center = (center[0], center[1], center[2] + scale[2] * 0.52)
        emit_box(seam_center, (0.06, scale[1] * 0.36, 0.03), (0.0, 0.0, 0.0))
    return lo + hi


def box_separation_mm(env: list[float], aabb: list[float]) -> float:
    """Exact Euclidean separation of two AABBs in millimetres; zero or negative when touching
    or overlapping. Face-touching boxes yield exactly 0 — contact is not impossible, so the
    separation claim requires a STRICTLY positive value. env/aabb are [minx..maxz]."""
    sq = 0.0
    disjoint = False
    for i in range(3):
        gap = max(aabb[i] - env[i + 3], env[i] - aabb[i + 3])
        if gap > 0:
            disjoint = True
            sq += gap * gap
    if not disjoint:
        deepest = min(min(env[i + 3] - aabb[i], aabb[i + 3] - env[i]) for i in range(3))
        return -abs(deepest) * 1000.0
    return math.sqrt(sq) * 1000.0


def _valid_box_object(obj: dict[str, Any]) -> bool:
    for field, size in (("position", 3), ("scale", 3)):
        values = obj.get(field)
        if not (isinstance(values, list) and len(values) == size
                and all(type(v) in (int, float) and not isinstance(v, bool) and math.isfinite(v) for v in values)):
            return False
    rot = obj.get("rotation", [0.0, 0.0, 0.0])
    if not (isinstance(rot, list) and len(rot) == 3
            and all(type(v) in (int, float) and not isinstance(v, bool) and math.isfinite(v) for v in rot)):
        return False
    return all(v > 0 for v in obj["scale"])


def _bbox_well_formed(bbox) -> bool:
    return (isinstance(bbox, list) and len(bbox) == 6
            and all(type(v) in (int, float) and not isinstance(v, bool) and math.isfinite(v) for v in bbox)
            and all(bbox[i] <= bbox[i + 3] for i in range(3)))


def interval_containment_failures(parsed: dict[str, Any], duration: float) -> list[dict[str, Any]]:
    """Minimum honesty check on the envelope record: for every key interval overlapping the
    scene span, the piecewise-linear anchor positions at BOTH interval endpoints must lie
    inside that interval's recorded bbox — the swept body necessarily contains its anchor.
    A record failing this does not conservatively bound the sweep it claims to cover;
    structural validity and rehash cannot establish otherwise. Returns the failing intervals."""
    keys = parsed["keys"]
    failures = []
    for index, key in enumerate(keys):
        t0 = key["t"]
        t1 = keys[index + 1]["t"] if index + 1 < len(keys) else duration
        if t1 <= t0 or t0 > duration + 1e-9 or t1 < 0:
            continue
        bbox = key.get("bbox")
        if not _bbox_well_formed(bbox):
            failures.append({"interval_index": index, "t0": round(t0, 6), "t1": round(t1, 6),
                             "reason": "bbox malformed or inverted"})
            continue
        missing = []
        endpoints = [t0]
        if index + 1 < len(keys):
            endpoints.append(t1)
        for endpoint in endpoints:
            pos = position_at(parsed, endpoint)
            for axis in range(3):
                if pos[axis] < bbox[axis] - 1e-9 or pos[axis] > bbox[axis + 3] + 1e-9:
                    missing.append({"t": round(endpoint, 6), "axis": axis,
                                    "pos": round(pos[axis], 6),
                                    "bbox_range": [round(bbox[axis], 6), round(bbox[axis + 3], 6)]})
        if missing:
            failures.append({"interval_index": index, "t0": round(t0, 6), "t1": round(t1, 6),
                             "reason": "anchor path escapes recorded interval bbox — record does not conservatively cover the sweep",
                             "violations": missing[:4]})
    return failures


def evaluate_scene_clearance(payload_json: str, project: dict[str, Any], scene_id: str,
                             trusted: bool = False) -> dict[str, Any]:
    """Evaluate one movement payload against the static world objects visible in one scene.

    trusted must be true only when the payload carries verified trusted-reference status
    (exact registry match revalidated at the render boundary). Unproven records — unbound,
    unverified, or merely structural — are downgraded: positive results are indications
    that never imply contact impossible. Coverage is interval-complete over the envelope
    record: every key interval overlapping the scene span is evaluated, with no
    frame-lattice sampling. Intervals failing containment contribute no separation
    evidence and leave contact undetermined."""
    parsed = validate_payload(payload_json)
    # Caller authorization is necessary but not sufficient: the helper also checks
    # the immutable reference pin so a direct caller cannot promote a fabricated record.
    trusted = bool(trusted and clearance_report(payload_json).get("status") == "verified")
    scene = next((s for s in project.get("scenes", []) if s.get("id") == scene_id), None)
    if scene is None:
        return {"schema_version": SCENE_CLEARANCE_SCHEMA, "status": "abstained",
                "units": "millimeters", "reason": f"scene {scene_id!r} not found"}
    objects = project.get("objects", [])
    if not objects:
        return {"schema_version": SCENE_CLEARANCE_SCHEMA, "status": "abstained",
                "units": "millimeters", "scene_id": scene_id,
                "reason": "scene has no world objects — nothing to measure separation against"}

    # Renderer clip boundary truth: software_3d active-scene selection defaults a missing
    # scene duration to 10 seconds (float(s.get("duration", 10.0))), so a durationless scene
    # plays its movement over [start, start+10). The evidence span must match the renderer —
    # a zero default would measure only the first interval and report separation over content
    # the renderer never stops playing (independent-replay falsification, PiSceneClearance17 r5).
    duration = float(scene.get("duration", 10.0))
    keys = parsed["keys"]
    containment_failures = interval_containment_failures(parsed, duration)
    nonconservative_index_set = {f["interval_index"] for f in containment_failures}

    world = scene.get("world") or {}
    env = str(world.get("environment", "deep_ocean"))
    underwater = env == "deep_ocean" or float(world.get("fluid_density", 1.025 if env == "deep_ocean" else 0.0)) > 0.2
    abstain = []
    evaluations = []
    object_ids = [o.get("id") for o in objects]
    for obj in objects:
        oid = obj.get("id") or "<unnamed>"
        if not obj.get("id") or object_ids.count(obj.get("id")) != 1:
            abstain.append({"object_id": oid, "reason": "missing or duplicate object id — renderer state cannot be uniquely bound"})
            continue
        physics = obj.get("physics") or {}
        if physics.get("dynamic"):
            abstain.append({"object_id": oid, "reason": "dynamic physics object — its own swept envelope is unevaluated"})
            continue
        # The renderer also bobs non-dynamic objects; a missing amplitude has
        # an underwater default in the raw simulation contract. No swept enclosure
        # is computed here, so refuse any positive/invalid amplitude.
        bob = physics.get("bob_amplitude", 0.08 if underwater else 0.0)
        if not isinstance(bob, (int, float)) or not math.isfinite(bob) or bob > 0:
            abstain.append({"object_id": oid, "reason": "bobbing or invalid amplitude — object swept envelope is unevaluated"})
            continue
        geom = obj.get("geometry", "monolith")
        if geom == "ring":
            abstain.append({"object_id": oid, "reason": "ring geometry renders as distributed orbiting segments — unsupported enclosure"})
            continue
        if geom not in SUPPORTED_BOX_GEOMETRIES:
            abstain.append({"object_id": oid, "reason": f"unsupported geometry {geom!r}"})
            continue
        if not _valid_box_object(obj):
            abstain.append({"object_id": oid, "reason": "missing or invalid position/scale/rotation — no conservative enclosure"})
            continue
        rot = [float(v) for v in obj.get("rotation", [0.0, 0.0, 0.0])]
        if abs(rot[2]) > 1e-12:
            abstain.append({"object_id": oid, "reason": "nonzero z-rotation is not rendered (unsupported transform) — authorial intent ambiguous"})
            continue
        # With dynamic, bobbing and ring motion excluded, renderer state is
        # constant. Bind the enclosure to the actual four-decimal native state,
        # not the unrounded project transform.
        state = simulate_world_at_time([obj], [], world, 0.0)["objects"][oid]
        if not _valid_box_object(state):
            abstain.append({"object_id": oid, "reason": "invalid or degenerate renderer-rounded transform"})
            continue
        evaluations.append((oid, {**obj, **state}))

    results = []
    for oid, obj in evaluations:
        aabb = object_enclosure_aabb(obj)
        min_sep = math.inf
        min_at = None
        overlap_first = None
        overlap_count = 0
        conservative_intervals = 0
        span_nonconservative = []
        for index, key in enumerate(keys):
            t0 = key["t"]
            t1 = keys[index + 1]["t"] if index + 1 < len(keys) else duration
            if t1 <= t0 or t0 > duration + 1e-9 or t1 < 0:
                continue
            nonconservative = index in nonconservative_index_set
            if nonconservative:
                span_nonconservative.append({"t0": round(t0, 6), "t1": round(t1, 6)})
            sep = box_separation_mm(key["bbox"], aabb)
            # zero/touch is overlap: strictly positive separation is required for any
            # separation class. -0.0 fails `sep < 0` in IEEE — compare with <= explicitly.
            # overlap is measured even on nonconservative intervals: if even the
            # under-sized record intersects the object, the true sweep cannot clear it.
            if sep <= 0.0:
                overlap_count += 1
                if overlap_first is None:
                    overlap_first = round(t0, 6)
            elif not nonconservative:
                conservative_intervals += 1
                if sep < min_sep:
                    min_sep = sep
                    min_at = round(t0, 6)
        if overlap_count:
            results.append({"object_id": oid, "class": "envelope-overlap",
                            "meaning": "contact undetermined — bbox intersection or touch; NOT a collision finding, NOT a clearance",
                            "overlap_interval_count": overlap_count, "first_overlap_t": overlap_first})
        elif span_nonconservative:
            entry = {"object_id": oid, "class": "undetermined-nonconservative-coverage",
                     "meaning": "contact undetermined during intervals whose record fails containment — no scene-span separation claim",
                     "nonconservative_intervals": span_nonconservative[:8]}
            if min_sep is not math.inf and conservative_intervals:
                entry["informational_separation_over_conservative_coverage_mm"] = round(min_sep, 3)
                entry["informational_at_t"] = min_at
                entry["informational_scope"] = "measured over conservative intervals only — NOT a scene-span separation claim"
            results.append(entry)
        elif min_sep is math.inf:
            abstain.append({"object_id": oid, "reason": "envelope intervals never overlap the scene span"})
        elif trusted:
            results.append({"object_id": oid, "class": "separated",
                            "meaning": "the authentic recorded proxy envelope cannot contact this object enclosure — conservative minimum separation of the extraction record; the envelope is an extraction measurement (8-subdivision unions), not a proven continuous-performance bound",
                            "min_separation_mm": round(min_sep, 3), "at_t": min_at,
                            "record_trust": "trusted-reference"})
        else:
            results.append({"object_id": oid, "class": "indicated-separated-unproven",
                            "meaning": "measured indication only — the envelope record is not provenance-verified and may not bound the true sweep; NEVER implies contact impossible",
                            "min_separation_mm": round(min_sep, 3), "at_t": min_at,
                            "record_trust": "unproven-record"})
    status = "evaluated" if results and not abstain else ("abstained" if not results else "partial")
    from .gait_loop import analyze_loop_transition
    loop_evidence = analyze_loop_transition(parsed)
    return {
        "schema_version": SCENE_CLEARANCE_SCHEMA,
        "status": status,
        "units": "millimeters",
        "scene_id": scene_id,
        "record_trust": "trusted-reference" if trusted else "unproven-record",
        "coverage": "every payload key interval overlapping the scene span — no frame-lattice sampling; intervals failing containment are excluded from separation evidence",
        "containment": {
            "check": "anchor positions at interval endpoints must lie inside the recorded interval bbox",
            "nonconservative_interval_count": len(containment_failures),
            "failures": containment_failures[:8],
        },
        "renderer_conventions": "renderer-rounded static transforms; dynamic and bobbing objects excluded; scale=full dimensions; rotation X-then-Y radians; z-rotation not rendered; non-ring geometry renders as box including sphere literal",
        "objects": results,
        "abstentions": abstain,
        "loop_transition": loop_evidence,
        "scope": "rendered proxy envelope geometry vs static rendered object enclosures — measurement distinct from the trusted fixed-take source proof; no skeleton, no force, no contact dynamics, no graduation claim",
    }
