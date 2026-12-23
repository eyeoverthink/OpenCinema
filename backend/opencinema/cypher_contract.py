"""Strict reference-only bridge from the public Flipbook Cypher grammar.

A bundle is a recipe, not an observation of the source actor or proof of speech.
Rebind only to the reviewed Pi reference role. Never infer atlas identity from names.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_SOURCE_CHARS = 250_000
SOURCE_SCHEMA = "1.0-flipbook-cypher-project-bundle"
MANIFEST_SCHEMA = "1.0-flipbook-sprite-cypher"
REFERENCE_MAP = "fraymus-pi-16-reference/1"
# Exact pilot/assets/pi-256.png from OpenCinema aa9a9fc.
PI_REFERENCE_SHA256 = "204fe775bce553d5c4608750bb8feb8d58106070aafaa05d3c0925fb077350d5"

# Trusted performance references — the sole verification authority for canonical
# provenance claims. A binding may name one of these references; the embedded
# source must then hash-match the pin exactly. Acceptance is derived here, never
# declared in project metadata: naming a reference the content does not match
# fails closed by construction, because the pin does not move.
TRUSTED_CYPHER_REFERENCES = {
    # PiCypher12 canonical reference performance, independently reviewed and
    # accepted at rev 3 (fleet harmonicus/pi-atlas/picypher12-evidence/).
    # sha256 of Cypher12 fixtures/flow-bundle.json, the exact verified source.
    "fraymus-pi-cypher12-reference/1": {
        "source_sha256": "7d46c58d9245297d1346ecdc40df50512bfbad47d80435154a4e45dd76840d2d",
        "duration_ms": 3660,
        "cue_count": 17,
        "reviewed_in": "PiCypher12@199c7b2e",
    }
}
LABELS = (
    "Blink: Neutral", "Blink: Half-Drop", "Blink: Closed", "Blink: Soft Squint",
    "Cheek: Subtle Lift", "Cheek: Warm Smile", "Cheek: Joyful Grin", "Cheek: Smirk Flux",
    "2.5D: Glance Left", "2.5D: Glance Right", "2.5D: Brow Raise", "2.5D: Subtle Nod",
    "Viseme: M / B / P", "Viseme: AH (Open)", "Viseme: OO / OH", "Viseme: EE (Wide)",
)
OPS = ("neutral", "blink", "blink", "squint", *("smile",) * 4,
       "gaze_shift", "gaze_shift", "brow_raise", "nod", *("viseme",) * 4)
IDS = tuple(f"{row}{col}" for row in "ABCD" for col in range(1, 5))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"Duplicate source key: {key[:60]}")
        result[key] = value
    return result


def _constant(value):
    raise ValueError(f"Non-finite source value: {value}")


def _obj(value, name):
    require(isinstance(value, dict), f"Expected {name} object.")
    return value


def _matches(value, expected):
    # bools are not integers; floats are not integer timestamps.
    return type(value) is type(expected) and value == expected


def validate_source(source_json: str) -> dict[str, Any]:
    require(isinstance(source_json, str) and 0 < len(source_json) <= MAX_SOURCE_CHARS,
            "Choose a Cypher project JSON under 250,000 characters.")
    try:
        bundle = _obj(json.loads(source_json, object_pairs_hook=_pairs, parse_constant=_constant), "bundle")
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("Invalid or excessively nested Cypher JSON.") from exc
    require(bundle.get("schema_version") == SOURCE_SCHEMA, "Unsupported Cypher bundle schema.")
    manifest = _obj(bundle.get("sprite_manifest"), "sprite manifest")
    require(manifest.get("schema_version") == MANIFEST_SCHEMA, "Unsupported sprite manifest schema.")
    g = _obj(manifest.get("grid"), "grid")
    size = g.get("cell_size_px")
    require(type(size) is int and 16 <= size <= 2048, "Invalid source atlas cell size.")
    for key, value in {"rows": 4, "cols": 4, "atlas_width_px": 4 * size,
                       "atlas_height_px": 4 * size}.items():
        require(_matches(g.get(key), value), "Invalid source atlas geometry.")
    cells = _obj(manifest.get("cells"), "cells")
    require(set(cells) == set(IDS), "Expected exactly A1-D4 cells.")
    rects = {}
    for index, cell_id in enumerate(IDS):
        cell = _obj(cells[cell_id], "cell")
        row, col = divmod(index, 4)
        rect = [col * size, row * size, size, size]
        rects[cell_id] = rect
        fields = dict(id=cell_id, row=row, col=col, x=rect[0], y=rect[1], w=size, h=size,
                      label=LABELS[index], op=OPS[index], hotswapped=False)
        require(all(_matches(cell.get(key), val) for key, val in fields.items()),
                f"Unapproved semantic mapping, geometry or hot-swapped cell: {cell_id}.")
    script = bundle.get("tts_script")
    require(isinstance(script, str) and len(script) <= 10000, "Invalid script text.")
    config = _obj(bundle.get("filter_config"), "filter config")
    require(all(type(v) in (int, float) and -1e100 <= v <= 1e100 and math.isfinite(v) for v in config.values()),
            "Invalid filter settings.")
    seq = _obj(bundle.get("cypher_sequence"), "sequence")
    code = seq.get("cypher")
    require(isinstance(code, str) and 0 < len(code) <= 10000
            and manifest.get("active_cypher") == code, "Cypher sequence mismatch.")
    steps = code.split()
    require(1 <= len(steps) <= 1024, "Invalid cue count.")
    timeline = seq.get("timeline")
    require(isinstance(timeline, list) and len(timeline) == len(steps), "Timeline count mismatch.")
    cues, clock = [], 0
    for index, token in enumerate(steps):
        match = re.fullmatch(r"([A-D][1-4]):([1-9][0-9]{0,4})", token)
        require(match is not None, f"Invalid cue {index + 1}.")
        cell, duration = match[1], int(match[2])
        require(20 <= duration <= 10000, "Cue duration outside 20-10000ms.")
        expected = {"cellId": cell, "startMs": clock, "durationMs": duration,
                    "cropRect": rects[cell], "label": LABELS[IDS.index(cell)]}
        actual = _obj(timeline[index], "cue")
        require(set(actual) == set(expected), f"Unexpected timeline fields at cue {index + 1}.")
        for key, value in expected.items():
            if key == "cropRect":
                rect = actual[key]
                valid = isinstance(rect, list) and len(rect) == 4 and all(
                    _matches(x, y) for x, y in zip(rect, value))
            else:
                valid = _matches(actual[key], value)
            require(valid, f"Timeline mismatch at cue {index + 1}: {key}.")
        cues.append(expected)
        clock += duration
    require(clock <= 60000 and _matches(seq.get("total_duration_ms"), clock)
            and _matches(seq.get("step_count"), len(cues)), "Invalid sequence totals.")
    require(" ".join(steps) == code, "Use canonical space-separated source cues.")
    return {"cypher": code, "duration_ms": clock, "cues": cues, "source_cell_px": size,
            "zero_vision": "missing" if bundle.get("zero_vision_blueprint") is None else "present-unvalidated",
            "trusted_reference": trusted_reference_for(source_json)}


class ReferenceBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["opencinema/cypher-reference/1"] = "opencinema/cypher-reference/1"
    semantic_map: Literal["fraymus-pi-16-reference/1"] = REFERENCE_MAP
    actor_id: str
    scene_id: str
    reference_atlas_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_json: str = Field(min_length=1, max_length=MAX_SOURCE_CHARS)
    source_atlas: Literal["not-carried"] = "not-carried"
    source_audio: Literal["not-carried"] = "not-carried"
    speech_alignment: Literal["unverified"] = "unverified"
    scope: Literal["local-reference-only"] = "local-reference-only"
    # Optional canonical-provenance claim: names an entry in TRUSTED_CYPHER_REFERENCES.
    # The claim is verified against the in-code pin, never trusted as declared.
    trusted_reference: Literal["fraymus-pi-cypher12-reference/1"] | None = None


def verify_binding(binding, code, atlas_bytes, actor_id, scene_id):
    require(actor_id == "pi" and binding.actor_id == actor_id and binding.scene_id == scene_id,
            "Cypher reference role or scene mismatch.")
    require(sha256(atlas_bytes) == binding.reference_atlas_sha256 == PI_REFERENCE_SHA256,
            "Cypher reference atlas identity mismatch.")
    require(sha256(binding.source_json.encode("utf-8")) == binding.source_sha256,
            "Cypher source recipe integrity mismatch.")
    parsed = validate_source(binding.source_json)
    require(parsed["cypher"] == code, "Cypher track no longer matches source recipe.")
    if binding.trusted_reference is not None:
        require(binding.trusted_reference == parsed["trusted_reference"],
                "Trusted cypher reference content mismatch.")
    return parsed


def trusted_reference_for(source_json: str) -> str | None:
    """Derive canonical provenance from content, never from declaration."""
    actual = sha256(source_json.encode("utf-8"))
    for name, reference in TRUSTED_CYPHER_REFERENCES.items():
        if actual == reference["source_sha256"]:
            return name
    return None


def has_reference_binding(project):
    return any(take.get("reference_binding") is not None
               for scene in project.get("scenes", []) for take in (scene.get("expressions") or {}).values())


def timing_report(parsed, fps, start_ms):
    # Native frame sample times are rational n/fps, not rounded milliseconds.
    boundary = [c["startMs"] for c in parsed["cues"]] + [parsed["duration_ms"]]
    off_grid = [t for t in boundary if ((start_ms + t) * fps) % 1000]
    ceil_frame = lambda ms: (ms * fps + 999) // 1000
    skipped = [i for i, c in enumerate(parsed["cues"])
               if ceil_frame(start_ms + c["startMs"]) ==
               ceil_frame(start_ms + c["startMs"] + c["durationMs"])]
    return {"trusted_reference": parsed.get("trusted_reference"),
            "recipe_provenance": "exact-reviewed-recipe" if parsed.get("trusted_reference") else "general-unpinned-recipe",
            "fps": fps, "scene_start_ms": start_ms, "cue_count": len(parsed["cues"]),
            "duration_ms": parsed["duration_ms"], "off_grid_boundaries_ms": off_grid,
            "unsampled_cue_indices": skipped, "exact_frame_boundaries": not off_grid,
            "zero_vision": parsed["zero_vision"], "source_atlas": "not-carried",
            "source_audio": "not-carried", "speech_alignment": "unverified"}
