"""Build an editable OpenCinema project and render both examination revisions."""
import argparse
import base64
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from opencinema.expression import cell_at
from opencinema.schema import normalize_scene_language, check_project_id
from opencinema.render.compositor import render_project_mp4


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def put(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def asset(path, mime):
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def block(id, name, position, size, color, *, rotation=0, glow=.12):
    return {
        "id": id, "name": name, "geometry": "box", "position": position,
        "scale": size, "rotation": [0, rotation, 0], "material": {
            "color": color, "emissive": color, "emissive_intensity": glow,
        },
        "physics": {"dynamic": False, "bob_amplitude": 0},
    }


def expressive_cypher(take):
    total = math.ceil(take["duration"] / 20) * 20
    cues = []
    for ms in range(0, total, 20):
        distance = min((abs(ms - at) for at in take["speech"]["blinks"]), default=1000)
        cell = "A3" if distance <= 40 else "A2" if distance <= 80 else cell_at(take["code"], ms)
        if cues and cues[-1][0] == cell and cues[-1][1] < 10000:
            cues[-1][1] += 20
        else:
            cues.append([cell, 20])
    return " ".join(f"{cell}:{duration}" for cell, duration in cues)


def commercial(brief, voices, atlas, revision):
    brand = brief["client"]
    pi = {
        "id": "pi", "name": "Pi", "role": "Commercial director and presenter",
        "appearance": "Fedora, trimmed goatee, warm brown complexion",
        "wardrobe": "Charcoal fedora", "voice": "Microsoft David Desktop",
        "base_position": [.85 if revision >= 2 else 1.03, 0.0, 0.10],
        "expression_atlas": {"png": atlas, "height_m": 1.95 if revision >= 2 else 2.1, "center_y_m": 1.62},
    }
    objects = [
        block("wall", "Forest green cyclorama", [-.16, 1.6, -1.55], [12, 5.3, .08], "#384f45"),
        block("plinth", "Warm wood tasting table", [1.16, .28, .40], [2.20, .78, 1], "#825342"),
        block("box-dark", "Dark roast carton", [1.8, 1.00, .31], [.34, .66, .31], "#426350", rotation=-.18),
        block("box-gold", "Medium roast carton", [1.08, .90, .73], [.36, .58, .23], "#f5bc78", rotation=.09),
        block("box-copper", "Light roast carton", [1.50, .94, .52], [.35, .62, .28], "#a45741", rotation=-.04),
        block("band-dark", "Dark carton label", [1.77, .96, .467], [.25, .19, .025], "#e1c5a3", rotation=-.18),
        block("band-gold", "Medium carton label", [1.091, .88, .858], [.254, .22, .025], "#375045", rotation=.09),
        block("band-copper", "Light carton label", [1.493, .94, .668], [.26, .23, .025], "#f3dbc2", rotation=-.04),
    ]
    if revision >= 3:
        for prop in objects:
            if prop["id"].startswith(("box-", "band-")):
                prop["position"][0] -= .19
            if prop["id"] == "plinth":
                prop["position"][0] = 1.0
                prop["scale"][0] = 1.8
    for index in range(6):
        objects.append(block(f"slat-{index}", "Set slat", [-1.74 + index * .54, 1.7, -1.37],
                             [.045, 3.6, .055], "#ac7757", glow=.22))
    objects.append(block("pack-shot-aim", "Pack shot camera aim", [-.19, 1.02, -1.67], [.01, .01, .01], "#243329"))
    scenes = []
    for index, scene in enumerate(brief["script"]):
        voiced = voices[scene["id"]]
        duration = math.ceil((voiced["take"]["duration"] + 250) / 40) / 25
        title = {
            "brand": brand.upper(),
            "headline": scene["headline"],
            "detail": scene["detail"],
            "action": brief["call_to_action"] if revision >= 2 and index == len(brief["script"]) - 1 else "",
        }
        camera = {"target": "wall", "lens": [54, 68, 53][index], "move_id": ["static_shot", "dolly_in", "static_shot"][index]}
        if revision >= 2:
            camera = {"target": "pack-shot-aim" if index == 1 else "wall", "lens": [31, 26, 29][index], "move_id": "static_shot"}
        cues = expressive_cypher(voiced["take"]) if revision >= 2 else voiced["take"]["code"]
        scenes.append({
            "id": scene["id"], "scene": ("Meet the roaster", "The tasting box", "Find the stall")[index],
            "duration": duration,
            "world": {"environment": "noir_studio", "volumetric_fog": False},
            "characters": [{"id": "pi", "action": "present", "emotion": "warm"}] if index != 1 else [],
            "camera": camera,
            "lighting": {"style": "warm window key", "key_intensity": 6.2, "ambient_intensity": 1.4,
                         "rim_intensity": 3.8, "key_pos": [2.1, 5.1, 5.2]},
            "speaker_id": "pi", "dialogue": scene["line"],
            "voice_wav": voiced["voice_wav"], "screen_title": title,
            "expressions": {"pi": {"cypher": cues}} if index != 1 else {},
        })
    return normalize_scene_language({
        "schema_version": "opencinema/v1", "project_id": check_project_id(f'{brief["id"]}-r{revision}'),
        "title": f"{brand} | A slower cup", "logline": brief["offer"], "fps": 25, "resolution": "720p",
        "grade_preset": "neutral_rec709", "characters": [pi], "objects": objects, "scenes": scenes,
    })


def proof(root, exports):
    compiled = load(ROOT / "data/pilot/nano10-compiled.json")
    data = normalize_scene_language({
        "schema_version": "opencinema/v1", "project_id": "nano-atlas-native",
        "title": "Nano expression interoperability", "fps": 25,
        "characters": [{"id": "muse", "name": "Muse", "base_position": [0, 0, 0],
                        "expression_atlas": {"png": asset(root / "assets/muse-154.png", "image/png"), "height_m": 2, "center_y_m": 1.47}}],
        "scenes": [{"id": "S01", "scene": "Supplied Muse atlas", "world": {"environment": "noir_studio"},
                    "duration": 4.8, "camera": {"target": "muse", "lens": 48, "move_id": "static_shot"},
                    "expressions": {"muse": {"cypher": compiled["code"]}}}],
        "objects": [block("proof-backdrop", "Neutral backing", [0, 1.6, -1.5], [10, 6, .1], "#5a5e5a")],
    }).model_dump(mode="json")
    put(exports / "muse-native.json", data)
    return render_project_mp4(data, width=640, height=360, out_filename="muse-native.mp4",
                              exports_dir=exports, ground_truth=True, enable_tts=False)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--brief", type=Path, default=ROOT / "pilot/brief.json")
    parser.add_argument("--voices", type=Path, default=ROOT / "data/pilot/voice.json")
    parser.add_argument("--out", type=Path, default=ROOT / "exports/pi-pilot")
    parser.add_argument("--revision", type=int, choices=(1, 2, 3), default=3)
    parser.add_argument("--proof", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.proof:
        print(proof(ROOT / "pilot", args.out))
        return
    p = commercial(load(args.brief), load(args.voices), asset(ROOT / "pilot/assets/pi-256.png", "image/png"), args.revision)
    if not p.validation["valid"]:
        raise ValueError(p.validation["errors"])
    movie = p.model_dump(mode="json")
    put(args.out / f"commercial-r{args.revision}.json", movie)
    render = render_project_mp4(movie, width=1280, height=720, out_filename=f"commercial-r{args.revision}.mp4",
                                exports_dir=args.out, ground_truth=True, enable_tts=False)
    print(json.dumps(render))


if __name__ == "__main__":
    main()
