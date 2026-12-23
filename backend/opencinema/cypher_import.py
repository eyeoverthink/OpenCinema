"""Append a Cypher reference rehearsal to a copy of the real OpenCinema project."""
from uuid import uuid4

from .cypher_contract import PI_REFERENCE_SHA256, ReferenceBinding, sha256, timing_report, validate_source, trusted_reference_for
from .expression import decode_embedded
from .schema import normalize_scene_language


def append_cypher_scene(raw, source_json, actor_id):
    source = validate_source(source_json)
    original = normalize_scene_language(raw)
    if len({scene.id for scene in original.scenes}) != len(original.scenes):
        raise ValueError("Scene IDs must be unique before importing a take.")
    matches = [actor for actor in original.characters if actor.id == actor_id]
    if actor_id != "pi" or len(matches) != 1 or not matches[0].expression_atlas:
        raise ValueError("Choose the Pi reference actor with its embedded approved atlas.")
    atlas = decode_embedded(matches[0].expression_atlas.png, "image/png")
    if sha256(atlas) != PI_REFERENCE_SHA256:
        raise ValueError("The actor does not carry the approved Pi reference atlas.")
    if original.total_duration_s + source["duration_ms"] / 1000 > 300:
        raise ValueError("The new scene exceeds the 300-second project limit.")
    if not original.scenes:
        raise ValueError("Open a native movie project before importing a rehearsal.")
    project = original.model_dump()
    # No overwrite: save a new native project ID, preserving the existing production.
    tag = uuid4().hex[:12]
    scene_id = f"cypher_{tag}"
    project["project_id"] = f"oc_cypher_{tag}"
    project["title"] = original.title + " — Cypher rehearsal"
    binding = ReferenceBinding(
        actor_id=actor_id, scene_id=scene_id, reference_atlas_sha256=PI_REFERENCE_SHA256,
        source_sha256=sha256(source_json.encode("utf-8")), source_json=source_json,
        trusted_reference=trusted_reference_for(source_json),
    )
    template = original.scenes[-1]
    project["scenes"].append({
        "id": scene_id, "scene": "Cypher reference rehearsal",
        "duration": source["duration_ms"] / 1000,
        "world": template.world.model_dump(), "lighting": template.lighting.model_dump(),
        "camera": {"target": actor_id, "move_id": "static_shot", "movement": "static_shot"},
        "dialogue": "", "speaker_id": "", "voice_wav": None, "ambience": "",
        "scene_description": "Local Pi reference replay. Source audio and atlas are not carried.",
        "expressions": {actor_id: {"cypher": source["cypher"], "reference_binding": binding.model_dump()}},
    })
    result = normalize_scene_language(project)
    scene = result.scenes[-1]
    return result, timing_report(source, result.fps, round(scene.start_s * 1000))
