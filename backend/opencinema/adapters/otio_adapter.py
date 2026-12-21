"""
Multi-Cam Planner (>=4.0s, ~80/20 B-Cam/C-Cam, master angle locks),
Synchronized SFX Cue Compiler (-14 LUFS), and OpenTimelineIO (.otio Timeline.1) exporter.
"""

from __future__ import annotations

from typing import Any

GRADE_PRESETS: dict[str, dict[str, Any]] = {
    "neutral_rec709": {
        "label": "Neutral Rec.709",
        "ffmpeg_filter": "eq=contrast=1.02:saturation=1.02,scale=out_color_matrix=bt709:out_range=tv",
    },
    "slog3_to_rec709": {
        "label": "S-Log3 → Rec.709",
        "ffmpeg_filter": "curves=master='0/0.02 0.25/0.20 0.5/0.52 0.75/0.82 1/0.98',eq=saturation=1.18,scale=out_color_matrix=bt709:out_range=tv",
    },
    "cool_cinema": {
        "label": "Cool Cinema (Deep Ocean / Sci-Fi)",
        "ffmpeg_filter": "colorbalance=rs=-0.04:gs=0.02:bs=0.07:rh=0.02:gh=0.02:bh=0.02,eq=contrast=1.08:saturation=1.02,scale=out_color_matrix=bt709:out_range=tv",
    },
    "warm_film": {
        "label": "Warm Film (Amber Kodak)",
        "ffmpeg_filter": "colorbalance=rs=0.04:gs=0.01:bs=-0.04:rh=0.05:gh=0.02:bh=-0.04,eq=contrast=1.06:saturation=1.08,scale=out_color_matrix=bt709:out_range=tv",
    },
}

MASTER_ANGLE_LOCKS = {
    "B_CAM_MASTER": {"label": "Potential B Cam", "framing": "Eye level, 45° left, tighter MCU", "offset": [-2.4, 1.55, 2.8], "lens_mm": 55},
    "C_CAM_MASTER": {"label": "Potential C Cam", "framing": "Low desk height, slight right, MS", "offset": [1.65, 1.0, 3.6], "lens_mm": 40},
}


def plan_multicam(project: Any, min_duration_s: float = 4.0) -> dict[str, Any]:
    markers: list[dict[str, Any]] = []
    blocks: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for sc in project.scenes:
        start = float(sc.start_s)
        dur = float(sc.duration)
        end = round(start + dur, 2)
        if cur is None:
            cur = {"start_s": round(start, 2), "end_s": end, "duration_s": round(dur, 2), "scene_ids": [sc.id]}
        elif cur["duration_s"] < min_duration_s:
            cur["end_s"] = end
            cur["duration_s"] = round(cur["end_s"] - cur["start_s"], 2)
            cur["scene_ids"].append(sc.id)
        else:
            blocks.append(cur)
            cur = {"start_s": round(start, 2), "end_s": end, "duration_s": round(dur, 2), "scene_ids": [sc.id]}
    if cur and cur["duration_s"] >= min_duration_s:
        blocks.append(cur)

    total = len(blocks)
    for idx, b in enumerate(blocks):
        angle = "B"
        if total >= 5 and (idx + 1) % 5 == 4:
            angle = "C"
        elif total >= 3 and idx == total - 1:
            angle = "C"
        lock = MASTER_ANGLE_LOCKS["B_CAM_MASTER" if angle == "B" else "C_CAM_MASTER"]
        markers.append({
            "id": f"MC_{idx + 1:02d}",
            "angle": angle,
            "name": lock["label"],
            "framing": lock["framing"],
            "scene_ids": b["scene_ids"],
            "start_s": b["start_s"],
            "end_s": b["end_s"],
            "duration_s": b["duration_s"],
            "color": "BLUE" if angle == "B" else "CYAN",
        })

    b_count = sum(1 for m in markers if m["angle"] == "B")
    return {
        "markers": markers,
        "summary": {
            "total_markers": len(markers),
            "b_cam_count": b_count,
            "c_cam_count": len(markers) - b_count,
            "b_ratio": round(b_count / len(markers), 2) if markers else 0.0,
        },
        "master_angle_locks": MASTER_ANGLE_LOCKS,
    }


