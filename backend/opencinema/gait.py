"""Portable gait/movement reference assets — native locomotion track, strict provenance.

A movement payload is physical evidence extracted from a pinned, verified take — not an
observation of anything beyond it. The native software renderer cannot play skeletal
animation: the track carries root motion plus the measured swept world envelope, and
the binding says so explicitly. Never carry physical acceptance forward to an edited track.

Trust model (IntegrateGait13 rev4): verification authority is the TRUSTED_REFERENCES
registry in this file — the reviewed, pinned adapter artifact — never user-supplied
project metadata. A reference binding names a registry entry; the payload must match
that entry exactly in take hash, motion-key hash, guard scope and clearance record, or
the project is rejected. Recomputing hashes honestly over an edited payload cannot
re-sign it, because the registry pin does not move. Acceptance is derived by the
verifier, never declared by the binding.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from bisect import bisect_right
from functools import lru_cache
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_PAYLOAD_CHARS = 400_000
GAIT_SCHEMA = "opencinema/gait-reference/1"
MAX_KEYS = 4096
PAYLOAD_FIELDS = frozenset({
    "schema_version", "source_take_sha256", "units", "world_transform", "anchor_node",
    "anchor_convention", "envelope_convention", "playback_convention", "skeletal_playback",
    "doorway_guard", "reference_clearance", "duration_s", "key_count", "keys",
    "keys_sha256", "canonical_convention",
})

# Trusted external pin — the only authority for verified physical acceptance. Values are
# pinned here, in the reviewed adapter, not in project JSON: the measured-world lane's
# PiLanding07-r5 fixed take (GLB sha256), its canonical motion-key hash, the exact fixed
# doorway guard scope, and the fixed-take continuous clearance bound measured by the
# swept-exposure verification (forward-only mixer evaluation, sub-frame lattice).
TRUSTED_REFERENCES: dict[str, dict[str, Any]] = {
    "PiLanding07-r5": {
        "take_sha256": "2bebf0eab32f27fd42e89431222e45cb0d060b60932665e796378a78bfe06eb6",
        "keys_sha256": "d28cd4500c035eeb06c88ae0f3f4f7afc9b181bd39a0035704e7afa95b0fab14",
        "duration_s": 10.0,
        # Canonical JSON record (formatting independent); also pins descriptive metadata.
        "payload_record_sha256": "447d32e922c747ef38805a6374752a9889f858005fdebaa9ed3e04bb7259898d",
        "doorway_guard": {"width_m": 0.88, "height_m": 2.1, "exposure_z_m": 0.067, "guard_mm": 17},
        "sampled_clearance": {
            "min_side_mm": 42.602, "side_at_s": 5.425,
            "min_headroom_mm": 342.042, "headroom_at_s": 5.416667,
        },
        # Independent coordinator review of the pinned fixed take: conservative
        # side lower bound (not the sampled minimum and not a headroom proof).
        "continuous_side_lower_bound_mm": 39.663073,
    }
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _payload_pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Duplicate gait payload field.")
        result[key] = value
    return result


def _nonfinite(value):
    raise ValueError("Non-finite gait payload value.")


def payload_record_sha256(parsed: dict[str, Any]) -> str:
    return sha256(json.dumps(parsed, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False, allow_nan=False).encode("utf-8"))


def canonical_keys(keys: list[dict[str, Any]]) -> str:
    """LF-joined lines 't;x;y;z;minx;miny;minz;maxx;maxy;maxz', each fixed 6-decimal.

    Reproduces byte-identically in JavaScript (toFixed(6)) — the measured-world lane's
    extraction tool hashes the same canonical form. Keys must already carry 6-decimal
    rounded values, which validation enforces.
    """
    lines = []
    for key in keys:
        values = [key["t"], *key["pos"], *key["bbox"]]
        lines.append(";".join(f"{v:.6f}" for v in values))
    return "\n".join(lines)


def keys_sha256(keys: list[dict[str, Any]]) -> str:
    return sha256(canonical_keys(keys).encode("utf-8"))


def _finite(value) -> bool:
    return type(value) in (int, float) and not isinstance(value, bool) and math.isfinite(value)


def _six_decimal(value) -> bool:
    return _finite(value) and abs(value - round(value, 6)) < 1e-12


def _guard_valid(guard) -> bool:
    if not isinstance(guard, dict) or set(guard) != {"width_m", "height_m", "exposure_z_m", "guard_mm"}:
        return False
    return (_finite(guard["width_m"]) and 0 < guard["width_m"] <= 100
            and _finite(guard["height_m"]) and 0 < guard["height_m"] <= 100
            and _finite(guard["exposure_z_m"]) and 0 < guard["exposure_z_m"] <= 10
            and _finite(guard["guard_mm"]) and 0 < guard["guard_mm"] <= 1000)


def _clearance_valid(clearance) -> bool:
    if not isinstance(clearance, dict) or set(clearance) != {"min_side_mm", "side_at_s", "min_headroom_mm", "headroom_at_s"}:
        return False
    return all(_finite(clearance[field]) and 0 <= clearance[field] <= 10000
               for field in ("min_side_mm", "min_headroom_mm")) and \
        all(_finite(clearance[field]) and 0 <= clearance[field] <= 600
            for field in ("side_at_s", "headroom_at_s"))


@lru_cache(maxsize=8)
def _validate_payload_cached(payload_json: str) -> dict[str, Any]:
    require(isinstance(payload_json, str) and 0 < len(payload_json) <= MAX_PAYLOAD_CHARS,
            f"Choose a gait payload JSON under {MAX_PAYLOAD_CHARS} characters.")
    try:
        payload = json.loads(payload_json, object_pairs_hook=_payload_pairs, parse_constant=_nonfinite)
    except json.JSONDecodeError as exc:
        raise ValueError("Invalid gait payload JSON.") from exc
    require(isinstance(payload, dict), "Expected gait payload object.")
    require(set(payload) <= PAYLOAD_FIELDS, "Unexpected gait payload fields.")
    for field in ("anchor_node", "anchor_convention", "playback_convention", "canonical_convention"):
        if field in payload:
            require(isinstance(payload[field], str) and 0 < len(payload[field]) <= 512,
                    f"Invalid gait metadata: {field}.")
    require(payload.get("schema_version") == GAIT_SCHEMA, "Unsupported gait payload schema.")
    require(isinstance(payload.get("source_take_sha256"), str)
            and len(payload["source_take_sha256"]) == 64
            and all(c in "0123456789abcdef" for c in payload["source_take_sha256"]),
            "Invalid source take hash.")
    require(payload.get("units") == "meters", "Unsupported gait units.")
    require(payload.get("world_transform") == "y-up-z-forward-right-handed/identity",
            "Unsupported gait world transform.")
    require(isinstance(payload.get("envelope_convention"), str)
            and payload["envelope_convention"].startswith("interval-union-conservative"),
            "Unsupported envelope convention.")
    require(payload.get("skeletal_playback") == "unsupported-software-3d",
            "Skeletal playback capability marker missing — the native renderer does not play skeletal animation.")
    require(_guard_valid(payload.get("doorway_guard")), "Invalid or missing doorway guard scope.")
    require(_clearance_valid(payload.get("reference_clearance")), "Invalid or missing reference clearance record.")
    keys = payload.get("keys")
    require(isinstance(keys, list) and 2 <= len(keys) <= MAX_KEYS, "Invalid gait key count.")
    if "key_count" in payload:
        require(type(payload["key_count"]) is int and payload["key_count"] == len(keys),
                "Gait key_count differs from actual keys.")
    previous = -math.inf
    for index, key in enumerate(keys):
        require(isinstance(key, dict) and set(key) == {"t", "pos", "bbox"}, f"Unexpected fields at gait key {index}.")
        require(_six_decimal(key["t"]) and 0 <= key["t"] <= 600, f"Invalid gait key time {index}.")
        require(key["t"] > previous, "Gait key times must strictly increase.")
        previous = key["t"]
        for field, size in (("pos", 3), ("bbox", 6)):
            values = key[field]
            require(isinstance(values, list) and len(values) == size and all(_six_decimal(v) for v in values),
                    f"Invalid gait key {field} at key {index}.")
            require(all(abs(v) <= 1000 for v in values), f"Unphysical gait key values at key {index}.")
        lo, hi = key["bbox"][:3], key["bbox"][3:]
        require(all(l <= h + 1e-9 for l, h in zip(lo, hi)), f"Inverted envelope at gait key {index}.")
        # envelope must contain the anchor position — otherwise it cannot describe the figure
        require(all(lo[i] - 1e-6 <= key["pos"][i] <= hi[i] + 1e-6 for i in range(3)),
                f"Envelope does not contain the anchor at gait key {index}.")
    declared = payload.get("keys_sha256")
    require(isinstance(declared, str) and len(declared) == 64, "Missing keys integrity hash.")
    require(keys_sha256(keys) == declared, "Gait keys integrity mismatch — payload altered.")
    duration = payload.get("duration_s")
    require(_finite(duration) and 0 < duration <= 600, "Invalid gait duration.")
    require(keys[-1]["t"] <= duration + 1e-6, "Gait keys extend beyond duration.")
    return payload


def validate_payload(payload_json: str) -> dict[str, Any]:
    return copy.deepcopy(_validate_payload_cached(payload_json))


def position_at(payload: dict[str, Any], t_s: float) -> list[float]:
    """Piecewise-linear interpolation of the carrier root position — the exact medium of
    the baked track, so playback reproduces the reference take exactly at every time."""
    keys = payload["keys"]
    times = [k["t"] for k in keys]
    if t_s <= times[0]:
        return list(keys[0]["pos"])
    if t_s >= times[-1]:
        return list(keys[-1]["pos"])
    index = bisect_right(times, t_s) - 1
    a, b = keys[index], keys[index + 1]
    span = b["t"] - a["t"]
    f = 0.0 if span <= 0 else (t_s - a["t"]) / span
    return [pa + (pb - pa) * f for pa, pb in zip(a["pos"], b["pos"])]


def envelope_at(payload: dict[str, Any], t_s: float) -> list[float]:
    """Stepwise interval-union world bbox over the key interval beginning at t, as measured
    at extraction. Note: extraction unions sampled sweeps — this is the reference record,
    not a proven continuous bound. The proven continuous bound lives in the trusted
    registry and attaches only on exact reference match (see clearance_report)."""
    keys = payload["keys"]
    times = [k["t"] for k in keys]
    index = min(len(keys) - 1, bisect_right(times, t_s) - 1)
    return list(keys[max(0, index)]["bbox"])


def matches_trusted_reference(parsed: dict[str, Any], reference_id: str) -> bool:
    """Exact-match test against the trusted external pin — payload values, never binding claims."""
    pin = TRUSTED_REFERENCES.get(reference_id)
    if pin is None:
        return False
    return (parsed.get("source_take_sha256") == pin["take_sha256"]
            and parsed.get("keys_sha256") == pin["keys_sha256"]
            and keys_sha256(parsed["keys"]) == pin["keys_sha256"]
            and parsed.get("duration_s") == pin["duration_s"]
            and parsed.get("doorway_guard") == pin["doorway_guard"]
            and parsed.get("reference_clearance") == pin["sampled_clearance"]
            and payload_record_sha256(parsed) == pin["payload_record_sha256"])


def clearance_report(payload_json: str) -> dict[str, Any]:
    """Physical-evidence report for a movement payload. The verified fixed-take continuous
    bound is carried only when the payload exactly matches a trusted reference — take,
    keys, guard scope and clearance record all pinned in the registry. Anything else is
    honestly unverified: lattice envelope samples are not a conservative continuous proof."""
    parsed = validate_payload(payload_json)
    for reference_id, pin in TRUSTED_REFERENCES.items():
        if matches_trusted_reference(parsed, reference_id):
            return {
                "status": "verified",
                "reference_id": reference_id,
                "scope": "doorway-guard-fixed",
                "doorway_guard": copy.deepcopy(pin["doorway_guard"]),
                "sampled_clearance": copy.deepcopy(pin["sampled_clearance"]),
                "continuous_side_lower_bound_mm": pin["continuous_side_lower_bound_mm"],
                "continuous_headroom_bound": "not established",
                "scene_clearance": "unverified; this report describes only the original fixed take and guard, not the current scene",
                "skeletal_playback": "unsupported-software-3d",
                "basis": "exact trusted-reference match; independent conservative side bound for original fixed geometry/take only; current scene not physically verified",
            }
    return {
        "status": "unverified",
        "reference_id": None,
        "scope": None,
        "skeletal_playback": "unsupported-software-3d",
        "basis": "no exact trusted-reference match — interval-union envelopes are extraction measurements, not a proven continuous bound",
    }


class GaitReferenceBinding(BaseModel):
    """A claim that this movement track IS a trusted reference take. The claim is verified
    against the registry pin inside the adapter — never against user-supplied hashes —
    and any mismatch rejects the project. There is no acceptance field: acceptance is
    derived by the verifier, never declared."""
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["opencinema/gait-binding/2"] = "opencinema/gait-binding/2"
    reference_id: Literal["PiLanding07-r5"] = "PiLanding07-r5"
    actor_id: str
    scene_id: str
    verification_scope: Literal["doorway-guard-fixed"] = "doorway-guard-fixed"
    skeletal_playback: Literal["unsupported-software-3d"] = "unsupported-software-3d"
    envelope_convention: Literal["interval-union-conservative"] = "interval-union-conservative"
    scope: Literal["local-reference-only"] = "local-reference-only"


class MovementTake(BaseModel):
    payload: str = Field(min_length=1, max_length=MAX_PAYLOAD_CHARS)
    reference_binding: GaitReferenceBinding | None = None

    def parsed(self) -> dict[str, Any]:
        return validate_payload(self.payload)


def verify_gait_binding(binding: GaitReferenceBinding, payload_json: str, actor_id: str, scene_id: str) -> dict[str, Any]:
    require(binding.actor_id == actor_id and binding.scene_id == scene_id,
            "Gait reference actor or scene mismatch.")
    parsed = validate_payload(payload_json)
    pin = TRUSTED_REFERENCES[binding.reference_id]
    require(parsed["source_take_sha256"] == pin["take_sha256"],
            "Gait payload is not the trusted reference take — physical acceptance never carries to an edited track.")
    require(keys_sha256(parsed["keys"]) == pin["keys_sha256"],
            "Gait motion keys differ from the trusted pin — physical acceptance never carries to an edited track.")
    require(parsed["duration_s"] == pin["duration_s"],
            "Gait duration differs from the trusted pin — temporal edits cannot carry acceptance.")
    require(parsed["doorway_guard"] == pin["doorway_guard"],
            "Doorway guard scope altered — the verified clearance scope is fixed and pinned.")
    require(parsed["reference_clearance"] == pin["sampled_clearance"],
            "Reference clearance record altered — acceptance evidence is pinned, never user-supplied.")
    require(payload_record_sha256(parsed) == pin["payload_record_sha256"],
            "Trusted gait record metadata differs from the fixed-take pin.")
    return parsed


def has_movement_tracks(project: dict[str, Any]) -> bool:
    return any(bool(scene.get("movements")) for scene in project.get("scenes", []))
