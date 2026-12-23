"""
FFmpeg Compositor & Render Session Manager for OpenCinema v0.1.
Outputs verified H.264 Rec.709 (bt709 TV range) MP4 + AAC -14 LUFS audio
+ optional soft mov_text SRT subtitles.
"""

from __future__ import annotations

from contextlib import nullcontext
from fractions import Fraction
from math import ceil
from ..cypher_contract import has_reference_binding
from ..gait import has_movement_tracks
from ..project_revision import project_sha256
import json
import re
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any, Callable

from ..adapters.blender_adapter import find_blender, generate_blender_script
from ..adapters.otio_adapter import GRADE_PRESETS
from ..config import EXPORTS_DIR, RENDERS_DIR
from .audio_engine import build_movie_soundtrack, generate_srt
from .software_3d import render_frame_pil

_FRAME_SESSIONS: dict[str, dict[str, Any]] = {}


def OUTPUT_LENGTH(seconds: float) -> list[str]:
    """End the output at an exact length instead of `-shortest`. With ffmpeg 9, `-shortest` plus a
    subtitle stream plus the loudnorm audio filter waits forever at the end (reproduced: a 20 s
    1080p trailer hung for an hour, and even 320x180 hangs). `-t` gives the same length with no wait."""
    return ["-t", f"{max(0.04, float(seconds)):.3f}"]


def find_ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def find_ffprobe() -> str | None:
    return shutil.which("ffprobe")


def _slug(s: str) -> str:
    cleaned = "".join(c.lower() if c.isalnum() else "-" for c in str(s or "movie"))
    return "-".join(p for p in cleaned.split("-") if p)[:36] or "movie"


