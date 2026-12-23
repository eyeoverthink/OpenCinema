"""Independent render-evidence verification for Cypher reference rehearsals.

Layered verification of a rendered reference scene:

1. Project revalidation — the reference binding is cryptographically rechecked.
2. Container gate — stream cadence, per-frame PTS in stream timebase, frame count,
   zero start offset and exact duration, all in rational arithmetic.
3. Self-report consistency — ground-truth expression labels agree with strict
   contract sampling at exact rational frame times.
4. Pixel verification — for each checked frame the expected cell's tile is
   re-rendered with the project's own draw path at the exact frame time and
   compared against the decoded pixels inside the truth-recorded sprite region.
   A challenger cell is re-rendered identically so every verdict carries a
   measured separation margin. H.264 loss is handled as a bounded tolerance,
   never as fake exactness. This catches what self-report cannot: a sprite
   that failed to draw, drew the wrong cell, or drew out of place.

Scope: native sampled expression selection, timing and decoded pixels.
No source-actor identity, no speech alignment, no proof of real-world capture.
"""
from __future__ import annotations

import copy
import json
import subprocess
from fractions import Fraction
from math import ceil, isfinite
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

from .cypher_contract import timing_report, validate_source
from .expression import decode_embedded
from .schema import MovieProject


def require(condition, message):
    if not condition:
        raise ValueError(message)


def _probe(mp4_path):
    cmd = ["ffprobe", "-v", "error", "-select_streams", "v", "-show_streams", "-show_frames",
           "-show_format", "-show_entries",
           "stream=codec_type,r_frame_rate,avg_frame_rate,time_base,start_time,duration,duration_ts,width,height:"
           "frame=best_effort_timestamp,duration,pkt_duration:format=duration",
           "-of", "json", str(mp4_path)]
    return json.loads(subprocess.check_output(cmd))


def verify_container(mp4_path, fps, count):
    """Exact container timing gate. fps may be int or Fraction."""
    fps = Fraction(fps)
    require(fps > 0 and count > 0, "invalid expected cadence")
    probe = _probe(mp4_path)
    require(len(probe["streams"]) == 1, "video stream absent")
    stream = probe["streams"][0]
    require(Fraction(stream["r_frame_rate"]) == fps and Fraction(stream["avg_frame_rate"]) == fps,
            "container cadence differs")
    tb = Fraction(stream["time_base"])
    frames = probe.get("frames", [])
    require(len(frames) == count, f"decoded frame count differs: {len(frames)} != {count}")
    for i, frame in enumerate(frames):
        require("best_effort_timestamp" in frame
                and int(frame["best_effort_timestamp"]) * tb == Fraction(i, 1) / fps,
                f"PTS differs at frame {i}")
        duration = frame.get("duration", frame.get("pkt_duration"))
        require(duration is not None and int(duration) * tb == 1 / fps, f"frame duration differs at {i}")
    require(stream.get("start_time") is not None and Fraction(stream["start_time"]) == 0,
            "stream start not zero")
    target = Fraction(count, 1) / fps
    actual = (int(stream["duration_ts"]) * tb if stream.get("duration_ts") is not None
              else Fraction(stream["duration"]) if stream.get("duration") is not None else None)
    require(actual == target, "container duration differs")
    return {"fps": str(fps), "frames": count, "duration_s": str(target), "pts": "exact"}


def expected_cell_at(cues, ms_fraction):
    """Strict contract sampling: [startMs, startMs+durationMs) — boundary owned by next cue."""
    for cue in cues:
        if cue["startMs"] <= ms_fraction < cue["startMs"] + cue["durationMs"]:
            return cue["cellId"]
    return None


def _doctored(project, scene_id, actor_id, cell, dur_ms):
    """The project with the actor's take replaced by a single-cell cypher —
    what the draw path would produce if the expected cell ran the whole scene."""
    mod = copy.deepcopy(project)
    scene = next(s for s in mod["scenes"] if s["id"] == scene_id)
    take = dict(scene["expressions"][actor_id])
    take["cypher"] = f"{cell}:{dur_ms}"
    take.pop("reference_binding", None)
    scene["expressions"][actor_id] = take
    return mod


def _crop_error_map(actual_arr, expected_arr, inset=0.08):
    """Per-pixel mean-abs error map between decoded crop and re-rendered crop,
    inset to dodge H.264 edge bleed at the mask boundary."""
    h, w = actual_arr.shape[:2]
    x0, y0 = int(w * inset), int(h * inset)
    a = actual_arr[y0:h - y0, x0:w - x0].astype(np.int16)
    e = expected_arr[y0:h - y0, x0:w - x0].astype(np.int16)
    return np.abs(a - e).mean(axis=2)


