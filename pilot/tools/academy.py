"""Export six labelled stills. Keep learner images and examiner labels in separate directories."""
import argparse
import json
from pathlib import Path
import subprocess

def build(folder, product_name="each visible carton"):
    folder = Path(folder)
    out = folder / "academy"
    learner = out / "learner"
    examiner = out / "examiner"
    learner.mkdir(parents=True, exist_ok=True)
    examiner.mkdir(parents=True, exist_ok=True)
    source = folder / "commercial-r3.truth.jsonl"
    meta, *frames = map(json.loads, source.read_text(encoding="utf8").splitlines())
    examples = []
    labels = []
    scenes = sorted({row["scene_id"] for row in frames})
    for scene in scenes:
        eligible = [row for row in frames if row["scene_id"] == scene]
        middle = eligible[len(eligible) // 2]
        selected = [eligible[len(eligible) // 3], middle]
        blinks = [row for row in eligible if any(e.get("expression") == "A3" and e["visible_pixels"] for e in row["entities"])]
        if blinks:
            selected[-1] = blinks[len(blinks) // 2]
        for row in selected:
            name = f"still-{len(examples) + 1:02d}"
            still = learner / f"{name}.png"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f'{row["time_s"]:.6f}', "-i",
                            str(folder / "commercial-r3.mp4"), "-frames:v", "1", str(still)], check=True)
            examples.append({"image": still.name, "questions": [
                "Is the fedora presenter visible? If so, are the eyes closed?",
                f"Mark the visible bounds of the presenter and {product_name}.",
                "When an entity is unobservable, answer unknown and explain why."
            ]})
            labels.append({"image": still.name, **row})
    (learner / "questions.json").write_text(json.dumps(examples, indent=2), encoding="utf8")
    (examiner / "answers.json").write_text(json.dumps({"source": meta, "answers": labels}, indent=2), encoding="utf8")
    print(f"Exported {len(examples)} aligned learner stills with examiner-only labels.")

if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("folder", type=Path, default=Path("exports/pi-director"), nargs="?")
    build(cli.parse_args().folder)
