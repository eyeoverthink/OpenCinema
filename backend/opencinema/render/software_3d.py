"""
Pure NumPy + Pillow Shaded 3D Perspective Software Renderer for OpenCinema v0.1.
Produces rich, deterministic 3D frames WITHOUT requiring a GPU or Blender:
  - Environment vertical gradient + animated underwater caustic rays (deep_ocean)
  - Perspective seabed / studio floor grid
  - Z-sorted (painter's algorithm) filled & diffuse-shaded 3D meshes with distance
    exponential volumetric fog and bioluminescent emissive accents
  - Articulated 3D character figures driven by deterministic physics
  - Floating marine-snow / atmospheric particles
  - Subtle cinema letterbox bars & crisp dialogue caption strip
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..expression import CELLS, atlas_cells, cell_at
from ..camera_vault import interpolate_keyframes
from ..gait import position_at, validate_payload
from ..physics import simulate_world_at_time
from ..schema import ENVIRONMENT_DEFAULTS


def _hex_rgb(h: str, fallback: tuple[int, int, int] = (30, 50, 80)) -> tuple[int, int, int]:
    try:
        s = str(h).lstrip("#")
        if len(s) == 3:
            s = "".join(c * 2 for c in s)
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except Exception:
        return fallback


def _lerp_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    u = max(0.0, min(1.0, t))
    return (
        int(a[0] + (b[0] - a[0]) * u),
        int(a[1] + (b[1] - a[1]) * u),
        int(a[2] + (b[2] - a[2]) * u),
    )


def _norm(v: tuple[float, float, float]) -> tuple[float, float, float]:
    m = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    return (v[0] / m, v[1] / m, v[2] / m) if m > 1e-8 else (0.0, 0.0, 1.0)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _rot_y(v, angle):
    c, s = math.cos(angle), math.sin(angle)
    return (v[0] * c + v[2] * s, v[1], -v[0] * s + v[2] * c)


def _rot_x(v, angle):
    c, s = math.cos(angle), math.sin(angle)
    return (v[0], v[1] * c - v[2] * s, v[1] * s + v[2] * c)


def _build_camera_basis(pose: dict[str, Any]):
    pos = tuple(float(v) for v in pose["pos"])
    tgt = tuple(float(v) for v in pose["target"])
    fwd = _norm((tgt[0] - pos[0], tgt[1] - pos[1], tgt[2] - pos[2]))
    right = _norm(_cross(fwd, (0.0, 1.0, 0.0)))
    up = _norm(_cross(right, fwd))
    roll = math.radians(float(pose.get("roll_deg", 0.0)))
    if abs(roll) > 1e-4:
        c, s = math.cos(roll), math.sin(roll)
        nr = (right[0] * c + up[0] * s, right[1] * c + up[1] * s, right[2] * c + up[2] * s)
        nu = (-right[0] * s + up[0] * c, -right[1] * s + up[1] * c, -right[2] * s + up[2] * c)
        right, up = nr, nu
    return pos, right, up, fwd


def _project(pt, cam_pos, right, up, fwd, w, h, f_px):
    d = (pt[0] - cam_pos[0], pt[1] - cam_pos[1], pt[2] - cam_pos[2])
    z = _dot(d, fwd)
    if z <= 0.25:
        return None
    x = _dot(d, right)
    y = _dot(d, up)
    return (w * 0.5 + (x / z) * f_px, h * 0.5 - (y / z) * f_px, z)


def _box_faces(center, scale, rot=(0.0, 0.0, 0.0)):
    hx, hy, hz = scale[0] * 0.5, scale[1] * 0.5, scale[2] * 0.5
    local_verts = [
        (-hx, -hy, -hz), (hx, -hy, -hz), (hx, hy, -hz), (-hx, hy, -hz),
        (-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz),
    ]
    verts = []
    for lv in local_verts:
        v = _rot_x(lv, rot[0])
        v = _rot_y(v, rot[1])
        verts.append((v[0] + center[0], v[1] + center[1], v[2] + center[2]))
    faces = [
        ([0, 1, 2, 3], (0, 0, -1)),
        ([4, 5, 6, 7], (0, 0, 1)),
        ([0, 4, 7, 3], (-1, 0, 0)),
        ([1, 5, 6, 2], (1, 0, 0)),
        ([3, 2, 6, 7], (0, 1, 0)),
        ([0, 1, 5, 4], (0, -1, 0)),
    ]
    out = []
    for idxs, ln in faces:
        wn = _norm(_rot_y(_rot_x(ln, rot[0]), rot[1]))
        out.append(([verts[i] for i in idxs], wn))
    return out


# Precomputed deterministic particle field
_RNG = np.random.default_rng(2026)
_PARTICLES = np.column_stack([
    _RNG.uniform(-7.0, 7.0, 90),
    _RNG.uniform(0.3, 6.2, 90),
    _RNG.uniform(-6.0, 5.5, 90),
    _RNG.uniform(0.25, 0.9, 90),
])


def _get_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in (r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


def render_frame_pil(
    project: dict[str, Any],
    global_t_s: float,
    width: int = 640,
    height: int = 360,
    show_hud: bool = True,
    show_subtitles: bool = True,
    ground_truth: dict[str, Any] | None = None,
) -> Image.Image:
    scenes = project.get("scenes", [])
    if not scenes:
        return Image.new("RGB", (width, height), (8, 16, 28))

    active_sc = scenes[-1]
    for s in scenes:
        s0 = float(s.get("start_s", 0.0))
        if s0 <= global_t_s < s0 + float(s.get("duration", 10.0)):
            active_sc = s
            break

    local_t = max(0.0, global_t_s - float(active_sc.get("start_s", 0.0)))
    world = active_sc.get("world", {}) or {}
    env = str(world.get("environment", "deep_ocean"))
    env_def = ENVIRONMENT_DEFAULTS.get(env, ENVIRONMENT_DEFAULTS["deep_ocean"])
    lighting = active_sc.get("lighting", {}) or {}

    key_int = float(lighting.get("key_intensity", 3.8))
    amb_int = float(lighting.get("ambient_intensity", 0.55))
    rim_int = float(lighting.get("rim_intensity", 3.2))
    # Overall exposure multiplier so Critic visual inspection detects dark/bright lighting changes genuinely!
    exposure = max(0.06, min(2.4, (key_int * 0.16 + amb_int * 0.65)))

    bg_top_raw = _hex_rgb(env_def["bg"])
    bg_bot_raw = _hex_rgb(env_def["fog"])
    fog_rgb = tuple(min(255, int(c * (0.65 + exposure * 0.55))) for c in _hex_rgb(env_def["fog"]))
    accent_rgb = _hex_rgb(env_def["accent"])

    # Build vertical gradient background via NumPy
    ys = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    top_arr = np.array([min(255, c * (0.4 + exposure * 0.6)) for c in bg_top_raw], dtype=np.float32)
    bot_arr = np.array([min(255, c * (0.45 + exposure * 0.7)) for c in bg_bot_raw], dtype=np.float32)
    grad_row = top_arr * (1.0 - ys) + bot_arr * ys
    bg_arr = np.broadcast_to(grad_row[:, None, :], (height, width, 3)).astype(np.uint8).copy()

    img = Image.fromarray(bg_arr, mode="RGB")
    draw = ImageDraw.Draw(img, "RGBA")

    # Subtle animated volumetric light shafts for deep_ocean
    if env == "deep_ocean" and world.get("volumetric_fog", True):
        for r_i in range(4):
            rx = int(width * (0.18 + r_i * 0.21) + math.sin(global_t_s * 0.35 + r_i * 1.7) * 28)
            spread = int(width * 0.085)
            alpha = int(min(48, 16 * exposure))
            draw.polygon(
                [(rx - spread // 3, 0), (rx + spread // 3, 0), (rx + spread, height), (rx - spread, height)],
                fill=(accent_rgb[0], accent_rgb[1], accent_rgb[2], alpha),
            )

    # Camera setup
    pose = interpolate_keyframes(active_sc.get("camera", {}).get("keyframes_3d", []), local_t)
    fov_deg = max(12.0, min(110.0, float(pose.get("fov_deg", 35.0))))
    f_px = (height * 0.5) / math.tan(math.radians(fov_deg) * 0.5)
    cam_pos, right, up, fwd = _build_camera_basis(pose)
    light_dir = _norm(tuple(float(v) for v in lighting.get("key_pos", [4.2, 5.2, 4.0])))
    fog_density = 0.075 if (world.get("volumetric_fog", True) and env == "deep_ocean") else 0.035
    if env == "gray_asset_stage":
        fog_density = 0.0

    # Perspective seabed / floor grid
    floor_c = _lerp_rgb(_hex_rgb(env_def["floor"]), accent_rgb, 0.14)
    grid_col = (
        min(255, int(floor_c[0] * (0.5 + exposure * 0.65))),
        min(255, int(floor_c[1] * (0.5 + exposure * 0.65))),
        min(255, int(floor_c[2] * (0.5 + exposure * 0.65))),
        130,
    )
    for g in range(-8, 9, 2):
        p1 = _project((g, 0.0, -8.0), cam_pos, right, up, fwd, width, height, f_px)
        p2 = _project((g, 0.0, 8.0), cam_pos, right, up, fwd, width, height, f_px)
        if p1 and p2:
            draw.line([(p1[0], p1[1]), (p2[0], p2[1])], fill=grid_col, width=1)
        p3 = _project((-8.0, 0.0, g), cam_pos, right, up, fwd, width, height, f_px)
        p4 = _project((8.0, 0.0, g), cam_pos, right, up, fwd, width, height, f_px)
        if p3 and p4:
            draw.line([(p3[0], p3[1]), (p4[0], p4[1])], fill=grid_col, width=1)

    # Physics state for objects & characters at global_t_s
    phys = simulate_world_at_time(
        project.get("objects", []),
        project.get("characters", []),
        world,
        global_t_s,
    )

    drawables = []
    rendered = {}
    labels = Image.new("I", img.size) if ground_truth is not None else None
    label_draw = ImageDraw.Draw(labels) if labels is not None else None

    def register(entity_id, kind, position, **details):
        if entity_id not in rendered:
            rendered[entity_id] = {
                "id": entity_id, "kind": kind, "position_m": list(position),
                "label": len(rendered) + 1, **details,
            }
        return rendered[entity_id]["label"]

    def add_box(center, scale, rot, base_rgb, em_rgb=(0, 0, 0), em_str=0.0, label=0):
        for face_pts, wn in _box_faces(center, scale, rot):
            proj = [_project(fp, cam_pos, right, up, fwd, width, height, f_px) for fp in face_pts]
            if any(p is None for p in proj):
                continue
            avg_z = sum(p[2] for p in proj) / 4.0
            diff = max(0.0, _dot(wn, light_dir))
            shade = min(1.8, (amb_int * 0.45 + diff * key_int * 0.28 + max(0.0, -wn[2]) * rim_int * 0.08))
            lit = (
                min(255, int(base_rgb[0] * shade + em_rgb[0] * em_str * 0.55)),
                min(255, int(base_rgb[1] * shade + em_rgb[1] * em_str * 0.55)),
                min(255, int(base_rgb[2] * shade + em_rgb[2] * em_str * 0.55)),
            )
            fog_t = 1.0 - math.exp(-fog_density * max(0.0, avg_z - 1.5))
            col = _lerp_rgb(lit, fog_rgb, fog_t)
            edge = _lerp_rgb(col, (min(255, col[0] + 38), min(255, col[1] + 46), min(255, col[2] + 54)), 0.45)
            drawables.append((avg_z, label, ([(p[0], p[1]) for p in proj], col, edge)))

    # Add persistent world objects
    for obj in project.get("objects", []):
        oid = obj.get("id", "")
        st = phys["objects"].get(oid, {"position": obj.get("position", [0, 1, 0]), "rotation": [0, 0, 0], "scale": obj.get("scale", [1, 1, 1])})
        label = register(oid, "object", st["position"], scale_m=st["scale"], rotation=st["rotation"])
        mat = obj.get("material", {}) or {}
        base_c = _hex_rgb(mat.get("color", "#1f2f40"))
        em_c = _hex_rgb(mat.get("emissive", "#000000"))
        em_s = float(mat.get("emissive_intensity", 0.0)) * (0.85 + 0.25 * math.sin(global_t_s * 2.4))
        geom = obj.get("geometry", "monolith")
        if geom == "ring":
            # Render rotating bioluminescent ring as 12 orbiting segments
            pos = st["position"]
            rad = st["scale"][0]
            rot_y = st["rotation"][1]
            for seg in range(12):
                a = (seg / 12.0) * math.tau + rot_y
                sx = pos[0] + math.cos(a) * rad
                sy = pos[1] + math.sin(a) * rad * 0.55
                sz = pos[2] + math.sin(a) * rad * 0.35
                add_box((sx, sy, sz), (0.34, 0.16, 0.16), (0.0, a, 0.0), base_c, em_c, em_s, label)
        else:
            add_box(st["position"], st["scale"], st["rotation"], base_c, em_c, em_s, label)
            if geom == "monolith" and em_s > 0.1:
                # Glowing core emitter seam on monolith front face
                p = st["position"]
                add_box((p[0], p[1], p[2] + st["scale"][2] * 0.52), (0.12, st["scale"][1] * 0.72, 0.06), (0, 0, 0), em_c, em_c, em_s * 1.4, label)

    # Add persistent characters
    for ch in project.get("characters", []):
        cid = ch.get("id", "explorer_01")
        st = phys["characters"].get(cid, {"position": ch.get("base_position", [-1.15, 0.0, 1.65])})
        cx, cy, cz = st["position"]
        movement = (active_sc.get("movements") or {}).get(cid)
        if movement:
            cx, cy, cz = position_at(validate_payload(movement["payload"]), local_t)
        atlas = ch.get("expression_atlas")
        if atlas:
            if (not any(beat["id"] == cid for beat in active_sc.get("characters", []))
                    and cid not in active_sc.get("expressions", {})
                    and cid not in (active_sc.get("movements") or {})):
                continue
            take = active_sc.get("expressions", {}).get(cid)
            cell = cell_at(take["cypher"], math.floor(local_t * 1000 + 1e-7)) if take else "A1"
            sprite = atlas_cells(atlas["png"])[CELLS.index(cell)]
            center = (cx, cy + atlas["center_y_m"], cz)
            label = register(cid, "expression_atlas", center, expression=cell)
            projected = _project(center, cam_pos, right, up, fwd, width, height, f_px)
            if projected:
                x, y, depth = projected
                side = max(1, round(atlas["height_m"] * f_px / depth))
                # Resize only the part that intersects the viewport so a close-up stays bounded.
                left, top = round(x - side / 2), round(y - side / 2)
                box = (max(0, left), max(0, top), min(width, left + side), min(height, top + side))
                if box[0] < box[2] and box[1] < box[3]:
                    crop = tuple((p - origin) * sprite.width / side for p, origin in zip(box, (left, top, left, top)))
                    tile = sprite.resize((box[2] - box[0], box[3] - box[1]), Image.Resampling.LANCZOS, box=crop)
                    drawables.append((depth, label, (tile, box)))
            continue
        label = register(cid, "character", (cx, cy, cz))
        suit = _hex_rgb("#334155")
        helmet = _hex_rgb("#cbd5e1")
        # Legs, torso, shoulders, head/visor
        add_box((cx - 0.11, cy + 0.45, cz), (0.15, 0.9, 0.18), (0, 0, 0), suit, label=label)
        add_box((cx + 0.11, cy + 0.45, cz), (0.15, 0.9, 0.18), (0, 0, 0), suit, label=label)
        add_box((cx, cy + 1.18, cz), (0.44, 0.56, 0.24), (0, 0, 0), suit, label=label)
        add_box((cx, cy + 1.45, cz), (0.58, 0.15, 0.26), (0, 0, 0), _lerp_rgb(suit, accent_rgb, 0.35), accent_rgb, 0.35, label)
        add_box((cx, cy + 1.72, cz), (0.28, 0.28, 0.28), (0, 0, 0), helmet, accent_rgb, 0.75, label)

    # Painter's algorithm sort (far -> near)
    drawables.sort(key=lambda item: item[0], reverse=True)
    for _, label, payload in drawables:
        if len(payload) == 2:
            tile, box = payload
            alpha = tile.getchannel("A")
            img.paste(tile, box[:2], alpha)
            if labels is not None:
                labels.paste(label, box, alpha.point(lambda value: 255 if value >= 128 else 0))
        else:
            points, fill_color, outline = payload
            draw.polygon(points, fill=fill_color, outline=outline)
            if label_draw is not None:
                label_draw.polygon(points, fill=label)

    # Bioluminescent radial halo around glowing structure
    if env == "deep_ocean" and project.get("objects"):
        st0 = phys["objects"].get(project["objects"][0]["id"])
        if st0:
            hp = _project(st0["position"], cam_pos, right, up, fwd, width, height, f_px)
            if hp:
                rad = int(max(18, min(110, 1.4 * f_px / hp[2])))
                for k in range(3, 0, -1):
                    r = rad * k // 2
                    a = int(min(36, 11 * exposure))
                    draw.ellipse((hp[0] - r, hp[1] - r, hp[0] + r, hp[1] + r), fill=(accent_rgb[0], accent_rgb[1], accent_rgb[2], a))

    # Drifting marine snow / atmospheric particles
    if env not in ("gray_asset_stage", "noir_studio"):
        for i in range(len(_PARTICLES)):
            px = float(_PARTICLES[i, 0]) + math.sin(global_t_s * 0.4 + i) * 0.35
            py = float(_PARTICLES[i, 1]) + math.cos(global_t_s * 0.28 + i * 0.7) * 0.25
            pz = float(_PARTICLES[i, 2])
            pp = _project((px, py, pz), cam_pos, right, up, fwd, width, height, f_px)
            if pp and 0 <= pp[0] < width and 0 <= pp[1] < height:
                sz = 2 if pp[2] < 5.5 else 1
                alpha = int(max(30, min(190, 210 / (1.0 + pp[2] * 0.25))))
                draw.ellipse((pp[0] - sz, pp[1] - sz, pp[0] + sz, pp[1] + sz), fill=(accent_rgb[0] // 2 + 125, accent_rgb[1] // 2 + 125, 255, alpha))

    title = active_sc.get("screen_title")
    if title:
        # An opaque title panel also masks world entities for visibility measurements.
        panel = (0, 0, round(width * .43), height - 1)
        draw.rectangle(panel, fill="#101e1b")
        if label_draw is not None:
            label_draw.rectangle(panel, fill=0)
        margin = round(width * .05)
        draw.rectangle((margin, height * .20, margin + width * .048, height * .212), fill="#e6a270")
        for key, fraction, vertical, color in (
            ("brand", .032, .25, "#e6a270"),
            ("headline", .093, .34, "#f6efdf"),
            ("detail", .044, .63, "#c8d8cc"),
            ("action", .040, .76, "#ffbc8a"),
        ):
            value = title.get(key, "")
            if not value:
                continue
            font = _get_font(max(12, round(height * fraction)))
            for size in range(round(height * fraction), 9, -1):
                font = _get_font(size)
                if max(draw.textlength(line, font=font) for line in value.splitlines()) < width * .34:
                    break
            draw.multiline_text((margin, height * vertical), value, font=font, fill=color, spacing=3)

    # Cinema letterbox bars
    bar_h = max(14, int(height * 0.065))
    draw.rectangle((0, 0, width, bar_h), fill=(4, 7, 12, 235))
    draw.rectangle((0, height - bar_h, width, height), fill=(4, 7, 12, 235))

    if label_draw is not None:
        label_draw.rectangle((0, 0, width, bar_h), fill=0)
        label_draw.rectangle((0, height - bar_h, width, height), fill=0)
    if ground_truth is not None:
        mask = np.asarray(labels)
        for entity in rendered.values():
            ys, xs = np.nonzero(mask == entity.pop("label"))
            entity["visible_pixels"] = int(xs.size)
            entity["bbox_px"] = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1] if xs.size else None
        ground_truth.update(scene_id=active_sc["id"], time_s=global_t_s, camera=pose, lighting=lighting,
                            entities=list(rendered.values()))

    if show_hud:
        font_sm = _get_font(max(10, int(height * 0.032)))
        cam_id = active_sc.get("camera", {}).get("move_id", "dolly_in")
        lens = int(round(float(pose.get("lens_mm", 35))))
        draw.text((12, max(2, (bar_h - 14) // 2)), f"OPENCINEMA  |  {active_sc.get('id', 'S01')} — {active_sc.get('scene', '')}", fill=(226, 232, 240, 235), font=font_sm)
        draw.text((width - 180, max(2, (bar_h - 14) // 2)), f"{cam_id} · {lens}mm · {global_t_s:05.2f}s", fill=(56, 189, 248, 235), font=font_sm)

    if show_subtitles and active_sc.get("dialogue"):
        font_sub = _get_font(max(11, int(height * 0.038)))
        txt = f'"{active_sc["dialogue"]}"'
        bbox = draw.textbbox((0, 0), txt, font=font_sub)
        tw = bbox[2] - bbox[0]
        draw.text(((width - tw) // 2, height - bar_h + max(2, (bar_h - 16) // 2)), txt, fill=(248, 250, 252, 245), font=font_sub)

    return img
