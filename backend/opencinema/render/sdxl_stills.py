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
from PIL import Image, ImageDraw, ImageFilter

from ..config import COMFYUI_BASE_URL, OLLAMA_BASE_URL
from ..expression import CELLS, atlas_cells, cell_at
from ..gait import position_at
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


IPADAPTER_FILE = os.environ.get("OPENCINEMA_IPADAPTER", "ip-adapter-plus_sdxl_vit-h.safetensors")
CLIP_VISION_FILE = os.environ.get("OPENCINEMA_CLIP_VISION", "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors")
REF_WEIGHT = 0.6  # how strongly a cast portrait steers a scene; enough for outfit and colours, not enough to paste the gray backdrop
# When the portrait joins the painting. SDXL settles the layout in its first steps: from step 0 the portrait's
# gray studio and pose were copied (S01 came out a studio shot); from 30% the prompt's underwater scene holds
# and the suits still carry over. If the Critic says the world is wrong anyway, the portrait joins later still.
REF_START = 0.3
REF_START_LATE = 0.45


def _graph(prompt: str, negative: str, seed: int, steps: int, width: int, height: int, prefix: str,
           refs: list[str] | None = None, ref_weight: float = REF_WEIGHT, ref_start: float = REF_START) -> dict[str, Any]:
    """SDXL text-to-image. With `refs` (cast portraits already in ComfyUI's input folder), IP-Adapter
    steers the model with them, so the same people look the same in every scene."""
    g: dict[str, Any] = {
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
    if refs:
        image = None
        for i, name in enumerate(refs):
            nid = f"20{i}"
            g[nid] = {"class_type": "LoadImage", "inputs": {"image": name}}
            if image is None:
                image = [nid, 0]
            else:  # several cast members: one batch, their embeddings concatenated
                bid = f"30{i}"
                g[bid] = {"class_type": "ImageBatch", "inputs": {"image1": image, "image2": [nid, 0]}}
                image = [bid, 0]
        g["10"] = {"class_type": "IPAdapterModelLoader", "inputs": {"ipadapter_file": IPADAPTER_FILE}}
        g["11"] = {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": CLIP_VISION_FILE}}
        g["12"] = {"class_type": "IPAdapterAdvanced", "inputs": {
            "model": ["1", 0], "ipadapter": ["10", 0], "image": image, "clip_vision": ["11", 0],
            "weight": float(ref_weight), "weight_type": "linear", "combine_embeds": "concat",
            "start_at": float(ref_start), "end_at": 1.0 if ref_start > 0 else 0.85, "embeds_scaling": "V only"}}
        g["5"]["inputs"]["model"] = ["12", 0]
        # SDXL + CLIP-ViT-H leave ~500 MB for the decode on an 8 GB card; a full decode aborted ComfyUI, tiles fit
        g["6"] = {"class_type": "VAEDecodeTiled", "inputs": {"samples": ["5", 0], "vae": ["1", 2], "tile_size": 512,
                                                            "overlap": 64, "temporal_size": 64, "temporal_overlap": 8}}
    return g


def ipadapter_available(base_url: str = COMFYUI_BASE_URL) -> bool:
    """IP-Adapter node installed and its two model files present in ComfyUI."""
    try:
        with httpx.Client(timeout=4.0) as c:
            ipa = c.get(f"{base_url}/object_info/IPAdapterModelLoader").json()
            files = ipa["IPAdapterModelLoader"]["input"]["required"]["ipadapter_file"][0]
            cv = c.get(f"{base_url}/object_info/CLIPVisionLoader").json()["CLIPVisionLoader"]["input"]["required"]["clip_name"][0]
    except Exception:  # noqa: BLE001
        return False
    return IPADAPTER_FILE in files and CLIP_VISION_FILE in cv


REF_PAD = (118, 118, 118)  # 18% gray, the portrait backdrop


def square_reference(img: Image.Image) -> Image.Image:
    """Pad to a square with the backdrop gray: IP-Adapter's CLIP processor centre-crops, which cut off heads and feet."""
    img = img.convert("RGB")
    w, h = img.size
    if w == h:
        return img
    side = max(w, h)
    out = Image.new("RGB", (side, side), REF_PAD)
    out.paste(img, ((side - w) // 2, (side - h) // 2))
    return out


def upload_reference(img: Image.Image, name: str, base_url: str = COMFYUI_BASE_URL) -> str:
    """Put a cast portrait in ComfyUI's input folder (padded square, so nothing is cropped); returns the name LoadImage uses."""
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", name)[:64] + ".png"
    buf = io.BytesIO()
    square_reference(img).save(buf, "PNG")
    try:
        with httpx.Client(timeout=60.0) as c:
            r = c.post(f"{base_url}/upload/image", files={"image": (safe, buf.getvalue(), "image/png")}, data={"overwrite": "true"})
            r.raise_for_status()
            j = r.json()
    except httpx.HTTPError as exc:
        raise PaintError(f"Couldn't hand the cast portrait to ComfyUI: {exc}") from exc
    return f"{j['subfolder']}/{j['name']}" if j.get("subfolder") else j["name"]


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
          base_url: str = COMFYUI_BASE_URL, timeout_s: float = 600.0, refs: list[str] | None = None,
          ref_weight: float = REF_WEIGHT, ref_start: float = REF_START) -> Image.Image:
    """One SDXL painting through ComfyUI's API: queue, wait for its history, fetch the image."""
    prefix = f"opencinema_{uuid.uuid4().hex[:8]}"
    graph = _graph(prompt, negative, seed, steps, width, height, prefix, refs=refs, ref_weight=ref_weight, ref_start=ref_start)
    try:
        with httpx.Client(timeout=30.0) as c:
            r = c.post(f"{base_url}/prompt", json={"prompt": graph, "client_id": prefix})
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
SAME_CAST_CHECK = ("same_cast", "The FIRST picture shows the reference character(s). In the SECOND picture, do the people wear the "
                   "same outfit with the same colours as in the reference? Answer false if the outfit colours clearly differ.",
                   "cast looks different")
REF_W, REF_H = 832, 1216  # an SDXL-native portrait size


def reference_prompt(character: dict[str, Any]) -> str:
    """A cast portrait: the person alone, full body, on flat gray, so IP-Adapter copies them and not a place."""
    role = str(character.get("role") or "explorer").lower()
    bits = [str(character.get(k) or "") for k in ("appearance", "wardrobe")]
    return ", ".join(p for p in (
        "character reference photograph, exactly one person, full body, front view, standing, facing camera",
        f"a {role}", *bits, "plain flat 18% gray studio background, even soft lighting, sharp focus, highly detailed",
    ) if p)


REF_NEGATIVE = NEGATIVE + ", two people, crowd, group, cropped, landscape, water, scenery, dramatic shadows"
_NUMBERS = ["", "a", "two", "three", "four", "five"]
_THEY = re.compile(r"\b(they|their|them|we|our|us)\b", re.I)


def _env(scene: dict[str, Any]) -> str:
    return str((scene.get("world", {}) or {}).get("environment", ""))


def cast_in_scene(scene: dict[str, Any], project: dict[str, Any]) -> list[dict[str, Any]]:
    """Who is in the shot: cast named in the description or the scene's actions, or everyone for "they"."""
    # A character with a sheet is drawn on top of the painting, so the painter must not add a second one.
    cast = [c for c in project.get("characters", []) or [] if c.get("name") and not c.get("expression_atlas")]
    desc = str(scene.get("scene_description", ""))
    text = " ".join([desc] + [str(b.get("action", "")) for b in scene.get("characters", []) or []])
    named = [c for c in cast if re.search(rf"\b{re.escape(str(c['name']))}\b", text, re.I)]
    if not named and _THEY.search(desc):
        named = cast
    if not named:  # "the explorer" / "the divers": a role word stands for the cast who carry it
        for noun in _PERSON_NOUNS:
            plural = re.search(rf"\b{noun}s\b", text, re.I)
            if not plural and not re.search(rf"\b{noun}\b", text, re.I):
                continue
            carriers = [c for c in cast if re.search(noun, f"{c.get('role', '')} {c.get('appearance', '')}", re.I)] or cast
            named = carriers if plural else carriers[:1]
            break
    return named


_PERSON_NOUNS = ("diver", "explorer", "scientist", "astronaut", "pilot", "captain", "detective", "agent",
                 "soldier", "researcher", "engineer", "crew member", "survivor", "traveler", "hero", "heroine")


def _people_phrase(people: list[dict[str, Any]]) -> str:
    if not people:
        return ""
    role = str(people[0].get("role") or "explorer").lower()
    look = str(people[0].get("appearance") or people[0].get("wardrobe") or "")
    look = look.split(" in ", 1)[1] if " in " in look else look
    n = len(people)
    who = f"{_NUMBERS[n] if n < len(_NUMBERS) else n} {role}{'s' if n > 1 else ''}"
    return f"{who} in {look}".strip() if look else who


def scene_checks(scene: dict[str, Any], project: dict[str, Any], with_reference: bool = False) -> list[tuple[str, str]]:
    """The yes/no questions the vision Critic asks about this scene's painting."""
    checks = []
    look = ENV_LOOK.get(_env(scene))
    if look:
        checks.append(look["check"][:2])
    if cast_in_scene(scene, project):
        checks.append(PEOPLE_CHECK[:2])
        if with_reference:
            checks.append(SAME_CAST_CHECK[:2])
    return checks


def _issue_labels() -> dict[str, str]:
    labels = {key: label for look in ENV_LOOK.values() for key, _, label in [look["check"]]}
    labels[PEOPLE_CHECK[0]] = PEOPLE_CHECK[2]
    labels[SAME_CAST_CHECK[0]] = SAME_CAST_CHECK[2]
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


def _jpeg_b64(img: Image.Image) -> str:
    small = img.convert("RGB")
    small.thumbnail((768, 768))
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()


def vision_check(img: Image.Image, scene: dict[str, Any], project: dict[str, Any],
                 base_url: str = OLLAMA_BASE_URL, model: str = VISION_MODEL, reference: Image.Image | None = None) -> dict[str, Any]:
    """Ask the local vision model the scene's yes/no questions. Never blocks a render: if the model
    isn't there, the result says so and the pixel Critic's verdict stands. With `reference` (the cast
    portraits), it is sent first and the model also says whether the people match it."""
    checks = scene_checks(scene, project, with_reference=reference is not None)
    if not checks:
        return {"available": True, "issues": [], "answers": {}}
    images = ([_jpeg_b64(reference)] if reference is not None and any(k == SAME_CAST_CHECK[0] for k, _ in checks) else []) + [_jpeg_b64(img)]
    intro = ("Look at the pictures and answer each question with true or false. Judge only what is visible. "
             "Questions about the scene are about the LAST picture.\n") if len(images) > 1 else \
            "Look at the picture and answer each question with true or false. Judge only what is visible.\n"
    question = intro + "\n".join(f"{k}: {q}" for k, q in checks)
    schema = {"type": "object", "properties": {k: {"type": "boolean"} for k, _ in checks}, "required": [k for k, _ in checks]}
    body = {"model": model, "stream": False, "think": False, "format": schema, "options": {"temperature": 0},
            "messages": [{"role": "user", "content": question, "images": images}]}
    answers = None
    for attempt in range(2):  # a cold first load of the model can outlast one request; the retry finds it loaded
        try:
            with httpx.Client(timeout=180.0) as c:
                r = c.post(f"{base_url}/api/chat", json=body)
                r.raise_for_status()
                answers = json.loads(r.json()["message"]["content"])
            break
        except httpx.TimeoutException as exc:
            if attempt == 1:
                return {"available": False, "issues": [], "answers": {}, "error": f"{type(exc).__name__}: {str(exc)[:160]}"}
        except Exception as exc:  # noqa: BLE001 - no vision model: say so, don't fail the film
            return {"available": False, "issues": [], "answers": {}, "error": f"{type(exc).__name__}: {str(exc)[:160]}"}
    labels = _issue_labels()
    issues = [labels[k] for k, _ in checks if answers.get(k) is not True]
    return {"available": True, "issues": issues, "answers": {k: answers.get(k) for k, _ in checks}}


def _post_comfy_free(base_url: str) -> bool:
    try:
        with httpx.Client(timeout=30.0) as c:
            return c.post(f"{base_url}/free", json={"unload_models": True, "free_memory": True}).status_code == 200
    except Exception:  # noqa: BLE001
        return False


def comfy_vram_free_mb(base_url: str = COMFYUI_BASE_URL) -> int:
    """Card memory another process (Ollama) could use now: ComfyUI's free figure minus what torch keeps cached."""
    try:
        with httpx.Client(timeout=10.0) as c:
            dev = c.get(f"{base_url}/system_stats").json()["devices"][0]
        return int((dev["vram_free"] - dev.get("torch_vram_free", 0)) // 2**20)
    except Exception:  # noqa: BLE001
        return -1


def free_comfy_vram(base_url: str = COMFYUI_BASE_URL, min_free_mb: int = 4000, wait_s: float = 60.0) -> bool:
    """Ask ComfyUI to unload SDXL so the vision model fits on the same 8 GB card, and wait until it has.

    /free only queues the unload; ComfyUI does it between jobs. Loading Ollama before the memory is back
    made the vision model time out, so poll until min_free_mb is free (or give up after wait_s and say so).
    """
    if not _post_comfy_free(base_url):
        return False
    deadline = time.monotonic() + wait_s
    while True:
        free = comfy_vram_free_mb(base_url)
        if free < 0 or free >= min_free_mb:  # -1: ComfyUI can't report memory; the unload was still asked for
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(1.0)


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
    cast_refs: list[dict[str, Any]] = field(default_factory=list)  # the portraits that steered this scene


def cast_references(scenes: list[PaintedScene]) -> list[dict[str, Any]]:
    """Every cast portrait used in the film, once each, in order of first appearance."""
    seen: dict[str, dict[str, Any]] = {}
    for s in scenes:
        for r in s.cast_refs:
            seen.setdefault(r["id"], r)
    return list(seen.values())


def _side_by_side(images: list[Image.Image]) -> Image.Image:
    h = max(i.height for i in images)
    row = [i.resize((max(1, int(i.width * h / i.height)), h)) for i in images]
    out = Image.new("RGB", (sum(i.width for i in row), h), (119, 119, 119))
    x = 0
    for i in row:
        out.paste(i.convert("RGB"), (x, 0))
        x += i.width
    return out


def paint_cast(project: dict[str, Any], scenes: list[dict[str, Any]], base: int, steps: int) -> dict[str, dict[str, Any]]:
    """One portrait per character who appears in any scene, handed to ComfyUI for IP-Adapter."""
    order: list[dict[str, Any]] = []
    for sc in scenes:
        for c in cast_in_scene(sc, project):
            if all(str(c.get("id")) != str(o.get("id")) for o in order):
                order.append(c)
    out = {}
    for idx, ch in enumerate(order):
        prompt = reference_prompt(ch)
        seed = base + 900_000 + idx
        img = None
        for t in range(2):
            img = paint(prompt, negative=REF_NEGATIVE, seed=seed + t, steps=steps, width=REF_W, height=REF_H)
            if critique(img)["ok"]:
                seed += t
                break
        cid = str(ch.get("id"))
        name = upload_reference(img, f"oc_{project.get('project_id', 'p')}_cast_{cid}")
        out[cid] = {"id": cid, "name": str(ch.get("name", cid)), "prompt": prompt, "seed": seed, "comfy": name, "image": img}
    return out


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
    # Same people in every scene: paint each character once, then let IP-Adapter carry that look.
    portraits: dict[str, dict[str, Any]] = {}
    if any(cast_in_scene(sc, project) for sc in scenes) and ipadapter_available():
        free_ollama_vram()
        portraits = paint_cast(project, scenes, base, steps)
    cast_of = [[portraits[str(c.get("id"))] for c in cast_in_scene(sc, project) if str(c.get("id")) in portraits] for sc in scenes]
    for attempt in range(max_tries):
        free_ollama_vram()
        fresh = {}
        for i in pending:
            sc = scenes[i]
            prompt = scene_prompt(sc, project, frozenset(state[i]["emphasis"]))
            seed = base + i * 1000 + attempt
            refs = [p["comfy"] for p in cast_of[i]]
            negative = scene_negative(sc) + (", gray background, studio backdrop, plain backdrop" if refs else "")
            # wrong world on an earlier try: let the prompt hold the layout longer before the portrait joins
            start = REF_START_LATE if state[i]["emphasis"] - {SAME_CAST_CHECK[2]} else REF_START
            img = paint(prompt, negative=negative, seed=seed, steps=steps, refs=refs or None,
                        **({"ref_weight": REF_WEIGHT, "ref_start": start} if refs else {}))
            entry = {"seed": seed, "prompt": prompt, **critique(img)}
            if refs:
                entry["cast_refs"] = [p["id"] for p in cast_of[i]]
                entry["ref_weight"], entry["ref_start"] = REF_WEIGHT, start
            fresh[i] = (img, entry)
        if any(fresh[i][1]["ok"] and scene_checks(scenes[i], project) for i in pending):
            free_comfy_vram()  # SDXL out of the card before the vision model loads
        still = []
        for i in pending:
            img, entry = fresh[i]
            ref_img = _side_by_side([p["image"] for p in cast_of[i]]) if cast_of[i] else None
            checks = scene_checks(scenes[i], project, with_reference=ref_img is not None)
            # verified: True = the vision model looked; False = it should have but couldn't (or the pixel
            # check failed first); None = nothing to ask about this world. Vision fails open, so a render
            # still finishes, but the report never passes an unchecked scene off as checked.
            entry["verified"] = False if checks else None
            if entry["ok"] and checks:
                v = vision_check(img, scenes[i], project, **({"reference": ref_img} if ref_img is not None else {}))
                entry["verified"] = bool(v["available"])
                entry["vision"] = v.get("answers", {}) if v["available"] else f"unavailable ({v.get('error', 'no model')})"
                # "same outfit" from a 4B model is advisory: it rejected even a near-copy of the portraits
                advisory = [x for x in v["issues"] if x == SAME_CAST_CHECK[2]]
                if advisory:
                    entry["advisories"] = advisory
                entry["issues"] = entry["issues"] + [x for x in v["issues"] if x not in advisory]
                entry["ok"] = not entry["issues"]
                state[i]["emphasis"] |= set(v["issues"]) - set(advisory)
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
                                img, chosen["prompt"], chosen["seed"], state[i]["tries"], cast_of[i]))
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


def _window(W: int, H: int, zoom: float, cx: float, cy: float, width: int, height: int) -> tuple[float, float, float, float]:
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
    return x0, y0, vw, vh


def view(img: Image.Image, move: str, t: float, width: int, height: int) -> Image.Image:
    x0, y0, vw, vh = _window(*img.size, *camera_window(move, t), width, height)
    return img.resize((width, height), Image.LANCZOS, box=(x0, y0, x0 + vw, y0 + vh))


# ── people who act on top of a painting ───────────────────────────────────────

FRAME_TALL_M = 2.6  # how much of the world the unzoomed picture shows from top to bottom
GROUND = 0.955  # where the floor meets the unzoomed picture, as a share of its height


def _in_scene(scene: dict[str, Any], cid: str) -> bool:
    return (cid in (scene.get("expressions") or {}) or cid in (scene.get("movements") or {})
            or any(b.get("id") == cid for b in scene.get("characters") or []))


def draw_actors(frame: Image.Image, size: tuple[int, int], scene: dict[str, Any], project: dict[str, Any], move: str,
                t: float, local_s: float) -> Image.Image:
    """Everyone with a sheet, placed in the painting and seen through the same camera, so they stay where they stand."""
    width, height = frame.size
    bx, by, bw, bh = _window(*size, 1.0, 0.5, 0.5, width, height)
    x0, y0, vw, _ = _window(*size, *camera_window(move, t), width, height)
    metre, scale = bh / FRAME_TALL_M, width / vw
    people = []
    for ch in project.get("characters") or []:
        atlas, cid = ch.get("expression_atlas"), ch.get("id")
        if atlas and _in_scene(scene, cid):
            walk = (scene.get("movements") or {}).get(cid)
            people.append((position_at(walk["payload"], local_s) if walk else ch.get("base_position") or [0, 0, 0], atlas, cid))
    for (px, py, _z), atlas, cid in sorted(people, key=lambda p: p[0][2]):  # far first
        take = (scene.get("expressions") or {}).get(cid)
        cell = cell_at(take["cypher"], math.floor(local_s * 1000 + 1e-7)) if take else "A1"
        sprite = atlas_cells(atlas["png"])[CELLS.index(cell)]
        side = max(1, round(atlas["height_m"] * metre * scale))
        cx = (bx + bw / 2 + px * metre - x0) * scale
        cy = (by + bh * GROUND - (py + atlas["center_y_m"]) * metre - y0) * scale
        left, top = round(cx - side / 2), round(cy - side / 2)
        tile = sprite.resize((side, side), Image.LANCZOS)
        l, _t, r, b = tile.getchannel("A").getbbox() or (0, 0, 0, 0)
        if abs(py + atlas["center_y_m"] - atlas["height_m"] / 2) < 0.1:  # standing: a soft shadow joins feet and floor
            shadow = Image.new("L", (width, height))
            tall = max(2, side // 28)
            ImageDraw.Draw(shadow).ellipse((left + l, top + b - tall, left + r, top + b + tall), fill=130)
            frame.paste((0, 0, 0), (0, 0), shadow.filter(ImageFilter.GaussianBlur(max(1, side // 60))))
        frame.paste(tile, (left, top), tile)
    return frame


class StillsRenderer:
    """Frame source with the same shape as render_frame_pil: (project, t) -> image."""

    def __init__(self, scenes: list[PaintedScene], width: int, height: int, project: dict[str, Any] | None = None):
        self.scenes = sorted(scenes, key=lambda s: s.start)
        self.width, self.height = width, height
        self.project = project or {}
        self.script = {s.get("id"): s for s in self.project.get("scenes") or []}

    def _shot(self, s: PaintedScene, local_s: float) -> Image.Image:
        t = local_s / max(s.duration, 1e-6)
        img = view(s.image, s.move, t, self.width, self.height)
        scene = self.script.get(s.scene_id)
        return draw_actors(img, s.image.size, scene, self.project, s.move, t, local_s) if scene else img

    def _scene_at(self, t: float) -> int:
        idx = 0
        for i, s in enumerate(self.scenes):
            if t >= s.start:
                idx = i
        return idx

    def frame(self, t: float, subtitles: bool = True) -> Image.Image:
        i = self._scene_at(t)
        s = self.scenes[i]
        img = self._shot(s, t - s.start)
        # cross-fade into the next scene over its first moments
        if i + 1 < len(self.scenes):
            nxt = self.scenes[i + 1]
            to_end = nxt.start - t
            if 0 <= to_end < CROSSFADE_S:
                b = self._shot(nxt, 0.0)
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


__all__ = [
    "square_reference","PaintError", "sdxl_available", "paint", "paint_scenes", "camera_window", "view", "StillsRenderer", "reports", "critique",
           "scene_prompt", "scene_negative", "scene_checks", "cast_in_scene", "vision_available", "vision_check",
           "free_comfy_vram", "free_ollama_vram", "vision_summary", "ENV_LOOK", "math", "ipadapter_available",
           "upload_reference", "reference_prompt", "paint_cast", "cast_references"]
