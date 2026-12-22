"""
FFmpeg Compositor & Render Session Manager for OpenCinema v0.1.
Outputs verified H.264 Rec.709 (bt709 TV range) MP4 + AAC -14 LUFS audio
+ optional soft mov_text SRT subtitles.
"""

from __future__ import annotations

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
) -> dict[str, Any]:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg not found on PATH.")

    exports_dir.mkdir(parents=True, exist_ok=True)
    renders_dir.mkdir(parents=True, exist_ok=True)

    run_id = uuid.uuid4().hex[:8]
    work_dir = renders_dir / f"job_{run_id}"
    work_dir.mkdir(parents=True, exist_ok=True)

    use_fps = int(fps or project.get("fps", 24))
    proj_dur = float(project.get("total_duration_s", 10.0))
    dur_s = min(float(max_duration_s), proj_dur) if (max_duration_s and max_duration_s > 0) else proj_dur
    total_frames = max(2, int(round(dur_s * use_fps)))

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

    blender_exe = find_blender() if engine == "blender" else None

    # SDXL stills: one real painting per scene from ComfyUI, moved by the scene's camera move.
    paintings: list[dict[str, Any]] = []
    cast_refs: list[dict[str, Any]] = []
    stills = None
    if engine == "sdxl_stills":
        from .sdxl_stills import StillsRenderer, cast_references, paint_scenes, reports

        painted = paint_scenes(project, steps=sdxl_steps, base_seed=sdxl_seed)
        stills = StillsRenderer(painted, width, height)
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
        cmd += OUTPUT_LENGTH(dur_s) + ["-movflags", "+faststart", str(out_path)]

        # ffmpeg's messages go to a file, never to an unread pipe: with stderr=PIPE left unread while
        # frames were written to stdin, ffmpeg filled the pipe with progress lines, stopped reading
        # frames, and both sides waited forever (a 20 s 1080p trailer hung this way). -nostats keeps
        # the log small; the log is read only after ffmpeg exits.
        cmd.insert(1, "-nostats")
        log_path = work_dir / "ffmpeg.log"
        with open(log_path, "wb") as log:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log)
            assert proc.stdin is not None
            try:
                for i in range(total_frames):
                    gt = i / use_fps
                    if stills is not None:
                        frame = stills.frame(gt)
                    else:
                        frame = render_frame_pil(project, gt, width=width, height=height, show_hud=True, show_subtitles=True)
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

    shutil.rmtree(work_dir, ignore_errors=True)
    size_bytes = out_path.stat().st_size
    return {
        "filename": out_path.name,
        "output_path": str(out_path),
        "download_url": f"/exports/{out_path.name}",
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
    sid = uuid.uuid4().hex[:12]
    sdir = renders_dir / f"sess_{sid}"
    fdir = sdir / "frames"
    fdir.mkdir(parents=True, exist_ok=True)
    _FRAME_SESSIONS[sid] = {
        "id": sid,
        "project": project,
        "width": width,
        "height": height,
        "fps": fps,
        "dir": sdir,
        "frames_dir": fdir,
        "exports_dir": exports_dir,
        "count": 0,
        "ext": "jpg",
    }
    return {"session_id": sid, "width": width, "height": height, "fps": fps}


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
        "output_path": str(out_path),
        "download_url": f"/exports/{out_name}",
        "size_bytes": out_path.stat().st_size,
        "duration_s": round(dur_s, 2),
        "frames": sess["count"],
        "engine": "threejs_webgl_ffmpeg",
        "tts_lines": audio_info["tts_lines_synthesized"],
    }