def render_project_mp4(
    project: dict[str, Any],
    *,
    width: int = 640,
    height: int = 360,
    fps: int | None = None,
    max_duration_s: float | None = None,
    engine: str = "software_3d",
    enable_tts: bool = True,
    exports_dir: Path = EXPORTS_DIR,
    renders_dir: Path = RENDERS_DIR,
    out_filename: str | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
    sdxl_steps: int = 28,
    sdxl_seed: int | None = None,
    ground_truth: bool = False,
) -> dict[str, Any]:
    revision = project_sha256(project)
    bound = has_reference_binding(project)
    movement = has_movement_tracks(project)
    movement_evidence = {"status": "not-applicable"}
    if bound or movement:
        # Revalidate at the render boundary rather than trusting a saved badge.
        from ..schema import MovieProject
        validated = MovieProject.model_validate(project)
        if movement:
            from ..gait import clearance_report
            tracks = []
            for scene in validated.scenes:
                for actor_id, take in scene.movements.items():
                    source = clearance_report(take.payload) if take.reference_binding else {
                        "status": "unverified", "reference_id": None,
                        "basis": "unbound movement; no reference acceptance carried"}
                    tracks.append({"scene_id": scene.id, "actor_id": actor_id,
                                   "source_reference_clearance": source})
            from ..scene_clearance import evaluate_scene_clearance
            scene_results = {}
            for scene in validated.scenes:
                for actor_id, take in scene.movements.items():
                    key = f"{scene.id}:{actor_id}"
                    # trust attaches only when the render-boundary revalidation verified an
                    # exact trusted-reference match — never from the binding's mere presence
                    track = next(t for t in tracks
                                 if t["scene_id"] == scene.id and t["actor_id"] == actor_id)
                    trusted = track["source_reference_clearance"].get("status") == "verified"
                    try:
                        scene_results[key] = evaluate_scene_clearance(take.payload, project, scene.id, trusted=trusted)
                    except ValueError as exc:
                        scene_results[key] = {"schema_version": "opencinema/scene-clearance/2",
                                              "status": "abstained", "units": "millimeters",
                                              "scene_id": scene.id, "reason": f"evaluation failed closed: {exc}"}
            movement_evidence = {"status": "root-motion-proxy-only",
                                 "scene_clearance": scene_results or "unverified",
                                 "skeletal_playback": "unsupported", "tracks": tracks}
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg not found on PATH.")

    if engine == "blender" and (movement or any(c.get("expression_atlas") for c in project.get("characters", []))):
        raise ValueError("Use the native OpenCinema renderer for atlas or root-motion proxy projects.")

    exports_dir.mkdir(parents=True, exist_ok=True)
    renders_dir.mkdir(parents=True, exist_ok=True)

    run_id = uuid.uuid4().hex[:8]
    work_dir = renders_dir / f"job_{run_id}"
    work_dir.mkdir(parents=True, exist_ok=True)

    use_fps = int(fps or project.get("fps", 24))
    proj_dur = float(project.get("total_duration_s", 10.0))
    dur_s = min(float(max_duration_s), proj_dur) if (max_duration_s and max_duration_s > 0) else proj_dur
    requested_duration = dur_s
    # Retain every frame sample before the requested endpoint for reference scenes.
    # Off-grid endpoints may require <1 frame of container padding, never silently
    # round down and omit the last legal sample.
    total_frames = max(1, ceil(Fraction(str(dur_s))*use_fps) if bound else int(round(dur_s * use_fps)))
    dur_s = total_frames / use_fps

    wav_path = work_dir / "soundtrack.wav"
    srt_path = work_dir / "subtitles.srt"
    audio_info = build_movie_soundtrack(project, dur_s, wav_path, work_dir=work_dir, enable_tts=enable_tts)
    srt_count = generate_srt(project, srt_path, max_duration_s=dur_s)

    grade_id = str(project.get("grade_preset", "cool_cinema"))
    vf = GRADE_PRESETS.get(grade_id, GRADE_PRESETS["neutral_rec709"])["ffmpeg_filter"] + ",format=yuv420p"

    out_name = out_filename or f"{_slug(project.get('title', 'opencinema'))}-{run_id}.mp4"
    out_path = Path(out_name) if Path(out_name).is_absolute() else exports_dir / out_name
    srt_export_path = exports_dir / f"{out_path.stem}.srt"
    if srt_count > 0:
        shutil.copy2(srt_path, srt_export_path)

    has_titles = any(scene.get("screen_title") for scene in project.get("scenes", []))
    truth_path = exports_dir / f"{out_path.stem}.truth.jsonl" if ground_truth and engine == "software_3d" else None
    truth_tmp = work_dir / "ground-truth.jsonl"
    blender_exe = find_blender() if engine == "blender" else None

    # SDXL stills: one real painting per scene from ComfyUI, moved by the scene's camera move.
    paintings: list[dict[str, Any]] = []
    cast_refs: list[dict[str, Any]] = []
    stills = None
    if engine == "sdxl_stills":
        from .sdxl_stills import StillsRenderer, cast_references, paint_scenes, reports

        painted = paint_scenes(project, steps=sdxl_steps, base_seed=sdxl_seed)
        stills = StillsRenderer(painted, width, height, project)
        paintings = reports(painted)
        for ps, rep in zip(painted, paintings):
            still_name = f"{out_path.stem}_{ps.scene_id}.png"
            ps.image.save(exports_dir / still_name)
            rep["still_url"] = f"/exports/{still_name}"
        for ref in cast_references(painted):  # the portraits that kept the cast consistent
            ref_name = f"{out_path.stem}_cast_{re.sub(r'[^A-Za-z0-9_-]', '_', ref['id'])}.png"
            ref["image"].save(exports_dir / ref_name)
            cast_refs.append({"id": ref["id"], "name": ref["name"], "seed": ref["seed"], "portrait_url": f"/exports/{ref_name}"})

    if engine == "blender" and blender_exe:
        script_path = work_dir / "scene_blender.py"
        frames_dir = work_dir / "frames"
        frames_dir.mkdir(exist_ok=True)
        script_path.write_text(generate_blender_script(project, resolution="1080p", samples=32), encoding="utf-8")
        subprocess.run(
            [blender_exe, "--background", "--python", str(script_path), "--", "--render", "--res", "1080p", "--out", str(frames_dir)],
            check=True,
        )
        cmd = [
            ffmpeg, "-y",
            "-framerate", str(use_fps),
            "-start_number", "1",
            "-i", str(frames_dir / "frame_%04d.png"),
            "-i", str(wav_path),
        ]
        if srt_count > 0:
            cmd += ["-i", str(srt_path)]
        cmd += [
            "-vf", vf,
            "-c:v", "libx264", "-preset", "fast", "-crf", "19", "-pix_fmt", "yuv420p",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
        ]
        if srt_count > 0:
            cmd += ["-c:s", "mov_text", "-metadata:s:s:0", "language=eng"]
        cmd += OUTPUT_LENGTH(dur_s) + ["-movflags", "+faststart", str(out_path)]
        subprocess.run(cmd, check=True, capture_output=True)
        used_engine = "blender_cycles"
    else:
        # Pipe raw RGB24 frames from shaded 3D software renderer directly into FFmpeg
        cmd = [
            ffmpeg, "-y",
            "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{width}x{height}",
            "-r", str(use_fps),
            "-i", "-",
            "-i", str(wav_path),
        ]
        if srt_count > 0:
            cmd += ["-i", str(srt_path)]
        cmd += [
            "-vf", vf,
            "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
        ]
        if srt_count > 0:
            cmd += ["-c:s", "mov_text", "-metadata:s:s:0", "language=eng"]
        # Raw frame count and PCM duration are bounded before muxing. A sparse
        # subtitle stream must not truncate the final frames.
        cmd += OUTPUT_LENGTH(dur_s) + ["-movflags", "+faststart", str(out_path)]

        # ffmpeg's messages go to a file, never to an unread pipe: with stderr=PIPE left unread while
        # frames were written to stdin, ffmpeg filled the pipe with progress lines, stopped reading
        # frames, and both sides waited forever (a 20 s 1080p trailer hung this way). -nostats keeps
        # the log small; the log is read only after ffmpeg exits.
        cmd.insert(1, "-nostats")
        log_path = work_dir / "ffmpeg.log"
        with open(log_path, "wb") as log, (truth_tmp.open("w", encoding="utf8") if truth_path else nullcontext()) as truth:
            if truth is not None:
                truth.write(json.dumps({"schema": "opencinema/renderer-truth-1", "project_id": project.get("project_id"),
                                        "width": width, "height": height, "fps": use_fps, "frames": total_frames,
                                        "bbox": "left, top, right-exclusive, bottom-exclusive",
                                        "visibility": "Painter-order ownership. Sprites count alpha >= 128. Excludes titles and bars."}) + "\n")
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log)
            assert proc.stdin is not None
            try:
                for i in range(total_frames):
                    gt = i / use_fps
                    evidence = {"frame": i} if truth is not None else None
                    if stills is not None:
                        frame = stills.frame(gt)
                    else:
                        frame = render_frame_pil(project, gt, width=width, height=height, show_hud=not has_titles,
                                                 show_subtitles=not has_titles, ground_truth=evidence)
                    if evidence is not None:
                        truth.write(json.dumps(evidence, ensure_ascii=False) + "\n")
                    proc.stdin.write(frame.tobytes())
                    if progress_cb and (i % 10 == 0 or i == total_frames - 1):
                        progress_cb(i + 1, total_frames)
                proc.stdin.close()
            except BaseException:
                proc.kill()  # never leave an ffmpeg waiting for frames that won't come
                proc.wait()
                raise
            rc = proc.wait()
        if rc != 0:
            stderr = log_path.read_text(encoding="utf-8", errors="ignore")
            raise RuntimeError(f"FFmpeg exited {rc}: {stderr[-600:]}")
        used_engine = "sdxl_stills" if stills is not None else "software_3d_ffmpeg"
        if truth_path:
            shutil.move(str(truth_tmp), truth_path)

    shutil.rmtree(work_dir, ignore_errors=True)
    size_bytes = out_path.stat().st_size
    reference_evidence = {"status": "not-applicable", "scope": "no reference-bound expression track"}
    if bound:
        reference_evidence = {"status": "unverified", "reason": "complete native truth and original timing required"}
        if truth_path and use_fps == project["fps"] and requested_duration == proj_dur:
            from ..cypher_evidence import verify_reference_render
            try:
                reference_evidence = verify_reference_render(project, out_path, truth_path)
            except (ValueError, OSError, subprocess.SubprocessError) as exc:
                # The preview still exists, but it cannot carry a verified label.
                reference_evidence = {"status": "unverified", "reason": str(exc)}
    return {
        "filename": out_path.name,
        "project_sha256": revision,
        "project_sha256_scope": "native-render-input-project",
        "output_path": str(out_path),
        "download_url": f"/exports/{out_path.name}",
        "ground_truth_url": f"/exports/{truth_path.name}" if truth_path else None,
        "reference_evidence": reference_evidence,
        "movement_evidence": movement_evidence,
        "requested_duration_s": requested_duration,
        "reference_frame_policy": "ceil-sample-coverage" if bound else "legacy-round",
        "container_rounding_s": dur_s - requested_duration,
        "srt_url": f"/exports/{srt_export_path.name}" if srt_count > 0 else None,
        "size_bytes": size_bytes,
        "duration_s": round(dur_s, 2),
        "width": width,
        "height": height,
        "fps": use_fps,
        "frames": total_frames,
        "engine": used_engine,
        "tts_lines": audio_info["tts_lines_synthesized"],
        "subtitle_count": srt_count,
        "paintings": paintings,
        "cast_references": cast_refs,
    }


