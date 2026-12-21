"""
Local Ollama HTTP Client for OpenCinema v0.1.
Connects to http://127.0.0.1:11434 — zero paid APIs or cloud services required.
Supports model discovery, structured JSON generation (stripping <think> blocks),
and optional vision model inspection (e.g. qwen3-vl:8b).
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from .config import DEFAULT_OLLAMA_MODEL, OLLAMA_BASE_URL


class OllamaClient:
    def __init__(self, base_url: str = OLLAMA_BASE_URL):
        self.base_url = base_url.rstrip("/")

    def list_models(self, timeout: float = 3.0) -> list[str]:
        try:
            with httpx.Client(timeout=timeout) as client:
                r = client.get(f"{self.base_url}/api/tags")
                r.raise_for_status()
                data = r.json()
                return [m["name"] for m in data.get("models", []) if "name" in m]
        except Exception:
            return []

    def health(self) -> dict[str, Any]:
        models = self.list_models(timeout=2.5)
        return {
            "available": len(models) > 0,
            "base_url": self.base_url,
            "model_count": len(models),
            "default_model": DEFAULT_OLLAMA_MODEL,
            "models": models,
        }

    def pick_model(self, preferred: str | None = None, available: list[str] | None = None) -> str | None:
        models = available if available is not None else self.list_models()
        if not models:
            return None
        if preferred and preferred in models:
            return preferred
        for cand in (DEFAULT_OLLAMA_MODEL, "qwen2.5:1.5b", "qwen3:8b", "llama3.2:latest", "gemma4:latest"):
            if cand in models:
                return cand
        return models[0]

    def generate_json(
        self,
        prompt: str,
        system: str = "Respond ONLY with valid JSON.",
        model: str | None = None,
        timeout: float = 90.0,
        num_predict: int = 768,
        num_ctx: int = 4096,
    ) -> dict[str, Any]:
        chosen = model or self.pick_model()
        if not chosen:
            raise RuntimeError("Ollama is not running or has no local models available.")
        payload = {
            "model": chosen,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "format": "json",
            "stream": False,
            "options": {"temperature": 0.3, "num_ctx": num_ctx, "num_predict": num_predict},
        }
        with httpx.Client(timeout=timeout) as client:
            r = client.post(f"{self.base_url}/api/chat", json=payload)
            r.raise_for_status()
            data = r.json()
        content = str(data.get("message", {}).get("content", "")).strip()
        # Strip reasoning <think>...</think> blocks if present
        content = re.sub(r"<think>[\s\S]*?</think>", "", content).strip()
        # Extract JSON block if wrapped in markdown fences
        fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", content)
        if fence:
            content = fence.group(1).strip()
        return {"model": chosen, "data": json.loads(content)}

    def inspect_image_vlm(
        self,
        image_base64: str,
        prompt: str = "Describe lighting exposure, framing, and visual defects as JSON with keys: summary, issues.",
        model: str = "qwen3-vl:8b",
        timeout: float = 90.0,
    ) -> dict[str, Any]:
        payload = {
            "model": model,
            "messages": [
                {"role": "user", "content": prompt, "images": [image_base64]},
            ],
            "format": "json",
            "stream": False,
        }
        with httpx.Client(timeout=timeout) as client:
            r = client.post(f"{self.base_url}/api/chat", json=payload)
            r.raise_for_status()
            content = str(r.json().get("message", {}).get("content", "{}")).strip()
        content = re.sub(r"<think>[\s\S]*?</think>", "", content).strip()
        return json.loads(content)