def _crop_diff(actual_arr, expected_arr, inset=0.08):
    """Mean abs diff between decoded crop and re-rendered crop, inset to
    dodge H.264 edge bleed at the mask boundary."""
    return float(_crop_error_map(actual_arr, expected_arr, inset).mean())


# Localized-tamper layer, pinned from the measured noise floor of the native
# pipeline (320x180 and 1280x720, every in-range frame: at most one pixel per
# frame ever exceeds 45 mean-abs error in a clean encode, and none exceed 60).
# A mean-only crop statistic dilutes small forgeries into the noise budget;
# the pixel count is translation-invariant, so unlike a fixed grid it hands
# the attacker no alignment to straddle. Not parameterizable: nothing
# legitimate weakens it.
LOCALIZED_PIXEL_ERROR_THRESHOLD = 45.0
LOCALIZED_PIXEL_COUNT_BUDGET = 8


def verify_reference_render(project, mp4_path, truth_path, actor_id="pi",
                            max_expected_error=14.0, min_separation=1.05, pixel_stride=1):
    """Verify the complete single Pi reference rehearsal, never a truncated or partial take.

    Source bindings demonstrate internal consistency with the pinned Pi atlas, not
    independent source capture. The pixel test is a bounded comparison against a
    maximally different challenger plus a pinned localized-alteration pixel count,
    not a proof that all 16 cells are discriminable or that every sub-threshold
    alteration is detected. Multiple bound scenes, unsampled cues, tiny/occluded
    sprites and custom weaker tolerances are refused rather than given a
    complete-verification receipt.
    """
    from .render.software_3d import render_frame_pil

    require(type(pixel_stride) is int and pixel_stride == 1, "Full pixel coverage requires stride 1")
    require(isfinite(max_expected_error) and 0 < max_expected_error <= 14.0 and
            isfinite(min_separation) and min_separation >= 1.05, "Pixel thresholds cannot weaken the approved gate")
    validated = MovieProject.model_validate(project)
    project = validated.model_dump()
    fps = Fraction(project["fps"])
    cursor = 0.0
    bound_scenes = []
    for scene in project["scenes"]:
        require(scene["start_s"] == round(cursor, 3) and scene["fps"] == project["fps"],
                "Noncanonical project scene timing")
        cursor += float(scene["duration"])
        for aid, take in scene.get("expressions", {}).items():
            if take.get("reference_binding") is not None:
                bound_scenes.append((scene, aid, take["reference_binding"]))
    require(project["total_duration_s"] == round(cursor, 3), "Project duration differs from scene timeline")
    require(len(bound_scenes) == 1 and bound_scenes[0][1] == actor_id == "pi",
            "Complete verification currently requires exactly one Pi reference-bound scene")
    bound_scene, _, binding = bound_scenes[0]
    parsed = validate_source(binding["source_json"])
    cues, dur_ms = parsed["cues"], parsed["duration_ms"]
    scene_start_ms = round(bound_scene["start_s"] * 1000)
    timing = timing_report(parsed, project["fps"], scene_start_ms)
    require(not timing["unsampled_cue_indices"], "Reference has unsampled cues at requested frame rate")
    count = max(1, ceil(Fraction(str(project["total_duration_s"])) * fps))
    lines = [json.loads(line) for line in Path(truth_path).read_text(encoding="utf8").splitlines() if line.strip()]
    require(len(lines) == count + 1, "Truth coverage differs from complete project frame count")
    header, records = lines[0], lines[1:]
    require(header.get("schema") == "opencinema/renderer-truth-1" and header.get("project_id") == project["project_id"]
            and header.get("fps") == project["fps"] and header.get("frames") == count,
            "Truth header not bound to complete project timeline")
    require(all(r.get("frame") == i and isinstance(r.get("entities"), list) for i,r in enumerate(records)),
            "Truth frame indices missing or reordered")
    container = verify_container(mp4_path, fps, count)
    stream = _probe(mp4_path)["streams"][0]
    width, height = int(stream["width"]), int(stream["height"])
    require(header.get("width") == width and header.get("height") == height, "Truth dimensions differ from video")
    require(0 < width <= 3840 and 0 < height <= 2160, "Pixel verification requires at most UHD dimensions")
    stride = width * height * 3
    require(count * stride <= 2 * 1024**3, "Decoded reference exceeds the 2 GiB review budget; use a smaller complete rehearsal")
    ids = tuple(f"{row}{col}" for row in "ABCD" for col in range(1,5))
    used = sorted({c["cellId"] for c in cues})
    doctored = {cell: _doctored(project, bound_scene["id"], actor_id, cell, dur_ms) for cell in ids}
    has_titles = any(scene.get("screen_title") for scene in project["scenes"])
    flags = dict(width=width,height=height,show_hud=not has_titles,show_subtitles=not has_titles)
    challenger_of = {}
    exact, pixel_ok = 0, 0
    errors, separations, localized_counts = [], [], []
    # Decode to a temporary file rather than allocating the entire movie in RAM.
    with tempfile.TemporaryFile() as raw:
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(mp4_path), "-map", "0:v:0",
                        "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=raw, check=True)
        require(raw.tell() == count * stride, "Decoded pixel frame count differs")
        for i, record in enumerate(records):
            t = Fraction(i*1000,1)/fps - scene_start_ms
            if not 0 <= t < dur_ms:
                continue
            require(record.get("scene_id") == bound_scene["id"], f"Truth scene differs at frame {i}")
            expected = expected_cell_at(cues,t)
            entity = next((x for x in record["entities"] if x["id"] == actor_id),None)
            require(entity is not None and entity.get("expression") == expected, f"self-report mismatch frame {i}")
            gt = i/float(fps)
            expected_truth = {}
            expected_full = np.asarray(render_frame_pil(project,gt,ground_truth=expected_truth,**flags),dtype=np.uint8)
            observed = next((x for x in expected_truth["entities"] if x["id"] == actor_id),None)
            require(observed is not None and observed.get("expression") == expected,
                    f"Renderer expression disagrees with contract at frame {i}")
            for field in ("bbox_px","visible_pixels"):
                require(observed.get(field) == entity.get(field), f"Truth {field} differs from independent draw at frame {i}")
            bbox = observed.get("bbox_px")
            require(bbox is not None and observed.get("visible_pixels",0) >= 24, f"Insufficient pixel evidence at frame {i}")
            x0,y0,x1,y1 = bbox
            x0,y0=max(0,x0),max(0,y0); x1,y1=min(width,x1),min(height,y1)
            require(x1-x0 >= 10 and y1-y0 >=10, f"Insufficient pixel evidence at frame {i}")
            raw.seek(i*stride)
            actual = np.frombuffer(raw.read(stride),dtype=np.uint8).reshape(height,width,3)[y0:y1,x0:x1]
            expected_frame=expected_full[y0:y1,x0:x1]
            expected_err=_crop_diff(actual,expected_frame)
            if expected not in challenger_of:
                best, best_diff = None,-1.0
                # A maximally different used cell for stable comparisons; use all
                # 16 cells for the single-cell case instead of inventing a pass.
                for cell in (used if len(used)>1 else ids):
                    if cell == expected: continue
                    other=np.asarray(render_frame_pil(doctored[cell],gt,**flags),dtype=np.int16)[y0:y1,x0:x1]
                    diff=float(np.abs(expected_frame.astype(np.int16)-other).mean())
                    if diff>best_diff: best,best_diff=cell,diff
                challenger_of[expected]=best
            challenger=challenger_of[expected]
            challenger_frame=np.asarray(render_frame_pil(doctored[challenger],gt,**flags),dtype=np.uint8)[y0:y1,x0:x1]
            challenger_err=_crop_diff(actual,challenger_frame)
            separation=challenger_err/max(expected_err,1e-9)
            localized=int((_crop_error_map(actual,expected_frame)>LOCALIZED_PIXEL_ERROR_THRESHOLD).sum())
            require(expected_err<=max_expected_error and separation>=min_separation,
                    f"pixel verification failed: frame {i}, cell {expected}, error {expected_err:.3f}, separation {separation:.3f}")
            require(localized<LOCALIZED_PIXEL_COUNT_BUDGET,
                    f"localized pixel alteration at frame {i}: {localized} pixels diverge beyond "
                    f"{LOCALIZED_PIXEL_ERROR_THRESHOLD:.0f} mean-abs error inside the inset sprite crop")
            exact+=1;pixel_ok+=1
            errors.append(round(expected_err,3));separations.append(round(separation,3))
            localized_counts.append(localized)
    scheduled=ceil(Fraction(scene_start_ms+dur_ms,1000)*fps)-ceil(Fraction(scene_start_ms,1000)*fps)
    require(exact==pixel_ok==scheduled and exact>0,"Complete reference pixel coverage not established")
    return {"scope":"complete single Pi reference rehearsal; bounded comparison against a maximally different challenger plus localized-alteration inset-crop pixel count (threshold 45, budget 8); no source identity, unique-cell discrimination, sub-threshold alteration exclusion, speech or capture proof",
            "status":"complete-reference-pixel-coverage", "container":container,"timing":timing,
            "reference_sample_checks":exact,"reference_visible":exact,"pixel_checked_frames":exact,
            "pixel_verified_frames":pixel_ok,"pixel_error_max":max(errors),
            "pixel_error_median":sorted(errors)[len(errors)//2],"pixel_separation_min":min(separations),
            "pixel_localized_max_count":max(localized_counts),
            "pixel_localized_budget":LOCALIZED_PIXEL_COUNT_BUDGET,"used_cells":used}