# ── Browser Three.js Frame-Session Pipeline ───────────────────────────────────

def start_frame_session(
    project: dict[str, Any],
    width: int = 1280,
    height: int = 720,
    fps: int = 24,
    exports_dir: Path = EXPORTS_DIR,
    renders_dir: Path = RENDERS_DIR,
) -> dict[str, Any]:
    if has_reference_binding(project) or has_movement_tracks(project):
        raise ValueError("Use native rendering for frame-evidenced Cypher or root-motion proxy rehearsals.")
    sid = uuid.uuid4().hex[:12]
    sdir = renders_dir / f"sess_{sid}"
    fdir = sdir / "frames"
    fdir.mkdir(parents=True, exist_ok=True)
    _FRAME_SESSIONS[sid] = {
        "id": sid,
        "project": project,
        "project_sha256": project_sha256(project),
        "width": width,
        "height": height,
        "fps": fps,
        "dir": sdir,
        "frames_dir": fdir,
        "exports_dir": exports_dir,
        "count": 0,
        "ext": "jpg",
    }
    return {"session_id": sid, "width": width, "height": height, "fps": fps,
            "project_sha256": _FRAME_SESSIONS[sid]["project_sha256"]}


def save_session_frame(session_id: str, frame_index: int, raw_bytes: bytes, ext: str = "jpg") -> dict[str, Any]:
    sess = _FRAME_SESSIONS.get(session_id)
    if not sess:
        raise KeyError(f"Unknown render session: {session_id}")
    clean_ext = "png" if ext == "png" else "jpg"
    sess["ext"] = clean_ext
    fp = sess["frames_dir"] / f"frame_{frame_index:06d}.{clean_ext}"
    fp.write_bytes(raw_bytes)
    sess["count"] = max(sess["count"], frame_index + 1)
    return {"saved": fp.name, "frame_count": sess["count"]}


