"""
ComfyUI Neural Rendering Adapter for OpenCinema v0.1.
Generates ready-to-run ComfyUI API workflow JSONs for:
  - FLUX / SDXL 18% neutral mid-gray character turnaround sheets
  - Wan / LTX-Video neural shot enhancement
Connects optionally to local ComfyUI (http://127.0.0.1:8188).
"""

from __future__ import annotations

from typing import Any

import httpx

from ..config import COMFYUI_BASE_URL


def check_comfyui(base_url: str = COMFYUI_BASE_URL) -> dict[str, Any]:
    try:
        with httpx.Client(timeout=1.5) as client:
            r = client.get(f"{base_url.rstrip('/')}/system_stats")
            r.raise_for_status()
            return {"available": True, "base_url": base_url, "stats": r.json()}
    except Exception:
        return {"available": False, "base_url": base_url}


def generate_flux_asset_sheet_workflow(character: dict[str, Any]) -> dict[str, Any]:
    sheet = character.get("sheet_spec", {}) or {}
    pos = sheet.get("prompt") or f"3-panel character turnaround sheet for {character.get('name', 'Character')} on 18% neutral mid-gray (#777777) backdrop."
    neg = sheet.get("negative_prompt") or "white background, studio glare, head in full-body panels, dramatic shadows"
    return {
        "workflow_type": "comfyui_flux_asset_sheet",
        "character_id": character.get("id"),
        "prompt_graph": {
            "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "flux1-dev-fp8.safetensors"}},
            "2": {"class_type": "CLIPTextEncode", "inputs": {"text": pos, "clip": ["1", 1]}},
            "3": {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": ["1", 1]}},
            "4": {"class_type": "EmptyLatentImage", "inputs": {"width": 1920, "height": 1080, "batch_size": 1}},
            "5": {
                "class_type": "KSampler",
                "inputs": {
                    "seed": 42,
                    "steps": 24,
                    "cfg": 3.5,
                    "sampler_name": "euler",
                    "scheduler": "simple",
                    "denoise": 1.0,
                    "model": ["1", 0],
                    "positive": ["2", 0],
                    "negative": ["3", 0],
                    "latent_image": ["4", 0],
                },
            },
            "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
            "7": {"class_type": "SaveImage", "inputs": {"filename_prefix": f"opencinema_{character.get('id', 'char')}", "images": ["6", 0]}},
        },
    }


def generate_wan_video_workflow(scene: dict[str, Any]) -> dict[str, Any]:
    cam = scene.get("camera", {}) or {}
    pos = scene.get("combined_prompt") or f"{scene.get('scene_description', '')}\nCamera: {cam.get('formula', '')}"
    fps = int(scene.get("fps", 24))
    frames = max(17, min(121, int(round(float(scene.get("duration", 5.0)) * 8)) | 1))
    return {
        "workflow_type": "comfyui_wan_ltx_video",
        "scene_id": scene.get("id"),
        "prompt_graph": {
            "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.1_t2v_14B_fp8.safetensors", "weight_dtype": "fp8_e4m3fn"}},
            "2": {"class_type": "CLIPTextEncode", "inputs": {"text": pos}},
            "3": {"class_type": "CLIPTextEncode", "inputs": {"text": "blurry, watermark, jitter, morphing face, extra limbs"}},
            "4": {"class_type": "EmptyHunyuanLatentVideo", "inputs": {"width": 1280, "height": 720, "length": frames, "batch_size": 1}},
            "5": {"class_type": "KSampler", "inputs": {"seed": 101, "steps": 28, "cfg": 5.5, "sampler_name": "uni_pc", "scheduler": "simple", "denoise": 1.0, "model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0], "latent_image": ["4", 0]}},
            "6": {"class_type": "VHS_VideoCombine", "inputs": {"frame_rate": fps, "format": "video/h264-mp4", "filename_prefix": f"opencinema_{scene.get('id', 'S01')}"}},
        },
    }


def queue_workflow(workflow: dict[str, Any], base_url: str = COMFYUI_BASE_URL) -> dict[str, Any]:
    status = check_comfyui(base_url)
    if not status["available"]:
        return {"queued": False, "reason": "ComfyUI offline — export workflow JSON and run locally at http://127.0.0.1:8188", "workflow": workflow}
    with httpx.Client(timeout=10.0) as client:
        r = client.post(f"{base_url.rstrip('/')}/prompt", json={"prompt": workflow.get("prompt_graph", workflow)})
        r.raise_for_status()
        return {"queued": True, "response": r.json()}
