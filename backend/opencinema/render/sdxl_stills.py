"""
SDXL stills engine: real-looking frames for OpenCinema, painted locally by ComfyUI.

Each scene gets one SDXL painting from its description, place and lighting. The scene's camera
move (from the 46-move vault) becomes motion over that painting: push-ins, pulls, pans, crane
rises, drone moves. Scenes cross-fade, and dialogue appears as subtitles. The Critic checks each
painting and repaints a too-dark or flat one with a new seed.

This is moving stills (the classic trailer look), not animated video: nothing in the picture
moves on its own. Characters can look different between scenes, because each painting is new.
"""

from __future__ import annotations

import base64
import io
import json
import math
import os
import re
import time
import uuid
import zlib
from dataclasses import dataclass, field
from typing import Any

import httpx
import numpy as np
from PIL import Image, ImageDraw

from ..config import COMFYUI_BASE_URL, OLLAMA_BASE_URL
from .software_3d import _get_font

SDXL_CHECKPOINT = os.environ.get("OPENCINEMA_SDXL_CHECKPOINT", "sd_xl_base_1.0.safetensors")
PAINT_W, PAINT_H = 1344, 768  # an SDXL-native 16:9-ish size (1.75:1)
STYLE = ("cinematic film still, anamorphic lens, 35mm film grain, dramatic volumetric lighting, "
         "highly detailed, professional color grading, movie trailer shot")
NEGATIVE = ("text, letters, watermark, logo, subtitles, cartoon, anime, sketch, low quality, blurry, "
            "jpeg artifacts, deformed, disfigured, extra limbs, low-poly, simple shapes, boxes, plain background")
CROSSFADE_S = 0.5


class PaintError(RuntimeError):
    """ComfyUI isn't reachable, the SDXL checkpoint is missing, or a painting failed."""


# ── ComfyUI ───────────────────────────────────────────────────────────────────

def sdxl_available(base_url: str = COMFYUI_BASE_URL) -> dict[str, Any]:
    """Whether ComfyUI answers and has the SDXL checkpoint, without painting anything."""
    try:
        with httpx.Client(timeout=4.0) as c:
            names = c.get(f"{base_url}/object_info/CheckpointLoaderSimple").json()["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"][0]
    except Exception as exc:  # noqa: BLE001 - any failure means "not available"
        return {"available": False, "reason": f"ComfyUI not reachable at {base_url} ({type(exc).__name__})"}
    if SDXL_CHECKPOINT not in names:
        return {"available": False, "reason": f"ComfyUI has no {SDXL_CHECKPOINT} (it has: {', '.join(names[:5]) or 'none'})"}
    return {"available": True, "checkpoint": SDXL_CHECKPOINT, "base_url": base_url}


