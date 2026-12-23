"""Read-only examiner. Compares decoded deliverables against a brief and frozen thresholds."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import numpy as np


def digest(data):
    return hashlib.sha256(data).hexdigest()


def probe(movie):
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-count_frames", "-show_streams", "-of", "json", str(movie)
    ]))["streams"]


def examine(folder, revision, brief):
    if brief.get("schema") == "pi-commercial-brief/2":
        from product_exam import examine_product
        return examine_product(folder, revision, brief)
    stem = f"commercial-r{revision}"
    project_path = folder / f"{stem}.json"
    movie = folder / f"{stem}.mp4"
    project = json.loads(project_path.read_bytes())
    truth = folder / f"{stem}.truth.jsonl"
    header, *frames = map(json.loads, truth.read_text(encoding="utf-8").splitlines())
    video, audio, *_ = probe(movie)
    cuts = project["scenes"]
    fps = header["fps"]
    count = int(video["nb_read_frames"])
    measurements = {}
    for scene in cuts:
        samples = [frame for frame in frames if frame["scene_id"] == scene["id"]]
        presented = [entity for f in samples for entity in f["entities"] if entity["id"] == "pi"]
        product = [entity for f in samples for entity in f["entities"] if entity["id"].startswith("box-")]
        measurements[scene["id"]] = {
            "frames": len(samples),
            "pi_visible_samples": sum(entity["visible_pixels"] >= 1500 for entity in presented),
            "visible_expressions": sorted({entity["expression"] for entity in presented if entity["visible_pixels"] > 0}),
            "visible_product_samples": sum(entity["visible_pixels"] >= 200 for entity in product),
        }
    wav = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(movie), "-vn", "-ac", "1",
                                   "-ar", "8000", "-f", "s16le", "-"])
    pcm = np.frombuffer(wav, dtype="<i2").astype(float) / 32768
    rms = float(np.sqrt(np.mean(pcm ** 2)))
    sample_time = cuts[-1]["start_s"] + min(1, cuts[-1]["duration"] / 2)
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-ss", str(sample_time), "-i", str(movie),
                                   "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
    pixels = np.frombuffer(raw, dtype=np.uint8).reshape(video["height"], video["width"], 3)
    # Final CTA goes in the lower left band. Measure its copper foreground in the decoded film.
    region = pixels[round(video["height"]*.75):round(video["height"]*.83), :round(video["width"]*.43)].astype(int)
    cta_pixels = int(((region[:,:,0] > 150) & (region[:,:,0] > region[:,:,1] + 20)).sum())
    show = measurements[cuts[0]["id"]]
    checks = {
        "widescreen_mp4_with_audio": (video["codec_name"], audio["codec_name"], video["width"], video["height"]) == ("h264","aac",1280,720),
        "duration_12_to_20_seconds": 12 <= float(video["duration"]) <= 20,
        "frame_and_audio_timing": count == header["frames"] == len(frames) and abs(float(video["duration"]) - float(audio["duration"])) <= 1 / fps,
        "audible_track": rms > .025,
        "visible_host_and_speech": show["pi_visible_samples"] >= int(.9 * show["frames"]) and len(set(show["visible_expressions"]) & {"D1", "D2", "D3", "D4"}) >= 3,
        "visible_product": measurements[cuts[1]["id"]]["visible_product_samples"] >= measurements[cuts[1]["id"]]["frames"],
        "brand_and_offer": cuts[0]["screen_title"]["brand"].casefold() == brief["client"].casefold() and "tasting box" in cuts[1]["screen_title"]["headline"].casefold(),
        "usable_call_to_action": cuts[-1]["screen_title"]["action"] == brief["call_to_action"] and measurements[cuts[-1]["id"]]["frames"] / fps >= 2.5 and cta_pixels >= 50,
    }
    return {
        "schema": "creative-academy/commercial-exam-1",
        "reviewer": "Read-only automated examiner",
        "project": project["project_id"], "movie_sha256": digest(movie.read_bytes()),
        "project_sha256": digest(project_path.read_bytes()), "truth_sha256": digest(truth.read_bytes()),
        "verdict": "pass" if all(checks.values()) else "revise",
        "checks": checks, "revision": revision,
        "observed": {"frames": count, "duration_s": float(video["duration"]), "audio_rms": round(rms,4),
                     "cta_pixels": cta_pixels, "scenes": measurements},
        "customer_evaluation": {"status": "simulated", "decision": "ready for portfolio review" if all(checks.values()) else "revision requested"},
    }


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("folder", type=Path)
    cli.add_argument("revision", type=int, choices=(1, 2, 3))
    cli.add_argument("--brief", type=Path, default=Path("pilot/brief.json"))
    args = cli.parse_args()
    report = examine(args.folder, args.revision, json.loads(args.brief.read_bytes()))
    (args.folder / f"exam-r{args.revision}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))
    sys.exit(0 if report["verdict"] == "pass" else 1)


if __name__ == "__main__":
    main()
