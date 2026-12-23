"""
OpenCinema Movie Programming Language (opencinema/v1).
Pydantic v2 schema + normalizer that seamlessly accepts BOTH:
  - A full multi-scene MovieProject
  - The concise single-scene JSON shorthand:
    {
      "scene": "Underwater Discovery", "duration": 12, "fps": 24,
      "world": { "environment": "deep_ocean", "depth": 4000, "volumetric_fog": true },
      "characters": [{ "id": "explorer_01", "action": "discover_signal", "emotion": "astonishment" }],
      "camera": { "lens": 35, "movement": "slow_dolly_in", "target": "ancient_structure" },
      "lighting": { "style": "cinematic", "color": "deep_blue" },
      "dialogue": "We're not alone down here."
    }
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from .expression import ExpressionAtlas, ExpressionTake, compile_cypher, voice_duration, MAX_EMBEDDED, decode_embedded
from .gait import MovementTake, validate_payload, verify_gait_binding
from .cypher_contract import verify_binding
from .asset_sheets import generate_asset_sheet
from .camera_vault import (
    bake_camera_keyframes,
    build_camera_formula,
    get_camera_move,
    resolve_move_id,
)


class WorldSpec(BaseModel):
    environment: Literal[
        "deep_ocean",
        "scifi_observatory",
        "noir_studio",
        "cyber_rooftop",
        "desert_monolith",
        "gray_asset_stage",
    ] = "deep_ocean"
    depth: float = 0.0
    volumetric_fog: bool = True
    gravity: float = -9.81
    fluid_density: float = 0.0
    particle_count: int = 180


class MaterialSpec(BaseModel):
    color: str = "#1e293b"
    roughness: float = 0.45
    metalness: float = 0.35
    emissive: str = "#000000"
    emissive_intensity: float = 0.0


class PhysicsSpec(BaseModel):
    dynamic: bool = False
    mass: float = 10.0
    buoyancy: float = 0.0
    drag: float = 0.2
    restitution: float = 0.35
    bob_amplitude: float = 0.0
    bob_freq: float = 0.7


class WorldObjectSpec(BaseModel):
    id: str
    name: str
    geometry: Literal["monolith", "ring", "box", "pillar", "sphere", "submersible"] = "monolith"
    position: list[float] = Field(default_factory=lambda: [0.0, 1.5, 0.0])
    rotation: list[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    scale: list[float] = Field(default_factory=lambda: [1.0, 1.0, 1.0])
    material: MaterialSpec = Field(default_factory=MaterialSpec)
    physics: PhysicsSpec = Field(default_factory=PhysicsSpec)


class CharacterBeatSpec(BaseModel):
    id: str
    action: str = "observe"
    emotion: str = "focus"
    position: list[float] = Field(default_factory=lambda: [-1.15, 0.0, 1.65])
    facing_target: str = "ancient_structure"


class CharacterSpec(BaseModel):
    id: str
    name: str
    role: str = "Lead Explorer"
    voice: str = "Microsoft David Desktop"
    appearance: str = "Deep-sea/sci-fi explorer in matte pressure suit with subtle cyan visor glow"
    wardrobe: str = "Dark slate exosuit with articulated joints and shoulder beacon"
    avatar_asset_id: str | None = None
    avatar_url: str | None = None
    avatar_abs_path: str | None = None
    expression_atlas: ExpressionAtlas | None = None
    sheet_spec: dict[str, Any] = Field(default_factory=dict)
    base_position: list[float] = Field(default_factory=lambda: [-1.15, 0.0, 1.65])
    scale: float = 1.0


class CameraKeyframe3D(BaseModel):
    t: float
    frame: int
    pos: list[float]
    target: list[float]
    up: list[float] = Field(default_factory=lambda: [0.0, 1.0, 0.0])
    lens_mm: float = 35.0
    fov_deg: float = 32.27
    roll_deg: float = 0.0


class CameraSpec(BaseModel):
    lens: float = 35.0
    movement: str = "dolly_in"
    move_id: str = "dolly_in"
    target: str = "ancient_structure"
    f_stop: float = 2.8
    formula: str = ""
    keyframes_3d: list[CameraKeyframe3D] = Field(default_factory=list)


class LightingSpec(BaseModel):
    style: str = "cinematic"
    color: str = "deep_blue"
    key_intensity: float = 3.8
    fill_intensity: float = 1.6
    rim_intensity: float = 3.2
    ambient_intensity: float = 0.55
    kelvin: int = 6200
    key_pos: list[float] = Field(default_factory=lambda: [4.2, 5.2, 4.0])
    fill_pos: list[float] = Field(default_factory=lambda: [-4.5, 3.0, 3.2])
    rim_pos: list[float] = Field(default_factory=lambda: [-1.2, 4.2, -3.8])


class ScreenTitle(BaseModel):
    brand: str = Field(max_length=32)
    headline: str = Field(max_length=48)
    detail: str = Field(default="", max_length=48)
    action: str = Field(default="", max_length=40)


class SceneSpec(BaseModel):
    id: str = "S01"
    scene: str = "Opening Scene"
    duration: float = 10.0
    fps: int = 24
    start_s: float = 0.0
    world: WorldSpec = Field(default_factory=WorldSpec)
    characters: list[CharacterBeatSpec] = Field(default_factory=list)
    camera: CameraSpec = Field(default_factory=CameraSpec)
    lighting: LightingSpec = Field(default_factory=LightingSpec)
    dialogue: str = ""
    speaker_id: str = ""
    ambience: str = "Deep harmonic underwater resonance and distant sonar pulse"
    scene_description: str = ""
    combined_prompt: str = ""
    expressions: dict[str, ExpressionTake] = Field(default_factory=dict, max_length=24)
    movements: dict[str, MovementTake] = Field(default_factory=dict, max_length=24)
    voice_wav: str | None = Field(default=None, max_length=MAX_EMBEDDED)
    screen_title: ScreenTitle | None = None


_PROJECT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
_WINDOWS_DEVICE_NAMES = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def check_project_id(value: Any) -> str:
    """project_id becomes part of file names, so it must be a plain slug: no paths, no device names."""
    pid = str(value) if value is not None else ""
    if not _PROJECT_ID.fullmatch(pid) or pid.lower() in _WINDOWS_DEVICE_NAMES:
        raise ValueError("project_id must be 1-64 letters, digits, '_' or '-', starting with a letter or digit.")
    return pid


class MovieProject(BaseModel):
    schema_version: Literal["opencinema/v1"] = "opencinema/v1"
    project_id: str = Field(default_factory=lambda: f"oc_{uuid.uuid4().hex[:8]}")
    title: str = "OpenCinema Production"
    logline: str = ""
    fps: int = Field(default=24, ge=1, le=60)

    @field_validator("project_id")
    @classmethod
    def _plain_project_id(cls, v: str) -> str:
        return check_project_id(v)
    resolution: Literal["720p", "1080p", "4k", "8k"] = "1080p"
    grade_preset: Literal["neutral_rec709", "slog3_to_rec709", "cool_cinema", "warm_film"] = "cool_cinema"
    total_duration_s: float = 10.0
    characters: list[CharacterSpec] = Field(default_factory=list)
    objects: list[WorldObjectSpec] = Field(default_factory=list)
    scenes: list[SceneSpec] = Field(default_factory=list)
    timeline: dict[str, Any] = Field(default_factory=dict)
    validation: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_expression_tracks(self) -> "MovieProject":
        actors = {actor.id: actor for actor in self.characters}
        if any(scene.expressions or scene.voice_wav for scene in self.scenes) and len(actors) != len(self.characters):
            raise ValueError("Use unique actor IDs for expression tracks.")
        for scene in self.scenes:
            duration_ms = round(scene.duration * 1000)
            for actor_id, take in scene.expressions.items():
                if actor_id not in actors or actors[actor_id].expression_atlas is None:
                    raise ValueError(f"Expression track has no atlas for actor {actor_id!r}.")
                if take.reference_binding is not None:
                    verified = verify_binding(take.reference_binding, take.cypher,
                                              decode_embedded(actors[actor_id].expression_atlas.png, "image/png"),
                                              actor_id, scene.id)
                    if verified["duration_ms"] / 1000 != scene.duration:
                        raise ValueError("Reference rehearsal must preserve its source duration.")
                    if scene.voice_wav is not None or scene.dialogue:
                        raise ValueError("Reference rehearsal has no verified source speech. Use a separate voice scene.")
                if compile_cypher(take.cypher)[0][-1] > duration_ms:
                    raise ValueError("Expression cues extend beyond the scene.")
            if scene.voice_wav is not None:
                duration = voice_duration(scene.voice_wav)
                if not 0 < duration <= min(scene.duration + .001, 60.0):
                    raise ValueError("Embedded voice must fit in its scene and last at most 60 seconds.")
        if any(scene.movements for scene in self.scenes) and len(actors) != len(self.characters):
            raise ValueError("Use unique actor IDs for movement tracks.")
        for scene in self.scenes:
            for actor_id, take in scene.movements.items():
                if actor_id not in actors:
                    raise ValueError(f"Movement track has no actor {actor_id!r}.")
                parsed = validate_payload(take.payload)
                if take.reference_binding is not None:
                    verify_gait_binding(take.reference_binding, take.payload, actor_id, scene.id)
                    if abs(parsed["duration_s"] - scene.duration) > 1e-6:
                        raise ValueError("Reference gait rehearsal must preserve its source duration.")
                if parsed["keys"][-1]["t"] > scene.duration + 1e-6:
                    raise ValueError("Movement keys extend beyond the scene.")
        return self


ENVIRONMENT_DEFAULTS: dict[str, dict[str, Any]] = {
    "deep_ocean": {
        "bg": "#04111f",
        "fog": "#061b30",
        "floor": "#0b2236",
        "accent": "#22d3ee",
        "kelvin": 7200,
        "depth": 4000.0,
        "fluid_density": 1.025,
    },
    "scifi_observatory": {
        "bg": "#0b1322",
        "fog": "#0d1628",
        "floor": "#1d2738",
        "accent": "#38bdf8",
        "kelvin": 5800,
        "depth": 0.0,
        "fluid_density": 0.0,
    },
    "noir_studio": {
        "bg": "#0d0d11",
        "fog": "#0f0f14",
        "floor": "#1e1e24",
        "accent": "#f59e0b",
        "kelvin": 3200,
        "depth": 0.0,
        "fluid_density": 0.0,
    },
    "cyber_rooftop": {
        "bg": "#0c0a1e",
        "fog": "#120e28",
        "floor": "#1f1c36",
        "accent": "#ec4899",
        "kelvin": 5000,
        "depth": 0.0,
        "fluid_density": 0.0,
    },
    "desert_monolith": {
        "bg": "#2b1d14",
        "fog": "#4d3221",
        "floor": "#8f6241",
        "accent": "#fb923c",
        "kelvin": 3800,
        "depth": 0.0,
        "fluid_density": 0.0,
    },
    "gray_asset_stage": {
        "bg": "#777777",
        "fog": "#777777",
        "floor": "#777777",
        "accent": "#e5e7eb",
        "kelvin": 5600,
        "depth": 0.0,
        "fluid_density": 0.0,
    },
}


def default_world_objects(env: str) -> list[WorldObjectSpec]:
    accent = ENVIRONMENT_DEFAULTS.get(env, ENVIRONMENT_DEFAULTS["deep_ocean"])["accent"]
    is_ocean = env == "deep_ocean"
    return [
        WorldObjectSpec(
            id="ancient_structure",
            name="Ancient Signal Structure",
            geometry="monolith",
            position=[0.6, 1.85, -1.6],
            scale=[1.15, 3.7, 0.85],
            material=MaterialSpec(
                color="#132234" if is_ocean else "#111827",
                roughness=0.28,
                metalness=0.82,
                emissive=accent,
                emissive_intensity=0.85,
            ),
            physics=PhysicsSpec(dynamic=False, bob_amplitude=0.06 if is_ocean else 0.0, bob_freq=0.55),
        ),
        WorldObjectSpec(
            id="signal_ring",
            name="Harmonic Signal Ring",
            geometry="ring",
            position=[0.6, 2.25, -1.3],
            scale=[1.65, 1.65, 0.14],
            material=MaterialSpec(
                color=accent,
                roughness=0.15,
                metalness=0.9,
                emissive=accent,
                emissive_intensity=1.8,
            ),
            physics=PhysicsSpec(dynamic=True, mass=4.0, buoyancy=1.0 if is_ocean else 0.0, drag=0.8, bob_amplitude=0.14, bob_freq=0.85),
        ),
        WorldObjectSpec(
            id="anchor_pillar_left",
            name="Ruined Pylon West",
            geometry="pillar",
            position=[-2.6, 1.35, -3.2],
            scale=[0.65, 2.7, 0.65],
            material=MaterialSpec(color="#1f2f40", roughness=0.72, metalness=0.15),
        ),
        WorldObjectSpec(
            id="anchor_pillar_right",
            name="Ruined Pylon East",
            geometry="pillar",
            position=[3.2, 1.6, -3.6],
            scale=[0.75, 3.2, 0.75],
            material=MaterialSpec(color="#1f2f40", roughness=0.72, metalness=0.15),
        ),
        WorldObjectSpec(
            id="explorer_probe",
            name="Autonomous Recon Drone",
            geometry="sphere",
            position=[-0.4, 2.3, 0.7],
            scale=[0.42, 0.42, 0.42],
            material=MaterialSpec(color="#334155", roughness=0.3, metalness=0.7, emissive="#38bdf8", emissive_intensity=1.1),
            physics=PhysicsSpec(dynamic=True, mass=2.5, buoyancy=1.02 if is_ocean else 0.0, drag=0.9, bob_amplitude=0.18, bob_freq=1.2),
        ),
    ]


def _target_position_for(target_id: str, objects: list[WorldObjectSpec], chars: list[CharacterSpec]) -> list[float]:
    for o in objects:
        if o.id == target_id:
            return [o.position[0], o.position[1], o.position[2]]
    for c in chars:
        if c.id == target_id:
            center = c.base_position[1] + c.expression_atlas.center_y_m if c.expression_atlas else 1.45
            return [c.base_position[0], center, c.base_position[2]]
    return [0.35, 1.75, -1.2]


def recompute_project(project: MovieProject) -> MovieProject:
    """Re-bakes camera keyframes, formulas, timeline start times, multicam, SFX, and validation."""
    from .adapters.otio_adapter import compile_sfx_cues, plan_multicam
    from .crew import validate_project

    cursor = 0.0
    for idx, sc in enumerate(project.scenes):
        sc.id = sc.id or f"S{idx + 1:02d}"
        sc.start_s = round(cursor, 3)
        sc.fps = project.fps
        move_id = resolve_move_id(sc.camera.move_id or sc.camera.movement)
        move = get_camera_move(move_id)
        sc.camera.move_id = move["id"]
        sc.camera.formula = build_camera_formula(move)
        tgt_pos = _target_position_for(sc.camera.target, project.objects, project.characters)
        kfs = bake_camera_keyframes(
            move["id"],
            duration_s=sc.duration,
            fps=project.fps,
            subject=tgt_pos,
            lens_mm=sc.camera.lens,
        )
        sc.camera.keyframes_3d = [CameraKeyframe3D(**kf) for kf in kfs]
        if not sc.scene_description:
            sc.scene_description = (
                f"{sc.scene}. Environment: {sc.world.environment}"
                f"{f' at {int(sc.world.depth)}m depth' if sc.world.depth else ''}. "
                f"Focus on {sc.camera.target}."
            )
        sc.combined_prompt = f"{sc.scene_description}\nCamera: {sc.camera.formula}"
        cursor += float(sc.duration)

    project.total_duration_s = round(cursor, 3)
    mc = plan_multicam(project)
    sfx = compile_sfx_cues(project)
    project.timeline = {
        "multicam_markers": mc["markers"],
        "multicam_summary": mc["summary"],
        "master_angle_locks": mc["master_angle_locks"],
        "sfx_cues": sfx,
    }
    project.validation = validate_project(project)
    return project


def normalize_scene_language(raw: dict[str, Any]) -> MovieProject:
    """
    Accepts EITHER a full opencinema/v1 MovieProject dict OR a concise single-scene
    JSON object (like the user's Underwater Discovery example) and returns a fully
    populated, validated MovieProject with baked 3D camera keyframes & physics.
    """
    if not isinstance(raw, dict):
        raise ValueError("A scene or project must be a JSON object.")
    if "project_id" in raw:
        check_project_id(raw["project_id"])
    if raw.get("schema_version") == "opencinema/v1" and isinstance(raw.get("scenes"), list):
        proj = MovieProject.model_validate(raw)
        if not proj.objects:
            env = proj.scenes[0].world.environment if proj.scenes else "deep_ocean"
            proj.objects = default_world_objects(env)
        return recompute_project(proj)

    # Single-scene shorthand parser
    scene_name = str(raw.get("scene") or "Underwater Discovery")
    dur = max(1.0, float(raw.get("duration", 12)))
    fps = int(raw.get("fps", 24))
    world_raw = raw.get("world") or {}
    env = world_raw.get("environment", "deep_ocean")
    if env not in ENVIRONMENT_DEFAULTS:
        env = "deep_ocean"
    env_def = ENVIRONMENT_DEFAULTS[env]
    world = WorldSpec(
        environment=env,
        depth=float(world_raw.get("depth", env_def["depth"])),
        volumetric_fog=bool(world_raw.get("volumetric_fog", True)),
        fluid_density=float(world_raw.get("fluid_density", env_def["fluid_density"])),
    )

    chars_raw = raw.get("characters") or [{"id": "explorer_01", "action": "discover_signal", "emotion": "astonishment"}]
    char_beats: list[CharacterBeatSpec] = []
    char_specs: list[CharacterSpec] = []
    for idx, c in enumerate(chars_raw):
        cid = str(c.get("id", f"explorer_{idx + 1:02d}"))
        pos = c.get("position") or [-1.15 + idx * 1.4, 0.0, 1.65]
        char_beats.append(CharacterBeatSpec(
            id=cid,
            action=str(c.get("action", "observe")),
            emotion=str(c.get("emotion", "astonishment")),
            position=pos,
        ))
        cname = cid.replace("_", " ").title()
        char_specs.append(CharacterSpec(
            id=cid,
            name=cname,
            role="Lead Explorer" if idx == 0 else "Specialist",
            voice="Microsoft Zira Desktop" if idx % 2 == 1 else "Microsoft David Desktop",
            base_position=pos,
            sheet_spec=generate_asset_sheet(
                kind="character_sheet",
                name=cname,
                description=f"Character performing {c.get('action', 'discovery')} with {c.get('emotion', 'wonder')}.",
            ),
        ))

    cam_raw = raw.get("camera") or {}
    raw_move = str(cam_raw.get("movement", "slow_dolly_in"))
    resolved_move = resolve_move_id(raw_move)
    camera = CameraSpec(
        lens=float(cam_raw.get("lens", 35.0)),
        movement=raw_move,
        move_id=resolved_move,
        target=str(cam_raw.get("target", "ancient_structure")),
    )

    light_raw = raw.get("lighting") or {}
    lighting = LightingSpec(
        style=str(light_raw.get("style", "cinematic")),
        color=str(light_raw.get("color", "deep_blue")),
        kelvin=env_def["kelvin"],
    )

    dialogue = str(raw.get("dialogue", "")).strip()
    objs = default_world_objects(env)

    scene = SceneSpec(
        id="S01",
        scene=scene_name,
        duration=dur,
        fps=fps,
        world=world,
        characters=char_beats,
        camera=camera,
        lighting=lighting,
        dialogue=dialogue,
        speaker_id=char_specs[0].id if char_specs else "",
        ambience="Deep-ocean sub-bass current with bioluminescent harmonic chime" if env == "deep_ocean" else f"{env} atmospheric room tone",
    )

    proj = MovieProject(
        title=scene_name,
        logline=dialogue or f"A {env.replace('_', ' ')} cinematic sequence: {scene_name}.",
        fps=fps,
        total_duration_s=dur,
        characters=char_specs,
        objects=objs,
        scenes=[scene],
    )
    return recompute_project(proj)
