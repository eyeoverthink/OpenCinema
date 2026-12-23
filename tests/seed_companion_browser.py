"""Seed only a fresh, explicit OpenCinema browser-review scratch directory."""
import argparse
from pathlib import Path
from backend.opencinema.db import Database
from backend.opencinema.schema import normalize_scene_language

parser = argparse.ArgumentParser()
parser.add_argument("scratch", type=Path)
scratch = parser.parse_args().scratch.resolve()
scratch.mkdir(parents=True, exist_ok=False)
payload = (Path(__file__).resolve().parents[1] / "pilot/assets/pi-gait-v2-reference.json").read_text(encoding="utf-8")
db = Database(scratch / "audit.db")
for pid in ("chill-b-audit-gait", "chill-b-audit-other"):
    scene = {"id": "S01", "duration": 10.0, "camera": {"target": "pi"}}
    if pid.endswith("gait"):
        scene["movements"] = {"pi": {"payload": payload, "reference_binding": {"actor_id": "pi", "scene_id": "S01"}}}
    raw = {"schema_version": "opencinema/v1", "project_id": pid, "title": pid, "fps": 25,
           "characters": [{"id": "pi", "name": "Pi", "base_position": [0, 0, -1.3]}], "scenes": [scene]}
    db.save_project(normalize_scene_language(raw).model_dump(mode="json"))
