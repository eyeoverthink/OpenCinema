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

import io
import math
import os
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

def scene_prompt(scene: dict[str, Any], project: dict[str, Any]) -> str:
    """A short SDXL prompt (CLIP reads ~77 tokens): place, the first sentence of the action, light."""
    heading = str(scene.get("scene", "")).replace("INT.", "interior,").replace("EXT.", "exterior,").replace(" - ", ", ")
    desc = " ".join(str(scene.get("scene_description", "")).split())
    # the whole action, not just its first sentence: the subject is often in the second one
    # ("...the moon and stars. Suddenly, a massive monolith rises")
    first = desc[:260].rstrip(" .,") if desc else ""
    light = scene.get("lighting", {}) or {}
    mood = f"{light.get('style', 'cinematic')} lighting"
    env = str((scene.get("world", {}) or {}).get("environment", "")).replace("_", " ")
    parts = [p for p in (first, heading.lower(), env, mood, STYLE) if p]
    return ", ".join(parts)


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
    avail = sdxl_available()
    if not avail["available"]:
        raise PaintError(avail["reason"])
    free_ollama_vram()
    # A stable seed per project (hash() changes every run): the same project paints the same way.
    base = int(base_seed if base_seed is not None else zlib.crc32(str(project.get("project_id", "")).encode()) % 10_000_000)
    out = []
    for i, sc in enumerate(project.get("scenes", [])):
        prompt = scene_prompt(sc, project)
        tries = []
        img = None
        seed = base + i * 1000
        for attempt in range(max_tries):
            img = paint(prompt, seed=seed + attempt, steps=steps)
            report = critique(img)
            tries.append({"seed": seed + attempt, **report})
            if report["ok"]:
                break
        out.append(PaintedScene(sc.get("id", f"S{i+1:02d}"), float(sc.get("start_s", 0)), float(sc.get("duration", 5)),
                                str((sc.get("camera") or {}).get("move_id") or "dolly_in"), str(sc.get("dialogue", "")),
                                img, prompt, tries[-1]["seed"], tries))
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
    return [{"scene_id": s.scene_id, "seed": s.seed, "move": s.move, "prompt": s.prompt,
             "critic": s.critic[-1], "repaints": len(s.critic) - 1} for s in scenes]


__all__ = ["PaintError", "sdxl_available", "paint", "paint_scenes", "camera_window", "view", "StillsRenderer", "reports", "critique",
           "scene_prompt", "free_ollama_vram", "math"]
