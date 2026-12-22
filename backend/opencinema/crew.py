"""
Autonomous 6-Agent AI Production Crew for OpenCinema v0.1:
  1. WriterAgent    — screenplay, scenes, dialogue (uses local Ollama when enabled, with deterministic fallback)
  2. ArchitectAgent — persistent 3D world objects, environment, lighting, 18% gray asset sheets
  3. DirectorAgent  — 46-move camera vault assignment (1-move rule, separation), lens, multicam plan
  4. AnimatorAgent  — bakes 3D camera keyframes & validates deterministic physics
  5. SoundAgent     — compiles -14 LUFS SFX cues, dialogue voice mapping & SRT entries
  6. CriticAgent    — cross-skill validation + REAL NumPy/Pillow visual frame inspection & auto-correction
"""

from __future__ import annotations

import math
import re
from typing import Any, Callable

import httpx

import numpy as np
from PIL import Image

from .asset_sheets import generate_asset_sheet, lint_asset_plate_hygiene
from .camera_vault import (
    bake_camera_keyframes,
    build_camera_formula,
    get_camera_move,
    lint_camera_rules,
    resolve_move_id,
    strip_camera_terms,
)
from .ollama_client import OllamaClient
from .physics import simulate_world_at_time
from .schema import (
    ENVIRONMENT_DEFAULTS,
    CameraKeyframe3D,
    CameraSpec,
    CharacterBeatSpec,
    CharacterSpec,
    LightingSpec,
    MovieProject,
    SceneSpec,
    WorldSpec,
    default_world_objects,
    recompute_project,
)

EventCallback = Callable[[dict[str, Any]], None]

OCEAN_MOVES = ["drone_push_in", "dolly_in", "arc_right", "slow_zoom_in", "low_tracking", "orbit_cw", "crane_up", "dolly_out"]
GENERIC_MOVES = ["drone_push_in", "dolly_in", "side_tracking", "arc_left", "follow_ots", "orbit_cw", "tilt_up", "dolly_out"]


def detect_environment(prompt: str) -> str:
    p = prompt.lower()
    if any(k in p for k in ("ocean", "underwater", "abyss", "sea", "submerged", "deep")):
        return "deep_ocean"
    if any(k in p for k in ("noir", "detective", "interrogation", "shadow", "alibi")):
        return "noir_studio"
    if any(k in p for k in ("rooftop", "cyber", "neon", "tokyo", "rain")):
        return "cyber_rooftop"
    if any(k in p for k in ("desert", "sand", "dune", "mars", "canyon")):
        return "desert_monolith"
    return "scifi_observatory"


def validate_project(project: MovieProject) -> dict[str, Any]:
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    checks: dict[str, str] = {}

    # 1. Asset hygiene
    asset_warns = 0
    for c in project.characters:
        if c.sheet_spec:
            w = lint_asset_plate_hygiene(c.sheet_spec)
            warnings.extend(w)
            asset_warns += len(w)
    checks["ASSET_PLATE_HYGIENE"] = "pass" if asset_warns == 0 else "warn"

    # 2. Camera rules & keyframes
    cam_err = 0
    sep_warn = 0
    kf_err = 0
    for sc in project.scenes:
        errs, warns = lint_camera_rules(sc.scene_description, sc.camera.move_id)
        errors.extend(errs)
        warnings.extend(warns)
        cam_err += len(errs)
        sep_warn += len(warns)
        if len(sc.camera.keyframes_3d) < 2:
            kf_err += 1
            errors.append({"rule": "KEYFRAME_INTEGRITY", "message": f"Scene {sc.id} has < 2 keyframes."})
    checks["ONE_MOVE_PER_SHOT"] = "pass" if cam_err == 0 else "error"
    checks["SCENE_CAMERA_SEPARATION"] = "pass" if sep_warn == 0 else "warn"
    checks["KEYFRAME_INTEGRITY"] = "pass" if kf_err == 0 else "error"

    # 3. Multi-cam >=4.0s & zero overlap
    markers = project.timeline.get("multicam_markers", [])
    mc_err = 0
    for m in markers:
        if float(m.get("duration_s", 0)) < 3.99:
            mc_err += 1
            errors.append({"rule": "MULTICAM_4S_MIN", "message": f"Marker {m.get('id')} is < 4.0s."})
    sorted_m = sorted(markers, key=lambda x: x.get("start_s", 0))
    for i in range(len(sorted_m) - 1):
        if sorted_m[i]["end_s"] > sorted_m[i + 1]["start_s"] + 0.01:
            mc_err += 1
            errors.append({"rule": "ZERO_OVERLAP_MARKERS", "message": "Overlapping multicam markers."})
    checks["MULTICAM_RULES"] = "pass" if mc_err == 0 else "error"

    # 4. SFX loudness
    lufs = project.timeline.get("sfx_cues", {}).get("mix_and_timing", {}).get("target_lufs")
    checks["SFX_LOUDNESS_SPEC"] = "pass" if lufs == -14 else "warn"

    score = max(0, 100 - len(errors) * 15 - len(warnings) * 4)
    return {"valid": len(errors) == 0, "score": score, "errors": errors, "warnings": warnings, "checks": checks}


