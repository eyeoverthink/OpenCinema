"""Blender 3.6/4.x/5.x Cycles/EEVEE 8K Python Adapter for OpenCinema v0.1."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

RES_MAP = {
    "720p": (1280, 720),
    "1080p": (1920, 1080),
    "4k": (3840, 2160),
    "8k": (7680, 4320),
}


def find_blender(custom_path: str = "") -> str | None:
    if custom_path and Path(custom_path).exists():
        return str(Path(custom_path))
    found = shutil.which("blender")
    if found:
        return found
    if os.name == "nt":
        base = Path(r"C:\Program Files\Blender Foundation")
        if base.exists():
            for child in sorted(base.iterdir(), reverse=True):
                exe = child / "blender.exe"
                if exe.exists():
                    return str(exe)
    return None


def generate_blender_script(project: Any, resolution: str = "8k", engine: str = "CYCLES", samples: int = 128) -> str:
    data = project.model_dump() if hasattr(project, "model_dump") else dict(project)
    from ..gait import has_movement_tracks
    if has_movement_tracks(data):
        raise ValueError("Root-motion track playback is supported only by the native software renderer; skeletal Blender export is unsupported.")
    res_key = resolution if resolution in RES_MAP else "1080p"
    w, h = RES_MAP[res_key]
    data["_blender_cfg"] = {"res": res_key, "width": w, "height": h, "engine": engine, "samples": int(samples)}
    raw_json = json.dumps(data, indent=2).replace("\\", "\\\\").replace('"""', '\\"\\"\\"')

    return f'''#!/usr/bin/env python3
"""
OpenCinema v0.1 — Standalone Blender 3.6/4.x/5.x Cycles/EEVEE Scene Builder (up to 8K)
Project: {data.get("title", "OpenCinema Production")}
Run interactively: blender --python scene_blender.py
Render 8K Cycles:  blender --background --python scene_blender.py -- --render --res 8k --samples 128 --out ./renders
"""

import argparse
import json
import math
import os
import sys
from pathlib import Path

try:
    import bpy
    from mathutils import Vector, Quaternion
except ImportError as exc:
    raise SystemExit("Run inside Blender (bpy unavailable).") from exc

OPENCINEMA_PROJECT_JSON = """{raw_json}"""


def ir_to_blender(v):
    """Map Y-up right-handed OpenCinema coords -> Blender Z-up: (x, y, z) -> (x, -z, y)."""
    return Vector((float(v[0]), -float(v[2]), float(v[1])))


def hex_to_lin(h):
    s = str(h or "#1f2937").lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    vals = [int(s[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in vals)


def make_mat(name, color_hex, roughness=0.5, metalness=0.2, em_hex=None, em_str=0.0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (*hex_to_lin(color_hex), 1.0)
        bsdf.inputs["Roughness"].default_value = float(roughness)
        bsdf.inputs["Metallic"].default_value = float(metalness)
        if em_hex and em_str > 0 and "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = (*hex_to_lin(em_hex), 1.0)
            bsdf.inputs["Emission Strength"].default_value = float(em_str)
    return mat


def make_col(name):
    col = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(col)
    return col


def link_only(obj, col):
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    col.objects.link(obj)


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--render", action="store_true")
    p.add_argument("--res", default="")
    p.add_argument("--samples", type=int, default=0)
    p.add_argument("--out", default="./renders")
    p.add_argument("--save-blend", default="")
    return p.parse_args(argv)


def main():
    args = parse_args()
    proj = json.loads(OPENCINEMA_PROJECT_JSON)
    cfg = proj.get("_blender_cfg", {{}})
    res_map = {{"720p": (1280, 720), "1080p": (1920, 1080), "4k": (3840, 2160), "8k": (7680, 4320)}}
    rw, rh = res_map.get(args.res or cfg.get("res", "1080p"), ({w}, {h}))
    fps = int(proj.get("fps", 24))
    dur = float(proj.get("total_duration_s", 10.0))

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.resolution_x = rw
    scene.render.resolution_y = rh
    scene.render.fps = fps
    scene.frame_start = 1
    scene.frame_end = max(1, int(round(dur * fps)))
    scene.render.engine = "CYCLES"
    scene.cycles.samples = args.samples or int(cfg.get("samples", 64))
    scene.cycles.use_denoising = True
    scene["opencinema_v1"] = json.dumps(proj)

    scenes = proj.get("scenes", [])
    env = scenes[0].get("world", {{}}).get("environment", "deep_ocean") if scenes else "deep_ocean"

    # World shader with volumetric fog for deep_ocean
    world = bpy.data.worlds.new("OpenCinemaWorld")
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    bg = nt.nodes.get("Background")
    if bg:
        bg_hex = "#04111f" if env == "deep_ocean" else ("#777777" if env == "gray_asset_stage" else "#0c1220")
        bg.inputs["Color"].default_value = (*hex_to_lin(bg_hex), 1.0)
        bg.inputs["Strength"].default_value = 0.45
    if env == "deep_ocean":
        out_n = nt.nodes.get("World Output")
        vol = nt.nodes.new("ShaderNodeVolumeScatter")
        vol.inputs["Color"].default_value = (*hex_to_lin("#0ea5e9"), 1.0)
        vol.inputs["Density"].default_value = 0.025
        if out_n:
            nt.links.new(vol.outputs["Volume"], out_n.inputs["Volume"])

    col_env = make_col("World")
    col_char = make_col("Characters")
    col_light = make_col("Lighting")
    col_cam = make_col("Cameras")
    col_gray = make_col("AssetSheet_18Gray")

    # Floor plane
    bpy.ops.mesh.primitive_plane_add(size=50.0, location=(0, 0, 0))
    fl = bpy.context.active_object
    fl.name = "Seabed_Floor"
    fl.data.materials.append(make_mat("Mat_Floor", "#0b2236" if env == "deep_ocean" else "#1f2937", roughness=0.75))
    link_only(fl, col_env)

    # Persistent world objects
    for obj_spec in proj.get("objects", []):
        geom = obj_spec.get("geometry", "monolith")
        pos = ir_to_blender(obj_spec.get("position", [0, 1, 0]))
        sc = obj_spec.get("scale", [1, 1, 1])
        if geom == "ring":
            bpy.ops.mesh.primitive_torus_add(major_radius=sc[0], minor_radius=max(0.06, sc[2]), location=pos)
        elif geom == "sphere":
            bpy.ops.mesh.primitive_uv_sphere_add(radius=sc[0], location=pos)
        else:
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=pos)
            bpy.context.active_object.scale = (sc[0], sc[2], sc[1])
        o = bpy.context.active_object
        o.name = obj_spec.get("id", "obj")
        m = obj_spec.get("material", {{}})
        o.data.materials.append(make_mat(f"Mat_{{o.name}}", m.get("color", "#1f2937"), m.get("roughness", 0.4), m.get("metalness", 0.4), m.get("emissive"), m.get("emissive_intensity", 0.0)))
        link_only(o, col_env)

    # Characters (import GLB/OBJ/image if attached, else articulated proxy)
    for ch in proj.get("characters", []):
        ap = ch.get("avatar_abs_path") or ""
        if ap and os.path.exists(ap) and Path(ap).suffix.lower() in (".glb", ".gltf"):
            bpy.ops.import_scene.gltf(filepath=ap)
            for ob in bpy.context.selected_objects:
                link_only(ob, col_char)
        else:
            bp = ir_to_blender(ch.get("base_position", [-1.15, 0.0, 1.65]))
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=(bp.x, bp.y, bp.z + 0.9))
            body = bpy.context.active_object
            body.name = ch.get("id", "explorer_01")
            body.scale = (0.45, 0.25, 1.45)
            body.data.materials.append(make_mat(f"Mat_{{body.name}}", "#334155", 0.5, 0.35))
            link_only(body, col_char)
            bpy.ops.mesh.primitive_uv_sphere_add(radius=0.16, location=(bp.x, bp.y, bp.z + 1.72))
            hd = bpy.context.active_object
            hd.name = f"{{body.name}}_Head"
            hd.data.materials.append(make_mat("Mat_Visor", "#93c5fd", 0.2, 0.8, "#38bdf8", 1.5))
            link_only(hd, col_char)

    # 3-Point Lighting Rig
    l_spec = scenes[0].get("lighting", {{}}) if scenes else {{}}
    for name, pos_ir, intensity in [
        ("Key_Light", l_spec.get("key_pos", [4.2, 5.2, 4.0]), float(l_spec.get("key_intensity", 3.8)) * 220.0),
        ("Fill_Light", l_spec.get("fill_pos", [-4.5, 3.0, 3.2]), float(l_spec.get("fill_intensity", 1.6)) * 180.0),
        ("Rim_Light", l_spec.get("rim_pos", [-1.2, 4.2, -3.8]), float(l_spec.get("rim_intensity", 3.2)) * 200.0),
    ]:
        ld = bpy.data.lights.new(name, type="AREA")
        ld.energy = intensity
        ld.size = 2.4
        lo = bpy.data.objects.new(name, ld)
        lo.location = ir_to_blender(pos_ir)
        lo.rotation_euler = (ir_to_blender((0, 1.5, -1)) - lo.location).to_track_quat("-Z", "Y").to_euler()
        link_only(lo, col_light)

    # Hidden 18% neutral gray asset calibration plate
    bpy.ops.mesh.primitive_plane_add(size=12.0, location=(0, 3.5, 2.5), rotation=(math.pi / 2, 0, 0))
    gray_plane = bpy.context.active_object
    gray_plane.name = "GRAY18_Backdrop"
    gray_plane.data.materials.append(make_mat("Mat_18Gray", "#777777", roughness=0.95, metalness=0.0))
    link_only(gray_plane, col_gray)
    col_gray.hide_render = True
    col_gray.hide_viewport = True

    # Cameras + Timeline Markers
    first_cam = None
    for sc in scenes:
        cam_info = sc.get("camera", {{}})
        cname = f"CAM_{{sc.get('id', 'S01')}}_{{cam_info.get('move_id', 'dolly_in')}}"
        cd = bpy.data.cameras.new(cname)
        cd.sensor_width = 36.0
        co = bpy.data.objects.new(cname, cd)
        link_only(co, col_cam)
        if first_cam is None:
            first_cam = co
        f_start = int(round(float(sc.get("start_s", 0.0)) * fps)) + 1
        marker = scene.timeline_markers.new(name=cname, frame=f_start)
        marker.camera = co
        for kf in cam_info.get("keyframes_3d", []):
            fr = f_start + int(kf.get("frame", 0))
            pb = ir_to_blender(kf.get("pos", [0, 1.5, 5]))
            tb = ir_to_blender(kf.get("target", [0, 1.5, 0]))
            direction = tb - pb
            if direction.length < 1e-5:
                direction = Vector((0, 1, 0))
            rq = direction.to_track_quat("-Z", "Y")
            roll = float(kf.get("roll_deg", 0.0))
            if abs(roll) > 1e-4:
                rq = Quaternion(direction.normalized(), math.radians(roll)) @ rq
            co.location = pb
            co.rotation_euler = rq.to_euler()
            cd.lens = float(kf.get("lens_mm", 35.0))
            co.keyframe_insert("location", frame=fr)
            co.keyframe_insert("rotation_euler", frame=fr)
            cd.keyframe_insert("lens", frame=fr)

    if first_cam:
        scene.camera = first_cam

    if args.save_blend:
        os.makedirs(os.path.dirname(os.path.abspath(args.save_blend)), exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(args.save_blend))

    if args.render:
        os.makedirs(os.path.abspath(args.out), exist_ok=True)
        scene.render.filepath = os.path.join(os.path.abspath(args.out), "frame_")
        bpy.ops.render.render(animation=True)


if __name__ == "__main__":
    main()
'''