def compile_sfx_cues(project: Any) -> dict[str, Any]:
    cues: list[dict[str, Any]] = []
    for sc in project.scenes:
        s0 = float(sc.start_s)
        dur = float(sc.duration)
        s1 = round(s0 + dur, 2)
        env = sc.world.environment
        cues.append({
            "id": f"{sc.id}_AMB",
            "scene_id": sc.id,
            "start_s": round(s0, 2),
            "end_s": s1,
            "time_range": f"{s0:.2f}–{s1:.2f}s",
            "pan": "WIDE",
            "gain_db": -19,
            "synth_patch": "ocean_drone" if env == "deep_ocean" else "room_tone",
            "kind": "ambience",
            "description": sc.ambience or f"{env} atmospheric bed",
        })
        if env == "deep_ocean":
            ping_t = round(s0 + min(1.5, dur * 0.25), 2)
            cues.append({
                "id": f"{sc.id}_SNR",
                "scene_id": sc.id,
                "start_s": ping_t,
                "end_s": round(min(s1, ping_t + 1.4), 2),
                "time_range": f"{ping_t:.2f}–{min(s1, ping_t + 1.4):.2f}s",
                "pan": "CENTER",
                "gain_db": -13,
                "synth_patch": "sonar_ping",
                "kind": "motif",
                "description": "Bioluminescent harmonic sonar ping echoing across depth",
            })
        if sc.camera.move_id != "static_shot":
            w1 = round(min(s1, s0 + min(0.8, dur * 0.2)), 2)
            cues.append({
                "id": f"{sc.id}_MOV",
                "scene_id": sc.id,
                "start_s": round(s0, 2),
                "end_s": w1,
                "time_range": f"{s0:.2f}–{w1:.2f}s",
                "pan": "LEFT" if "left" in sc.camera.move_id else ("RIGHT" if "right" in sc.camera.move_id else "WIDE"),
                "gain_db": -15,
                "synth_patch": "whoosh",
                "kind": "motion",
                "description": f"Subtle transition swell matching {sc.camera.move_id}",
            })
        if dur >= 4.0:
            r0 = round(max(s0, s1 - 1.6), 2)
            cues.append({
                "id": f"{sc.id}_RIS",
                "scene_id": sc.id,
                "start_s": r0,
                "end_s": s1,
                "time_range": f"{r0:.2f}–{s1:.2f}s",
                "pan": "WIDE",
                "gain_db": -14,
                "synth_patch": "riser",
                "kind": "riser",
                "description": "Harmonic tension swell into outgoing cut",
            })
    return {
        "sound_character": "Hybrid cinematic mix: real spoken dialogue prioritized, deep spatial drone wide, crisp frame-synced motifs.",
        "cues": cues,
        "mix_and_timing": {"target_lufs": -14, "true_peak_db": -1.5, "sample_rate_hz": 48000, "priority": "dialogue_intelligibility_first"},
    }


def export_otio(project: Any) -> dict[str, Any]:
    fps = int(project.fps or 24)

    def rt(sec: float) -> dict[str, Any]:
        return {"OTIO_SCHEMA": "RationalTime.1", "rate": fps, "value": int(round(sec * fps))}

    def tr(start: float, dur: float) -> dict[str, Any]:
        return {"OTIO_SCHEMA": "TimeRange.1", "start_time": rt(start), "duration": rt(dur)}

    mc_markers = project.timeline.get("multicam_markers", [])
    sfx_cues = project.timeline.get("sfx_cues", {}).get("cues", [])

    v_clips = []
    for sc in project.scenes:
        markers = []
        for m in mc_markers:
            if sc.start_s - 0.01 <= m["start_s"] < sc.start_s + sc.duration - 0.01:
                markers.append({
                    "OTIO_SCHEMA": "Marker.2",
                    "name": m["name"],
                    "color": m.get("color", "BLUE"),
                    "marked_range": tr(m["start_s"] - sc.start_s, m["duration_s"]),
                    "metadata": {"angle": m["angle"], "framing": m["framing"]},
                })
        v_clips.append({
            "OTIO_SCHEMA": "Clip.2",
            "name": f"{sc.id}_{sc.camera.move_id}",
            "source_range": tr(0.0, sc.duration),
            "media_reference": {
                "OTIO_SCHEMA": "ExternalReference.1",
                "name": f"{sc.id}.mp4",
                "target_url": f"renders/{sc.id}.mp4",
                "available_range": tr(0.0, sc.duration),
            },
            "markers": markers,
            "metadata": {"scene": sc.scene, "dialogue": sc.dialogue, "camera_formula": sc.camera.formula},
        })

    a_markers = [
        {
            "OTIO_SCHEMA": "Marker.2",
            "name": f"{c['synth_patch']} [{c['pan']}]",
            "color": "ORANGE" if c["kind"] == "riser" else "GREEN",
            "marked_range": tr(c["start_s"], max(0.1, c["end_s"] - c["start_s"])),
            "metadata": c,
        }
        for c in sfx_cues
    ]

    return {
        "OTIO_SCHEMA": "Timeline.1",
        "name": project.title,
        "global_start_time": rt(0.0),
        "metadata": {"schema_version": "opencinema/v1", "target_lufs": -14, "grade_preset": project.grade_preset},
        "tracks": {
            "OTIO_SCHEMA": "Stack.1",
            "name": "tracks",
            "children": [
                {"OTIO_SCHEMA": "Track.1", "name": "Video", "kind": "Video", "children": v_clips},
                {
                    "OTIO_SCHEMA": "Track.1",
                    "name": "Audio_Master",
                    "kind": "Audio",
                    "children": [
                        {
                            "OTIO_SCHEMA": "Clip.2",
                            "name": "Soundtrack_Master",
                            "source_range": tr(0.0, max(0.5, project.total_duration_s)),
                            "media_reference": {
                                "OTIO_SCHEMA": "ExternalReference.1",
                                "name": "soundtrack.wav",
                                "target_url": "audio/soundtrack.wav",
                                "available_range": tr(0.0, max(0.5, project.total_duration_s)),
                            },
                            "markers": a_markers,
                        }
                    ],
                },
            ],
        },
    }