def fit_durations(raw: list[Any], total: float, minimum: float = 2.0) -> list[float]:
    """Scene lengths that add up to `total`, keeping the writer's proportions; none shorter than `minimum`.
    Missing or unreadable lengths count as an average scene. If `total` can't give every scene `minimum`,
    it raises ValueError rather than quietly breaking the promise: the caller chooses a smaller minimum."""
    n = len(raw)
    if n == 0:
        return []
    total = float(total)
    if total < minimum * n - 1e-9:
        raise ValueError(f"{n} scenes can't each last {minimum:g} s in {total:g} s.")
    if total <= minimum * n:
        return [total / n] * n
    vals: list[float | None] = []
    for v in raw:
        try:
            f = float(v)
            vals.append(f if f > 0 else None)
        except (TypeError, ValueError):
            vals.append(None)
    known = [v for v in vals if v is not None]
    avg = sum(known) / len(known) if known else total / n
    weights = [v if v is not None else avg for v in vals]
    fixed: dict[int, float] = {}
    while True:  # pin too-short scenes at the minimum and share the rest by weight
        free = [i for i in range(n) if i not in fixed]
        left = total - sum(fixed.values())
        wsum = sum(weights[i] for i in free)
        out = {i: left * weights[i] / wsum for i in free}
        short = [i for i, d in out.items() if d < minimum]
        if not short:
            break
        for i in short:
            fixed[i] = minimum
    return [fixed.get(i, out.get(i, minimum)) for i in range(n)]


def _deterministic_scenes_plan(prompt: str, env: str, target_duration_s: float) -> dict[str, Any]:
    count = max(1, min(8, int(round(target_duration_s / 6.0)) or 1))
    dur_each = round(target_duration_s / count, 2)
    is_ocean = env == "deep_ocean"

    beat_bank = (
        [
            ("Abyssal Descent", "Approaching the faint acoustic beacon deep below the thermocline.", "Do you read that harmonic pulse?"),
            ("Underwater Discovery", "The glowing ancient structure emerges from volumetric deep-blue fog.", "We're not alone down here."),
            ("Signal Contact", "The suspended ring accelerates as bioluminescent ripples wash over the explorer.", "It's responding to our sonar."),
            ("Resonance Chamber", "The ancient monolith shifts upward through buoyant deep-ocean current.", "Every frequency matches a prime sequence."),
            ("Threshold Decision", "The explorer leans closer, visor reflecting pulsing cyan geometry.", "Hold position. Record everything."),
            ("Awakening", "Multiple light harmonics illuminate the ruined pillars across the seabed.", "The signal isn't a warning. It's an invitation."),
        ]
        if is_ocean
        else [
            ("Establishing Horizon", "The protagonist scans the quiet geometric environment in focused stillness.", "Something shifted inside the array."),
            ("First Anomaly", "The focal monolith emits a restrained low-frequency harmonic pulse.", "Wait—that pattern isn't random."),
            ("Measured Approach", "Stepping closer along the reflective floor toward the silent structure.", "Stay steady. Keep the feed live."),
            ("Turning Point", "A suspended halo rotates into clean alignment behind the lead figure.", "It's waiting for an answer."),
            ("Resolution", "Light settles across the intersecting walls as the final beat holds.", "Now the whole world knows."),
        ]
    )

    scenes = []
    for i in range(count):
        b_title, b_desc, b_dial = beat_bank[i % len(beat_bank)]
        scenes.append({
            "scene": b_title,
            "duration": dur_each if i < count - 1 else round(max(1.0, target_duration_s - dur_each * (count - 1)), 2),
            "description": b_desc,
            "dialogue": b_dial if i in (0, 1, count - 1) else (b_dial if count >= 4 else ""),
            "action": "discover_signal" if i == 1 else "observe",
            "emotion": "astonishment" if i == 1 else "focused_wonder",
            "target": "ancient_structure" if i % 2 == 0 else "signal_ring",
        })

    title = "Deep Signal" if is_ocean else (prompt.split(".")[0][:42].strip() or "OpenCinema Short")
    return {
        "title": title,
        "logline": prompt[:220],
        "characters": [
            {"id": "explorer_01", "name": "Dr. Mara Vance", "role": "Lead Explorer", "voice": "Microsoft Zira Desktop"},
            {"id": "analyst_02", "name": "Cmdr. David Cole", "role": "Mission Comms", "voice": "Microsoft David Desktop"},
        ],
        "scenes": scenes,
    }