def finish_frame_session(session_id: str, enable_tts: bool = True) -> dict[str, Any]:
    sess = _FRAME_SESSIONS.pop(session_id, None)
    if not sess:
        raise KeyError(f"Unknown render session: {session_id}")
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg not found.")

    dur_s = max(0.5, sess["count"] / sess["fps"])
    wav_path = sess["dir"] / "soundtrack.wav"
    srt_path = sess["dir"] / "subtitles.srt"
    audio_info = build_movie_soundtrack(sess["project"], dur_s, wav_path, work_dir=sess["dir"], enable_tts=enable_tts)
    srt_count = generate_srt(sess["project"], srt_path, max_duration_s=dur_s)

    grade_id = str(sess["project"].get("grade_preset", "cool_cinema"))
    vf = GRADE_PRESETS.get(grade_id, GRADE_PRESETS["neutral_rec709"])["ffmpeg_filter"] + ",format=yuv420p"
    out_name = f"{_slug(sess['project'].get('title', 'threejs'))}-{session_id[:6]}.mp4"
    out_path = sess["exports_dir"] / out_name

    cmd = [
        ffmpeg, "-y",
        "-framerate", str(sess["fps"]),
        "-start_number", "0",
        "-i", str(sess["frames_dir"] / f"frame_%06d.{sess['ext']}"),
        "-i", str(wav_path),
    ]
    if srt_count > 0:
        cmd += ["-i", str(srt_path)]
    cmd += [
        "-vf", vf,
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
    ]
    if srt_count > 0:
        cmd += ["-c:s", "mov_text", "-metadata:s:s:0", "language=eng"]
    cmd += OUTPUT_LENGTH(dur_s) + ["-movflags", "+faststart", str(out_path)]

    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg failed ({res.returncode}): {res.stderr[-600:]}")
    shutil.rmtree(sess["dir"], ignore_errors=True)
    return {
        "filename": out_name,
        "project_sha256": sess["project_sha256"],
        "project_sha256_scope": "declared-browser-capture-project",
        "output_path": str(out_path),
        "download_url": f"/exports/{out_name}",
        "size_bytes": out_path.stat().st_size,
        "duration_s": round(dur_s, 2),
        "frames": sess["count"],
        "engine": "threejs_webgl_ffmpeg",
        "tts_lines": audio_info["tts_lines_synthesized"],
    }
