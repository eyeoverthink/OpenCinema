"""Package the pilot outputs and the tracked OpenCinema source using explicit inputs."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[2]
REVISIONS = (1, 2, 3)
FILES = [
    "atlas-verification.json", "board-reconciliation.json", "editor-verification.json",
    "commercial-poster.jpg", "editor.png", "pi-studio.png", "pi-business.json", "storefront.html",
    "Pi-Commercial - Performance.blend", "Pi-Commercial.glb", "Pi-Commercial.wav", "Pi-Commercial.cypher.json",
    "muse-native.json", "muse-native.mp4", "muse-native.truth.jsonl",
] + [
    name for revision in REVISIONS
    for name in (f"commercial-r{revision}.json", f"commercial-r{revision}.mp4", f"commercial-r{revision}.srt",
                 f"commercial-r{revision}.truth.jsonl", f"exam-r{revision}.json")
]


def package(folder, output):
    archive = subprocess.check_output(["git", "-C", str(ROOT), "archive", "--format=zip", "HEAD"])
    hashes = {}
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as target:
        def put(name, data):
            hashes[name] = hashlib.sha256(data).hexdigest()
            target.writestr(name, data)

        with zipfile.ZipFile(io.BytesIO(archive)) as source:
            for member in source.infolist():
                if not member.is_dir():
                    put("source/" + member.filename, source.read(member))
        all_paths = [folder / f for f in FILES]
        all_paths += [folder / "academy/learner/questions.json", folder / "academy/examiner/answers.json"]
        all_paths += [folder / f"academy/learner/still-{n:02}.png" for n in range(1, 7)]
        for path in all_paths:
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"Missing regular deliverable {path}")
            put("pilot/" + path.relative_to(folder).as_posix(), path.read_bytes())
        put("START HERE.md", b"""# Pi Commercial Studio
Open **pilot/storefront.html** to see the simulated business or play **pilot/commercial-r3.mp4**.
Open **pilot/commercial-r3.json** in the bundled OpenCinema build after installing its dependencies.
Read **source/pilot/README.md** for production, examination and the reusable brief.
The six learner images are in **pilot/academy/learner**. Keep **pilot/academy/examiner** with the examiner.
Technical passes and simulated credits apply to this exercise. Independent human sign-off is pending.
""")
        target.writestr("SHA256.json", json.dumps(hashes, indent=2))
    with zipfile.ZipFile(output) as verify:
        if verify.testzip() is not None or any(hashlib.sha256(verify.read(p)).hexdigest() != h for p,h in hashes.items()):
            raise ValueError("Package verification failed.")
    return len(hashes)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("folder", type=Path, default=Path("exports/pi-director"), nargs="?")
    cli.add_argument("--output", type=Path, default=Path("exports/Pi-Commercial-Studio.zip"))
    args = cli.parse_args()
    print(f"Verified {package(args.folder, args.output)} files in {args.output}.")