def _inspect_frame_metrics(image_path_or_pil: Any) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], float]:
    """Computes genuine visual inspection telemetry using NumPy + Pillow."""
    img = Image.open(image_path_or_pil).convert("RGB") if not isinstance(image_path_or_pil, Image.Image) else image_path_or_pil.convert("RGB")
    arr = np.asarray(img, dtype=np.float32)
    h, w, _ = arr.shape
    luma = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]

    mean_luma = float(np.mean(luma))
    std_contrast = float(np.std(luma))
    dark_crush_pct = float(np.mean(luma < 10.0) * 100.0)
    highlight_clip_pct = float(np.mean(luma > 245.0) * 100.0)

    cy0, cy1 = int(h * 0.25), int(h * 0.75)
    cx0, cx1 = int(w * 0.25), int(w * 0.75)
    center_std = float(np.std(luma[cy0:cy1, cx0:cx1]))
    rgb_means = [round(float(np.mean(arr[:, :, ch])), 1) for ch in range(3)]

    metrics = {
        "width": w,
        "height": h,
        "mean_luma": round(mean_luma, 2),
        "std_contrast": round(std_contrast, 2),
        "dark_crush_pct": round(dark_crush_pct, 2),
        "highlight_clip_pct": round(highlight_clip_pct, 2),
        "center_subject_energy": round(center_std, 2),
        "rgb_mean": rgb_means,
    }

    issues: list[dict[str, Any]] = []
    corrections: list[dict[str, Any]] = []
    score = 100.0

    if mean_luma < 26.0:
        issues.append({"code": "UNDEREXPOSED", "severity": "high", "message": f"Frame mean luminance is {mean_luma:.1f}/255 (too dark)."})
        corrections.append({"field": "lighting.key_intensity", "op": "boost", "value": 2.4, "reason": "Lift subject visibility"})
        corrections.append({"field": "lighting.ambient_intensity", "op": "boost", "value": 0.45, "reason": "Prevent crushed shadows"})
        score -= 28.0
    elif mean_luma > 220.0 or highlight_clip_pct > 25.0:
        issues.append({"code": "OVEREXPOSED", "severity": "high", "message": f"Highlights clipped ({highlight_clip_pct:.1f}% > 245, mean {mean_luma:.1f})."})
        corrections.append({"field": "lighting.key_intensity", "op": "scale", "value": 0.65, "reason": "Recover blown highlights"})
        score -= 25.0

    if std_contrast < 16.0:
        issues.append({"code": "LOW_CONTRAST", "severity": "medium", "message": f"Contrast std dev is low ({std_contrast:.1f})."})
        corrections.append({"field": "lighting.rim_intensity", "op": "boost", "value": 1.4, "reason": "Improve figure-ground separation"})
        score -= 15.0

    if center_std < 8.0:
        issues.append({"code": "WEAK_CENTER_SUBJECT", "severity": "medium", "message": f"Center framing energy is weak ({center_std:.1f})."})
        corrections.append({"field": "camera.lens", "op": "set", "value": 45.0, "reason": "Tighten focal framing on target"})
        score -= 12.0

    return metrics, issues, corrections, round(max(0.0, score), 1)


