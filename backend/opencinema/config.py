"""Central configuration & filesystem roots for OpenCinema v0.1."""

import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
FRONTEND_DIR = ROOT_DIR / "frontend"
FRONTEND_DIST = FRONTEND_DIR / "dist"

DATA_DIR = Path(os.environ.get("OPENCINEMA_DATA_DIR", str(ROOT_DIR / "data"))).resolve()
UPLOADS_DIR = DATA_DIR / "uploads"
RENDERS_DIR = DATA_DIR / "renders"
EXPORTS_DIR = Path(os.environ.get("OPENCINEMA_EXPORTS_DIR", str(ROOT_DIR / "exports"))).resolve()
DB_PATH = Path(os.environ.get("OPENCINEMA_DB_PATH", str(DATA_DIR / "opencinema.db"))).resolve()

OLLAMA_BASE_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
DEFAULT_OLLAMA_MODEL = os.environ.get("OPENCINEMA_MODEL", "qwen2.5-coder:7b")
FAST_OLLAMA_MODEL = os.environ.get("OPENCINEMA_FAST_MODEL", "qwen2.5:1.5b")
VISION_OLLAMA_MODEL = os.environ.get("OPENCINEMA_VISION_MODEL", "qwen3-vl:8b")

COMFYUI_BASE_URL = os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188").rstrip("/")

ALLOWED_UPLOAD_EXTS = {".glb", ".gltf", ".obj", ".png", ".jpg", ".jpeg", ".webp", ".wav", ".mp3"}

def ensure_dirs() -> None:
    for d in (DATA_DIR, UPLOADS_DIR, RENDERS_DIR, EXPORTS_DIR):
        d.mkdir(parents=True, exist_ok=True)