def _graph(prompt: str, negative: str, seed: int, steps: int, width: int, height: int, prefix: str) -> dict[str, Any]:
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": SDXL_CHECKPOINT}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["1", 1]}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["1", 1]}},
        "4": {"class_type": "EmptyLatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}},
        "5": {"class_type": "KSampler", "inputs": {
            "model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0], "latent_image": ["4", 0],
            "seed": int(seed) % (2**63), "steps": int(steps), "cfg": 6.5, "sampler_name": "dpmpp_2m",
            "scheduler": "karras", "denoise": 1.0}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": prefix}},
    }


def free_ollama_vram(base_url: str = OLLAMA_BASE_URL) -> list[str]:
    """Ask Ollama to unload its models: the crew is done writing, and SDXL needs the 8 GB card."""
    freed = []
    try:
        with httpx.Client(timeout=10.0) as c:
            for m in c.get(f"{base_url}/api/ps").json().get("models", []):
                c.post(f"{base_url}/api/generate", json={"model": m["name"], "keep_alive": 0})
                freed.append(m["name"])
    except Exception:  # noqa: BLE001 - Ollama may not be running; painting can still work
        pass
    return freed


def paint(prompt: str, negative: str = NEGATIVE, seed: int = 0, steps: int = 28, width: int = PAINT_W, height: int = PAINT_H,
          base_url: str = COMFYUI_BASE_URL, timeout_s: float = 600.0) -> Image.Image:
    """One SDXL painting through ComfyUI's API: queue, wait for its history, fetch the image."""
    prefix = f"opencinema_{uuid.uuid4().hex[:8]}"
    try:
        with httpx.Client(timeout=30.0) as c:
            r = c.post(f"{base_url}/prompt", json={"prompt": _graph(prompt, negative, seed, steps, width, height, prefix), "client_id": prefix})
            if r.status_code != 200:
                raise PaintError(f"ComfyUI refused the painting: {r.text[:300]}")
            pid = r.json()["prompt_id"]
            deadline = time.monotonic() + timeout_s
            while time.monotonic() < deadline:
                h = c.get(f"{base_url}/history/{pid}").json().get(pid)
                if h:
                    status = h.get("status", {})
                    if status.get("status_str") == "error":
                        msgs = [m for m in status.get("messages", []) if m and m[0] == "execution_error"]
                        detail = msgs[0][1].get("exception_message", "") if msgs else "unknown error"
                        raise PaintError(f"ComfyUI failed: {str(detail)[:300]}")
                    images = [im for out in h.get("outputs", {}).values() for im in out.get("images", [])]
                    if images:
                        im = images[0]
                        data = c.get(f"{base_url}/view", params={"filename": im["filename"], "subfolder": im.get("subfolder", ""), "type": im.get("type", "output")}).content
                        return Image.open(io.BytesIO(data)).convert("RGB")
                time.sleep(1.0)
    except httpx.HTTPError as exc:
        raise PaintError(f"ComfyUI not reachable at {base_url}: {exc}") from exc
    raise PaintError(f"ComfyUI didn't finish the painting within {timeout_s:.0f} s.")


# ── prompts and the Critic ────────────────────────────────────────────────────

# What each world looks like, said first in the prompt (CLIP weighs the start most), what must not
# appear, and the question the vision Critic asks. Without this, "deep ocean" at the end of a prompt
# made SDXL paint the sea from above: ships on waves, beaches, no water around the subject.
ENV_LOOK: dict[str, dict[str, Any]] = {
    "deep_ocean": {
        "lead": "underwater photograph deep beneath the ocean surface, fully submerged, dark blue water, "
                "drifting particles, faint shafts of light from far above",
        "negative": "sky, clouds, sun, beach, shoreline, dry sand, ocean waves, water surface, above water, horizon, boat deck",
        "check": ("underwater", "Is this picture taken underwater, beneath the water surface (not at a beach and not above the waves)?",
                  "not underwater"),
        "emphasis": "(underwater scene, fully submerged, no sky:1.4)",
    },
    "desert_monolith": {
        "lead": "vast desert landscape, wind-carved sand dunes",
        "negative": "ocean, sea, snow, forest, city",
        "check": ("desert", "Is this a desert landscape?", "not a desert"),
        "emphasis": "(desert, sand dunes:1.4)",
    },
    "cyber_rooftop": {
        "lead": "neon-lit city rooftop at night, cyberpunk skyline",
        "negative": "forest, ocean, desert, daylight countryside",
        "check": ("rooftop", "Is this a city rooftop or city skyline at night?", "not a city rooftop"),
        "emphasis": "(neon city rooftop at night:1.4)",
    },
    "scifi_observatory": {
        "lead": "inside a futuristic observatory, giant telescope, starfield through an open dome",
        "negative": "forest, ocean, beach, desert",
        "check": ("observatory", "Is this the inside of an observatory or a futuristic science facility?", "not an observatory"),
        "emphasis": "(futuristic observatory interior:1.4)",
    },
    "noir_studio": {
        "lead": "black-and-white 1940s film noir interior, venetian blind shadows",
        "negative": "bright colors, daylight landscape",
        "check": ("noir", "Is this a dark black-and-white film noir style interior?", "not film noir"),
        "emphasis": "(black and white film noir:1.4)",
    },
}
PEOPLE_CHECK = ("people", "Is at least one person, such as a diver or an explorer, clearly visible?", "no people")
_NUMBERS = ["", "a", "two", "three", "four", "five"]
_THEY = re.compile(r"\b(they|their|them|we|our|us)\b", re.I)


def _env(scene: dict[str, Any]) -> str:
    return str((scene.get("world", {}) or {}).get("environment", ""))


def cast_in_scene(scene: dict[str, Any], project: dict[str, Any]) -> list[dict[str, Any]]:
    """Who is in the shot: cast named in the description or the scene's actions, or everyone for "they"."""
    cast = [c for c in project.get("characters", []) or [] if c.get("name")]
    desc = str(scene.get("scene_description", ""))
    text = " ".join([desc] + [str(b.get("action", "")) for b in scene.get("characters", []) or []])
    named = [c for c in cast if re.search(rf"\b{re.escape(str(c['name']))}\b", text, re.I)]
    if not named and _THEY.search(desc):
        named = cast
    return named


def _people_phrase(people: list[dict[str, Any]]) -> str:
    if not people:
        return ""
    role = str(people[0].get("role") or "explorer").lower()
    look = str(people[0].get("appearance") or people[0].get("wardrobe") or "")
    look = look.split(" in ", 1)[1] if " in " in look else look
    n = len(people)
    who = f"{_NUMBERS[n] if n < len(_NUMBERS) else n} {role}{'s' if n > 1 else ''}"
    return f"{who} in {look}".strip() if look else who


def scene_checks(scene: dict[str, Any], project: dict[str, Any]) -> list[tuple[str, str]]:
    """The yes/no questions the vision Critic asks about this scene's painting."""
    checks = []
    look = ENV_LOOK.get(_env(scene))
    if look:
        checks.append(look["check"][:2])
    if cast_in_scene(scene, project):
        checks.append(PEOPLE_CHECK[:2])
    return checks


def _issue_labels() -> dict[str, str]:
    labels = {key: label for look in ENV_LOOK.values() for key, _, label in [look["check"]]}
    labels[PEOPLE_CHECK[0]] = PEOPLE_CHECK[2]
    return labels


def scene_prompt(scene: dict[str, Any], project: dict[str, Any], emphasis: set[str] | frozenset[str] = frozenset()) -> str:
    """SDXL prompt: the world's look first, then the action, the cast as they look, place and light.
    `emphasis` holds the vision Critic's issues from an earlier try; each one is pushed to the front, weighted."""
    env = _env(scene)
    look = ENV_LOOK.get(env, {})
    people = cast_in_scene(scene, project)
    heading = str(scene.get("scene", "")).replace("INT.", "interior,").replace("EXT.", "exterior,").replace(" - ", ", ")
    if re.fullmatch(r"\s*(scene\s*)?\d+\s*", heading, re.I):
        heading = ""  # a bare scene number is not a place
    desc = " ".join(str(scene.get("scene_description", "")).split())
    # the whole action, not just its first sentence: the subject is often in the second one
    first = desc[:260].rstrip(" .,") if desc else ""
    light = scene.get("lighting", {}) or {}
    mood = f"{light.get('style', 'cinematic')} lighting"
    front = []
    labels = _issue_labels()
    if look and labels.get(look["check"][0]) in emphasis:
        front.append(look["emphasis"])
    if people and PEOPLE_CHECK[2] in emphasis:
        front.append(f"({_people_phrase(people)}:1.3)")
    place = look.get("lead") or env.replace("_", " ")
    parts = [p for p in (*front, place, first, _people_phrase(people), heading.lower(), mood, STYLE) if p]
    return ", ".join(parts)


def scene_negative(scene: dict[str, Any]) -> str:
    extra = ENV_LOOK.get(_env(scene), {}).get("negative", "")
    return f"{NEGATIVE}, {extra}" if extra else NEGATIVE


# ── the vision Critic: a local model looks at the painting ────────────────────

VISION_MODEL = os.environ.get("OPENCINEMA_VISION_MODEL", "qwen3-vl:4b")


def vision_available(base_url: str = OLLAMA_BASE_URL, model: str = VISION_MODEL) -> bool:
    try:
        with httpx.Client(timeout=4.0) as c:
            names = {m.get("name") for m in c.get(f"{base_url}/api/tags").json().get("models", [])}
    except Exception:  # noqa: BLE001
        return False
    return model in names


def vision_check(img: Image.Image, scene: dict[str, Any], project: dict[str, Any],
                 base_url: str = OLLAMA_BASE_URL, model: str = VISION_MODEL) -> dict[str, Any]:
    """Ask the local vision model the scene's yes/no questions. Never blocks a render: if the model
    isn't there, the result says so and the pixel Critic's verdict stands."""
    checks = scene_checks(scene, project)
    if not checks:
        return {"available": True, "issues": [], "answers": {}}
    small = img.convert("RGB")
    small.thumbnail((768, 768))
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=85)
    question = ("Look at the picture and answer each question with true or false. Judge only what is visible.\n"
                + "\n".join(f"{k}: {q}" for k, q in checks))
    schema = {"type": "object", "properties": {k: {"type": "boolean"} for k, _ in checks}, "required": [k for k, _ in checks]}
    try:
        with httpx.Client(timeout=180.0) as c:
            r = c.post(f"{base_url}/api/chat", json={
                "model": model, "stream": False, "think": False, "format": schema, "options": {"temperature": 0},
                "messages": [{"role": "user", "content": question, "images": [base64.b64encode(buf.getvalue()).decode()]}]})
            r.raise_for_status()
            answers = json.loads(r.json()["message"]["content"])
    except Exception as exc:  # noqa: BLE001 - no vision model: say so, don't fail the film
        return {"available": False, "issues": [], "answers": {}, "error": f"{type(exc).__name__}: {str(exc)[:160]}"}
    labels = _issue_labels()
    issues = [labels[k] for k, _ in checks if answers.get(k) is not True]
    return {"available": True, "issues": issues, "answers": {k: answers.get(k) for k, _ in checks}}