def apply_critic_corrections(project: MovieProject, scene_id: str, corrections: list[dict[str, Any]]) -> MovieProject:
    target = next((s for s in project.scenes if s.id == scene_id), None)
    if not target:
        return project
    for corr in corrections:
        field = corr.get("field", "")
        op = corr.get("op", "set")
        val = float(corr.get("value", 0.0))
        if field == "lighting.key_intensity":
            target.lighting.key_intensity = round(
                target.lighting.key_intensity + val if op == "boost" else target.lighting.key_intensity * val, 2
            )
        elif field == "lighting.ambient_intensity":
            target.lighting.ambient_intensity = round(
                min(2.0, target.lighting.ambient_intensity + val) if op == "boost" else target.lighting.ambient_intensity * val, 2
            )
        elif field == "lighting.rim_intensity":
            target.lighting.rim_intensity = round(
                target.lighting.rim_intensity + val if op == "boost" else target.lighting.rim_intensity * val, 2
            )
        elif field == "camera.lens":
            target.camera.lens = round(max(18.0, min(120.0, val)), 1)
    return recompute_project(project)


def _normalize_story(data: Any) -> dict | None:
    """Small writers sometimes return scenes or characters as bare strings; make them the dicts the crew reads.

    Returns None when no usable scene is left, so the deterministic plan takes over.
    """
    if not isinstance(data, dict):
        return None
    scenes = []
    for s in data.get("scenes") or []:
        if isinstance(s, dict):
            scenes.append(s)
        elif isinstance(s, str) and s.strip():
            scenes.append({"description": s.strip()})
    if not scenes:
        return None
    chars = []
    for i, c in enumerate(data.get("characters") or []):
        if isinstance(c, dict):
            chars.append(c)
        elif isinstance(c, str) and c.strip():
            chars.append({"id": re.sub(r"[^a-z0-9]+", "_", c.strip().lower()).strip("_") or f"cast_{i + 1:02d}", "name": c.strip()})
    return {**data, "scenes": scenes, "characters": chars or None}


