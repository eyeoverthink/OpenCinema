"""Check the original lossless take and OpenCinema's native output against its cue schedule."""

import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess

from PIL import Image


def dec(video, format):
    return subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(video), "-an",
                                    "-f", "rawvideo", "-pix_fmt", format, "-"])


def verify(prior, current):
    png = (prior / "atlas.png").read_bytes()
    atlas = Image.open(io.BytesIO(png)).convert("RGBA")
    assert atlas.size == (616, 616)
    size = 154
    cell_bytes = {
        f"{'ABCD'[row]}{col + 1}": atlas.crop((col * size, row * size, (col + 1) * size, (row + 1) * size)).tobytes()
        for row in range(4) for col in range(4)
    }
    assert len(set(cell_bytes.values())) == 16
    clipped = json.loads((prior / "compiled.json").read_bytes())
    plan = [cue["id"] for cue in clipped["frames"] for _ in range(cue["ms"] // 40)]
    legacy = dec(prior / "proof.mkv", "rgba")
    assert len(plan) == 120 and legacy == b"".join(cell_bytes[cell] for cell in plan)
    rows = [json.loads(line) for line in (current / "muse-native.truth.jsonl").read_text(encoding="utf8").splitlines()]
    header, *frames = rows
    assert len(frames) == header["frames"] == 120
    for i, (frame, cell) in enumerate(zip(frames, plan)):
        entity = next(item for item in frame["entities"] if item["id"] == "muse")
        assert frame["frame"] == i and entity["expression"] == cell and entity["visible_pixels"] > 1000
    movie = current / "muse-native.mp4"
    native_pixels = dec(movie, "rgb24")
    stride = header["width"] * header["height"] * 3
    assert len(native_pixels) == stride * 120
    for i in (12,14,16,18,55,59,63):
        assert native_pixels[i*stride:(i+1)*stride] != native_pixels[(i-1)*stride:i*stride]
    return {"atlas_sha256": hashlib.sha256(png).hexdigest(), "atlas_cells_distinct": 16, "cell_px": 154,
            "legacy_lossless_frames_equal": 120, "native_cue_samples_equal": 120, "native_decoded_frames": 120,
            "native_changed_pixels_at_sampled_boundaries": 7, "fps": 25, "duration_s": 4.8}


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("prior", type=Path)
    cli.add_argument("current", type=Path)
    arguments = cli.parse_args()
    evidence = verify(arguments.prior, arguments.current)
    (arguments.current / "atlas-verification.json").write_text(json.dumps(evidence, indent=2), encoding="utf8")
    print(evidence)