def free_comfy_vram(base_url: str = COMFYUI_BASE_URL) -> bool:
    """Ask ComfyUI to unload SDXL so the vision model fits on the same 8 GB card."""
    try:
        with httpx.Client(timeout=30.0) as c:
            return c.post(f"{base_url}/free", json={"unload_models": True, "free_memory": True}).status_code == 200
    except Exception:  # noqa: BLE001
        return False


def critique(img: Image.Image) -> dict[str, Any]:
    """Too dark, blown out, or flat (one colour): the things that ruin a trailer shot."""
    a = np.asarray(img.convert("L"), dtype=np.float32) / 255.0
    mean, std = float(a.mean()), float(a.std())
    issues = []
    if mean < 0.06:
        issues.append("too dark")
    if mean > 0.92:
        issues.append("blown out")
    if std < 0.04:
        issues.append("flat, no contrast")
    return {"mean_luma": round(mean, 3), "contrast": round(std, 3), "issues": issues, "ok": not issues}


@dataclass
class PaintedScene:
    scene_id: str
    start: float
    duration: float
    move: str
    dialogue: str
    image: Image.Image
    prompt: str
    seed: int
    critic: list[dict[str, Any]] = field(default_factory=list)


def paint_scenes(project: dict[str, Any], steps: int = 28, base_seed: int | None = None, max_tries: int = 3) -> list[PaintedScene]:
    """Paint every scene, then let the Critics look: pixels (dark, blown out, flat) and the local vision
    model (does it show the scene's world and its cast?). Failed scenes are repainted with the missing
    thing weighted at the front of the prompt and a new seed. SDXL and the vision model take turns on
    the GPU, in batches, so an 8 GB card holds only one of them at a time."""
    avail = sdxl_available()
    if not avail["available"]:
        raise PaintError(avail["reason"])
    # A stable seed per project (hash() changes every run): the same project paints the same way.
    base = int(base_seed if base_seed is not None else zlib.crc32(str(project.get("project_id", "")).encode()) % 10_000_000)
    scenes = project.get("scenes", [])
    state = [{"tries": [], "best": None, "emphasis": set()} for _ in scenes]
    pending = list(range(len(scenes)))
    for attempt in range(max_tries):
        free_ollama_vram()
        fresh = {}
        for i in pending:
            sc = scenes[i]
            prompt = scene_prompt(sc, project, frozenset(state[i]["emphasis"]))
            seed = base + i * 1000 + attempt
            img = paint(prompt, negative=scene_negative(sc), seed=seed, steps=steps)
            fresh[i] = (img, {"seed": seed, "prompt": prompt, **critique(img)})
        if any(fresh[i][1]["ok"] and scene_checks(scenes[i], project) for i in pending):
            free_comfy_vram()  # SDXL out of the card before the vision model loads
        still = []
        for i in pending:
            img, entry = fresh[i]
            checks = scene_checks(scenes[i], project)
            # verified: True = the vision model looked; False = it should have but couldn't (or the pixel
            # check failed first); None = nothing to ask about this world. Vision fails open, so a render
            # still finishes, but the report never passes an unchecked scene off as checked.
            entry["verified"] = False if checks else None
            if entry["ok"] and checks:
                v = vision_check(img, scenes[i], project)
                entry["verified"] = bool(v["available"])
                entry["vision"] = v.get("answers", {}) if v["available"] else f"unavailable ({v.get('error', 'no model')})"
                entry["issues"] = entry["issues"] + v["issues"]
                entry["ok"] = not entry["issues"]
                state[i]["emphasis"] |= set(v["issues"])
            state[i]["tries"].append(entry)
            best = state[i]["best"]
            if best is None or len(entry["issues"]) <= len(best[1]["issues"]):
                state[i]["best"] = (img, entry)
            if not entry["ok"]:
                still.append(i)
        pending = still
        if not pending:
            break
    free_ollama_vram()  # the vision model is done; give the card back
    out = []
    for i, sc in enumerate(scenes):
        img, chosen = state[i]["best"]
        chosen["chosen"] = True
        out.append(PaintedScene(sc.get("id", f"S{i+1:02d}"), float(sc.get("start_s", 0)), float(sc.get("duration", 5)),
                                str((sc.get("camera") or {}).get("move_id") or "dolly_in"), str(sc.get("dialogue", "")),
                                img, chosen["prompt"], chosen["seed"], state[i]["tries"]))
    return out