class ProductionCrew:
    def __init__(self, db=None, ollama: OllamaClient | None = None, emit: EventCallback | None = None):
        self.db = db
        self.ollama = ollama or OllamaClient()
        self.emit = emit or (lambda evt: None)

    def _log(self, project_id: str | None, agent: str, status: str, summary: str, model: str = "deterministic", payload: dict | None = None):
        evt = {"type": "agent_event", "project_id": project_id, "agent": agent, "status": status, "model": model, "summary": summary}
        self.emit(evt)
        if self.db is not None:
            self.db.log_agent_run(project_id=project_id, agent_name=agent, status=status, model_used=model, summary=summary, payload=payload or {})

    def run_pipeline(
        self,
        prompt: str,
        duration_s: float = 30.0,
        fps: int = 24,
        resolution: str = "1080p",
        environment: str | None = None,
        use_ollama: bool = True,
        ollama_model: str | None = None,
        existing_project: MovieProject | None = None,
    ) -> MovieProject:
        env = environment if environment in ENVIRONMENT_DEFAULTS else detect_environment(prompt)
        env_def = ENVIRONMENT_DEFAULTS[env]
        pid = existing_project.project_id if existing_project else None

        # 1. WriterAgent
        self._log(pid, "Writer", "running", "Drafting story beats, characters, and dialogue...")
        model_used = "deterministic"
        story = None
        if use_ollama:
            chosen = self.ollama.pick_model(ollama_model)
            if chosen:
                try:
                    sys_msg = (
                        "You are the OpenCinema WriterAgent. Respond ONLY with valid JSON: "
                        '{"title": str, "logline": str, "characters": [{"id": str, "name": str, "role": str}], '
                        '"scenes": [{"scene": str, "duration": number, "description": str, "dialogue": str, "action": str, "emotion": str, "target": "ancient_structure"}]}'
                    )
                    ask = dict(prompt=f"Create a {int(duration_s)}-second movie screenplay ({max(2, int(duration_s // 6))} scenes) in '{env}' for: {prompt}",
                               system=sys_msg, model=chosen, timeout=90.0)
                    try:
                        res = self.ollama.generate_json(**ask)
                    except httpx.TimeoutException:
                        # a cold first load of the model ate the time (65 s of 90 seen); the retry finds it loaded
                        self._log(pid, "Writer", "running", f"{chosen} was still loading; asking again.")
                        res = self.ollama.generate_json(**ask)
                    data = _normalize_story(res["data"])
                    if data is not None:
                        story = data
                        model_used = res["model"]
                except Exception:
                    story = None

        if story is None:
            story = _deterministic_scenes_plan(prompt, env, duration_s)

        self.last_writer = model_used  # make_short reports it, so the canned story is never passed off as the model's
        self._log(pid, "Writer", "done", f"Created '{story.get('title', 'Movie')}' with {len(story['scenes'])} scenes.", model=model_used)

        # 2. ArchitectAgent
        self._log(pid, "Architect", "running", f"Constructing persistent '{env}' world, lighting & 18% gray sheets...")
        objects = default_world_objects(env)
        chars: list[CharacterSpec] = []
        for idx, c in enumerate(story.get("characters") or [{"id": "explorer_01", "name": "Explorer One", "role": "Lead"}]):
            cid = str(c.get("id", f"explorer_{idx + 1:02d}"))
            cname = str(c.get("name", cid.replace("_", " ").title()))
            pos = [-1.15 + idx * 2.1, 0.0, 1.65]
            chars.append(CharacterSpec(
                id=cid,
                name=cname,
                role=str(c.get("role", "Lead")),
                voice="Microsoft Zira Desktop" if idx == 0 else "Microsoft David Desktop",
                base_position=pos,
                sheet_spec=generate_asset_sheet("character_sheet", cname, f"Persistent cast member for {env}."),
            ))
        self._log(pid, "Architect", "done", f"Built {len(objects)} persistent 3D objects & {len(chars)} character sheets.")

        # 3. DirectorAgent
        self._log(pid, "Director", "running", "Assigning 46-move camera vault trajectories & shot timing...")
        move_seq = OCEAN_MOVES if env == "deep_ocean" else GENERIC_MOVES
        scenes: list[SceneSpec] = []
        raw_scenes = story["scenes"]
        # the writer's lengths are a guide; the film must last as long as asked (it gave 5 x 5 s for 30 s)
        # 2 s per scene, unless a very short film has more scenes than that allows: then equal shares, said in the log
        min_len = min(2.0, float(duration_s) / max(1, len(raw_scenes)))
        if min_len < 2.0:
            self._log(pid, "Director", "running", f"{len(raw_scenes)} scenes in {duration_s:g} s: each gets {min_len:.2f} s (under the usual 2 s).")
        scene_lengths = fit_durations([sr.get("duration") for sr in raw_scenes], duration_s, minimum=min_len)
        for i, sr in enumerate(raw_scenes):
            move_id = move_seq[i % len(move_seq)]
            move = get_camera_move(move_id)
            clean_desc = strip_camera_terms(str(sr.get("description") or sr.get("scene") or "Opening beat"))
            sc_dur = scene_lengths[i]
            sc = SceneSpec(
                id=f"S{i + 1:02d}",
                scene=str(sr.get("scene") or f"Scene {i + 1}"),
                duration=sc_dur,
                fps=fps,
                world=WorldSpec(
                    environment=env,
                    depth=env_def["depth"],
                    volumetric_fog=True,
                    fluid_density=env_def["fluid_density"],
                ),
                characters=[
                    CharacterBeatSpec(
                        id=chars[0].id,
                        action=str(sr.get("action") or "discover_signal"),
                        emotion=str(sr.get("emotion") or "astonishment"),
                        position=chars[0].base_position,
                    )
                ],
                camera=CameraSpec(
                    lens=float(move["default_lens_mm"]),
                    movement=move["id"],
                    move_id=move["id"],
                    target=str(sr.get("target") or "ancient_structure"),
                ),
                lighting=LightingSpec(
                    style="cinematic",
                    color="deep_blue" if env == "deep_ocean" else "balanced",
                    kelvin=env_def["kelvin"],
                ),
                dialogue=str(sr.get("dialogue") or ""),
                speaker_id=chars[i % len(chars)].id,
                ambience=f"{env.replace('_', ' ').title()} atmospheric bed with resonant tonal pulse",
                scene_description=clean_desc,
            )
            scenes.append(sc)

        project = MovieProject(
            title=str(story.get("title") or "OpenCinema Film"),
            logline=str(story.get("logline") or prompt[:200]),
            fps=fps,
            resolution=resolution if resolution in ("720p", "1080p", "4k", "8k") else "1080p",
            grade_preset="cool_cinema" if env in ("deep_ocean", "scifi_observatory", "cyber_rooftop") else "warm_film",
            total_duration_s=duration_s,
            characters=chars,
            objects=objects,
            scenes=scenes,
        )
        if existing_project:
            project.project_id = existing_project.project_id
        self._log(pid, "Director", "done", f"Directed {len(scenes)} shots with unique camera moves.")

        # 4. AnimatorAgent
        self._log(pid, "Animator", "running", "Baking 3D camera keyframes & deterministic physics tracks...")
        project = recompute_project(project)
        # Smoke-check physics state at t=1.0s
        _ = simulate_world_at_time([o.model_dump() for o in project.objects], [c.model_dump() for c in project.characters], project.scenes[0].world.model_dump(), 1.0)
        self._log(pid, "Animator", "done", f"Baked {sum(len(s.camera.keyframes_3d) for s in project.scenes)} keyframes.")

        # 5. SoundAgent
        self._log(pid, "Sound", "running", "Compiling -14 LUFS SFX cue sheet, dialogue voices & SRT timings...")
        cue_count = len(project.timeline.get("sfx_cues", {}).get("cues", []))
        self._log(pid, "Sound", "done", f"Prepared {cue_count} synchronized SFX cues & dialogue tracks.")

        # 6. CriticAgent
        self._log(pid, "Critic", "running", "Validating cross-skill rules & continuity...")
        project.validation = validate_project(project)
        self._log(
            pid,
            "Critic",
            "done",
            f"Validation score {project.validation['score']}/100 ({len(project.validation['errors'])} errors, {len(project.validation['warnings'])} warnings).",
        )

        # Persist to SQLite
        if self.db is not None:
            saved = self.db.save_project(project.model_dump())
            project.project_id = saved["project_id"]
            for c in project.characters:
                self.db.upsert_character(c.model_dump(), project_id=project.project_id)
            self.db.add_memory(project.project_id, "production", "last_prompt", {"prompt": prompt, "model": model_used})

        return project

    def inspect_scene_frame(
        self,
        project: MovieProject,
        scene_id: str,
        image_path_or_pil: Any,
        auto_correct: bool = False,
    ) -> dict[str, Any]:
        metrics, issues, corrections, score = _inspect_frame_metrics(image_path_or_pil)
        self._log(
            project.project_id,
            "Critic",
            "done",
            f"Visual inspection of {scene_id}: score {score}/100, {len(issues)} issue(s).",
            payload={"metrics": metrics, "issues": issues},
        )
        applied = False
        if auto_correct and corrections:
            apply_critic_corrections(project, scene_id, corrections)
            applied = True
            if self.db is not None:
                self.db.save_project(project.model_dump())
        if self.db is not None:
            self.db.log_inspection(
                project_id=project.project_id,
                scene_id=scene_id,
                score=score,
                metrics=metrics,
                issues=issues,
                corrections=corrections,
                auto_corrected=applied,
            )
        return {
            "scene_id": scene_id,
            "score": score,
            "metrics": metrics,
            "issues": issues,
            "corrections": corrections,
            "auto_corrected": applied,
        }