# ── camera moves as motion over a still ───────────────────────────────────────

def _ease(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def camera_window(move: str, t: float) -> tuple[float, float, float]:
    """(zoom, centre x, centre y) over the painting at time t in 0..1, from the move's name."""
    m = move.lower()
    e = _ease(t)
    lerp = lambda a, b: a + (b - a) * e  # noqa: E731
    if any(k in m for k in ("dolly_out", "pull", "zoom_out", "reveal", "retreat")):
        return lerp(1.25, 1.0), 0.5, 0.5
    if "drone" in m or "aerial" in m or "flyover" in m:
        return lerp(1.0, 1.2), 0.5, lerp(0.56, 0.44)
    if any(k in m for k in ("crane", "pedestal", "boom", "jib", "tilt", "rise")):
        return 1.14, 0.5, lerp(0.6, 0.4)
    if any(k in m for k in ("orbit", "arc", "circle")):
        return lerp(1.06, 1.16), lerp(0.44, 0.56), 0.5
    if any(k in m for k in ("truck", "track", "pan", "slide", "lateral", "crab")):
        a, b = (0.6, 0.4) if "left" in m else (0.4, 0.6)
        return 1.14, lerp(a, b), 0.5
    if any(k in m for k in ("static", "lock", "still", "tripod")):
        return lerp(1.0, 1.04), 0.5, 0.5
    if any(k in m for k in ("crash", "snap", "whip")):
        return lerp(1.0, 1.45), 0.5, 0.48
    # dolly_in, push_in, zoom_in, creep and everything else: a slow push
    return lerp(1.0, 1.22), 0.5, 0.5


def view(img: Image.Image, move: str, t: float, width: int, height: int) -> Image.Image:
    zoom, cx, cy = camera_window(move, t)
    W, H = img.size
    target = width / height
    # the largest window of the output's aspect that fits the painting, shrunk by the zoom
    if W / H > target:
        vh = H / zoom
        vw = vh * target
    else:
        vw = W / zoom
        vh = vw / target
    x0 = min(max(cx * W - vw / 2, 0), W - vw)
    y0 = min(max(cy * H - vh / 2, 0), H - vh)
    return img.resize((width, height), Image.LANCZOS, box=(x0, y0, x0 + vw, y0 + vh))


class StillsRenderer:
    """Frame source with the same shape as render_frame_pil: (project, t) -> image."""

    def __init__(self, scenes: list[PaintedScene], width: int, height: int):
        self.scenes = sorted(scenes, key=lambda s: s.start)
        self.width, self.height = width, height

    def _scene_at(self, t: float) -> int:
        idx = 0
        for i, s in enumerate(self.scenes):
            if t >= s.start:
                idx = i
        return idx

    def frame(self, t: float, subtitles: bool = True) -> Image.Image:
        i = self._scene_at(t)
        s = self.scenes[i]
        local = (t - s.start) / max(s.duration, 1e-6)
        img = view(s.image, s.move, local, self.width, self.height)
        # cross-fade into the next scene over its first moments
        if i + 1 < len(self.scenes):
            nxt = self.scenes[i + 1]
            to_end = nxt.start - t
            if 0 <= to_end < CROSSFADE_S:
                b = view(nxt.image, nxt.move, 0.0, self.width, self.height)
                img = Image.blend(img, b, 1 - to_end / CROSSFADE_S)
        return self._overlay(img, s.dialogue if subtitles else "")

    def _overlay(self, img: Image.Image, dialogue: str) -> Image.Image:
        bar = max(14, int(self.height * 0.065))
        d = ImageDraw.Draw(img, "RGBA")
        d.rectangle((0, 0, self.width, bar), fill=(0, 0, 0, 255))
        d.rectangle((0, self.height - bar, self.width, self.height), fill=(0, 0, 0, 255))
        if dialogue:
            font = _get_font(max(11, int(self.height * 0.034)))
            txt = dialogue.strip()
            maxw = int(self.width * 0.86)
            words, lines, cur = txt.split(), [], ""
            for w in words:
                trial = (cur + " " + w).strip()
                if d.textbbox((0, 0), trial, font=font)[2] > maxw and cur:
                    lines.append(cur)
                    cur = w
                else:
                    cur = trial
            lines.append(cur)
            line_h = int(self.height * 0.045)
            y = self.height - bar - line_h * len(lines) - int(self.height * 0.02)
            for ln in lines[-2:] if len(lines) > 2 else lines:
                tw = d.textbbox((0, 0), ln, font=font)[2]
                x = (self.width - tw) // 2
                for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
                    d.text((x + dx, y + dy), ln, fill=(0, 0, 0, 220), font=font)
                d.text((x, y), ln, fill=(250, 250, 250, 255), font=font)
                y += line_h
        return img


def reports(scenes: list[PaintedScene]) -> list[dict[str, Any]]:
    def chosen(s: PaintedScene) -> dict[str, Any]:
        return next((c for c in s.critic if c.get("chosen")), s.critic[-1])

    return [{"scene_id": s.scene_id, "seed": s.seed, "move": s.move, "prompt": s.prompt,
             "critic": chosen(s), "repaints": len(s.critic) - 1} for s in scenes]


def vision_summary(paintings: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Which scenes the vision model checked, which it couldn't, and which had nothing to check."""
    out: dict[str, list[str]] = {"verified": [], "unverified": [], "not_checkable": []}
    for p in paintings:
        v = p["critic"].get("verified")
        out["verified" if v is True else "unverified" if v is False else "not_checkable"].append(p["scene_id"])
    return out


__all__ = ["PaintError", "sdxl_available", "paint", "paint_scenes", "camera_window", "view", "StillsRenderer", "reports", "critique",
           "scene_prompt", "scene_negative", "scene_checks", "cast_in_scene", "vision_available", "vision_check",
           "free_comfy_vram", "free_ollama_vram", "vision_summary", "ENV_LOOK", "math"]
