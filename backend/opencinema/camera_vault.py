"""
46-Move AI Cinematography Camera Vault (7 Categories) + aliases (e.g. slow_dolly_in),
4-Part Camera Formula, 1-Move-Per-Shot & Scene/Camera separation linters,
and parametric 3D camera pose evaluator & keyframe baker.
"""

from __future__ import annotations

import math
import re
from typing import Any

CAMERA_CATEGORIES: list[str] = [
    "Pan/Tilt",
    "Zoom/Lens",
    "Dolly/Track",
    "Physical Moves",
    "Human Camera",
    "Drone/Crane",
    "Specials",
]

SENSOR_WIDTH_MM = 36.0
SENSOR_HEIGHT_16_9_MM = 20.25

CAMERA_VAULT: list[dict[str, Any]] = [
    # Pan/Tilt (7)
    {"id": "static_shot", "code": "01", "name": "Static Shot", "category": "Pan/Tilt", "movement": "Locked-off tripod camera with zero translation, pan, tilt, or zoom", "speed": "Completely still and composed throughout", "framing": "Subject balanced on rule-of-thirds with clean headroom", "end": "Identical locked frame holding the final beat", "default_lens_mm": 50.0, "energy": 0.15},
    {"id": "pan_right", "code": "02", "name": "Pan Right", "category": "Pan/Tilt", "movement": "Smooth horizontal nodal rotation rightward", "speed": "Measured cinema-head pan with feathered ease", "framing": "Horizon stays level as subject reveals from right", "end": "Rests cleanly on the newly revealed focal subject", "default_lens_mm": 35.0, "energy": 0.35},
    {"id": "pan_left", "code": "02B", "name": "Pan Left", "category": "Pan/Tilt", "movement": "Smooth horizontal nodal rotation leftward", "speed": "Measured cinema-head pan with feathered ease", "framing": "Horizon stays level sweeping right to left", "end": "Settles on left-side anchor subject", "default_lens_mm": 35.0, "energy": 0.35},
    {"id": "whip_pan_right", "code": "03", "name": "Whip Pan Right", "category": "Pan/Tilt", "movement": "Rapid horizontal nodal snap rotation rightward", "speed": "Explosive acceleration with directional blur", "framing": "Constant eye-line height across transition", "end": "Locks crisply onto right target subject", "default_lens_mm": 35.0, "energy": 0.92},
    {"id": "whip_pan_left", "code": "03B", "name": "Whip Pan Left", "category": "Pan/Tilt", "movement": "Rapid horizontal nodal snap rotation leftward", "speed": "Explosive acceleration with directional blur", "framing": "Consistent eye-line horizon during snap", "end": "Snaps into sharp focus on left reaction subject", "default_lens_mm": 35.0, "energy": 0.92},
    {"id": "tilt_up", "code": "04", "name": "Tilt Up", "category": "Pan/Tilt", "movement": "Smooth vertical pitch rotation upward", "speed": "Deliberate rise building anticipation", "framing": "Vertical axis centered from ground to apex", "end": "Lands on hero face or towering structure", "default_lens_mm": 35.0, "energy": 0.4},
    {"id": "tilt_down", "code": "04B", "name": "Tilt Down", "category": "Pan/Tilt", "movement": "Smooth vertical pitch rotation downward", "speed": "Controlled descent guiding attention down", "framing": "Vertical axis centered moving toward floor", "end": "Rests squarely on prop or grounded reveal", "default_lens_mm": 35.0, "energy": 0.35},
    # Zoom/Lens (6)
    {"id": "slow_zoom_in", "code": "05", "name": "Slow Zoom In", "category": "Zoom/Lens", "movement": "Pure optical focal-length push inward", "speed": "Hypnotically slow linear lens creep", "framing": "Central subject compresses against background", "end": "Tight intimate framing isolating eyes", "default_lens_mm": 50.0, "energy": 0.35},
    {"id": "slow_zoom_out", "code": "05B", "name": "Slow Zoom Out", "category": "Zoom/Lens", "movement": "Pure optical focal-length pull outward", "speed": "Gradual contemplative widening", "framing": "Subject stays anchored dead-center", "end": "Wide tableau emphasizing isolation", "default_lens_mm": 50.0, "energy": 0.3},
    {"id": "fast_zoom_in", "code": "06", "name": "Fast Zoom In", "category": "Zoom/Lens", "movement": "Rapid optical telephoto push inward", "speed": "Brisk punchy snap-in with crisp stop", "framing": "Target locked inside center crosshair", "end": "Tight close-up heightening tension", "default_lens_mm": 50.0, "energy": 0.78},
    {"id": "fast_zoom_out", "code": "06B", "name": "Fast Zoom Out", "category": "Zoom/Lens", "movement": "Rapid optical widening outward", "speed": "Brisk pull-back decelerating softly", "framing": "Subject shrinks quickly centered", "end": "Expansive wide composition revealing scale", "default_lens_mm": 50.0, "energy": 0.75},
    {"id": "crash_zoom_in", "code": "07A", "name": "Crash Zoom In", "category": "Zoom/Lens", "movement": "Aggressive ultra-fast optical snap inward", "speed": "Instantaneous whip-like focal punch", "framing": "Focal prop violently fills center", "end": "Extreme close-up punctuated by stillness", "default_lens_mm": 65.0, "energy": 0.98},
    {"id": "crash_zoom_out", "code": "07B", "name": "Crash Zoom Out", "category": "Zoom/Lens", "movement": "Aggressive ultra-fast optical snap outward", "speed": "Instantaneous focal rebound reveal", "framing": "Core subject pinned center as world rushes in", "end": "Stark wide frame exposing full environment", "default_lens_mm": 65.0, "energy": 0.95},
    # Dolly/Track (9)
    {"id": "dolly_in", "code": "08", "name": "Dolly In", "category": "Dolly/Track", "movement": "Physical straight-line track push toward subject", "speed": "Steady weighted glide with real parallax", "framing": "Subject holds center-third balance", "end": "Intimate medium close-up with natural depth", "default_lens_mm": 35.0, "energy": 0.45},
    {"id": "dolly_out", "code": "09", "name": "Dolly Out", "category": "Dolly/Track", "movement": "Physical straight-line track pull away from subject", "speed": "Smooth somber retreat at constant velocity", "framing": "Foreground elements deepen perspective", "end": "Wide cinematic frame isolating subject", "default_lens_mm": 35.0, "energy": 0.35},
    {"id": "tracking_shot", "code": "16", "name": "Tracking Shot", "category": "Dolly/Track", "movement": "Physical dolly traveling forward alongside axis", "speed": "Fluid stride pace locked to human rhythm", "framing": "Subject crisp in leading third", "end": "Balanced medium composition opening ahead", "default_lens_mm": 35.0, "energy": 0.58},
    {"id": "follow_ots", "code": "17", "name": "Follow OTS", "category": "Dolly/Track", "movement": "Over-the-shoulder forward track behind right shoulder", "speed": "Responsive walking pace mirroring torso", "framing": "Shoulder anchors foreground left", "end": "Close OTS as destination dominates frame", "default_lens_mm": 40.0, "energy": 0.55},
    {"id": "reverse_tracking", "code": "18", "name": "Reverse Tracking", "category": "Dolly/Track", "movement": "Backward-moving lead dolly ahead of subject", "speed": "Steady retreating pace matching forward gait", "framing": "Subject centered waist-up", "end": "Strong frontal hero medium shot", "default_lens_mm": 35.0, "energy": 0.55},
    {"id": "side_tracking", "code": "19", "name": "Side Tracking", "category": "Dolly/Track", "movement": "Lateral parallel track sliding alongside profile", "speed": "Consistent horizontal glide", "framing": "Clean 90-degree profile at chest height", "end": "Composed profile tableau", "default_lens_mm": 50.0, "energy": 0.52},
    {"id": "low_tracking", "code": "20", "name": "Low Tracking", "category": "Dolly/Track", "movement": "Low-slung floor-skimming forward dolly", "speed": "Driven insistent low-angle push", "framing": "Dramatic upward perspective elongating subject", "end": "Imposing heroic low-angle frame", "default_lens_mm": 24.0, "energy": 0.68},
    {"id": "vehicle_tracking", "code": "21", "name": "Vehicle Tracking", "category": "Dolly/Track", "movement": "High-speed stabilized Russian-arm tracking run", "speed": "Swift aerodynamic acceleration", "framing": "Subject anchored in leading third", "end": "Heroic three-quarter front lock", "default_lens_mm": 32.0, "energy": 0.85},
    {"id": "chase_shot", "code": "22", "name": "Chase Shot", "category": "Dolly/Track", "movement": "Urgent low rear pursuit track closing distance", "speed": "Fast relentless surging acceleration", "framing": "Back and shoulders center the frame", "end": "Tight close pursuit heading into climax", "default_lens_mm": 24.0, "energy": 0.9},
    # Physical Moves (11)
    {"id": "truck_right", "code": "10", "name": "Truck Right", "category": "Physical Moves", "movement": "Pure lateral translation right on straight axis", "speed": "Even mechanical glide", "framing": "Perpendicular foreground parallax", "end": "Reveals right-side depth and prop", "default_lens_mm": 35.0, "energy": 0.42},
    {"id": "truck_left", "code": "10B", "name": "Truck Left", "category": "Physical Moves", "movement": "Pure lateral translation left on straight axis", "speed": "Even mechanical glide", "framing": "Level horizon with clean verticals", "end": "Reveals left-side wall plane or subject", "default_lens_mm": 35.0, "energy": 0.42},
    {"id": "pedestal_up", "code": "11A", "name": "Pedestal Up", "category": "Physical Moves", "movement": "Pure vertical column elevation upward", "speed": "Silky hydraulic rise", "framing": "Parallel gaze climbs to eye height", "end": "Elevated eye-line composition", "default_lens_mm": 35.0, "energy": 0.38},
    {"id": "pedestal_down", "code": "11B", "name": "Pedestal Down", "category": "Physical Moves", "movement": "Pure vertical column descent downward", "speed": "Silky hydraulic drop", "framing": "Horizontal gaze keeps verticals straight", "end": "Low grounded frame", "default_lens_mm": 35.0, "energy": 0.36},
    {"id": "slider_right", "code": "12", "name": "Slider Right", "category": "Physical Moves", "movement": "Precision tabletop slider move 0.9m right", "speed": "Subtle whisper-quiet studio glide", "framing": "Foreground edge drifts cleanly left", "end": "Offset 3/4 composition with negative space", "default_lens_mm": 50.0, "energy": 0.3},
    {"id": "slider_left", "code": "12B", "name": "Slider Left", "category": "Physical Moves", "movement": "Precision tabletop slider move 0.9m left", "speed": "Subtle whisper-quiet studio glide", "framing": "Subject holds steady against shifting layers", "end": "Balanced intimate depth framing", "default_lens_mm": 50.0, "energy": 0.3},
    {"id": "push_past", "code": "13", "name": "Push Past", "category": "Physical Moves", "movement": "Linear push grazing closely past foreground prop", "speed": "Confident glide accelerating after clear", "framing": "Foreground edge wipes cleanly away", "end": "Unobstructed medium shot in full clarity", "default_lens_mm": 35.0, "energy": 0.52},
    {"id": "arc_right", "code": "14", "name": "Arc Right", "category": "Physical Moves", "movement": "Curved 60-degree clockwise rail arc pivoting on subject", "speed": "Lyrical balanced curve at constant radius", "framing": "Subject locked center as rim light sweeps", "end": "Dramatic 3/4 profile against fresh geometry", "default_lens_mm": 40.0, "energy": 0.52},
    {"id": "arc_left", "code": "14B", "name": "Arc Left", "category": "Physical Moves", "movement": "Curved 60-degree counter-clockwise rail arc", "speed": "Lyrical balanced curve at constant radius", "framing": "Subject pinned center while world rotates", "end": "Opposite 3/4 angle locking perspective", "default_lens_mm": 40.0, "energy": 0.52},
    {"id": "orbit_cw", "code": "15", "name": "Orbit CW", "category": "Physical Moves", "movement": "Sweeping 180-degree clockwise orbital revolution", "speed": "Monumental circular glide at constant radius", "framing": "Subject centered as lighting cycles organically", "end": "Opposite-axis reverse world tableau", "default_lens_mm": 35.0, "energy": 0.65},
    {"id": "orbit_ccw", "code": "15B", "name": "Orbit CCW", "category": "Physical Moves", "movement": "Sweeping 180-degree counter-clockwise orbital revolution", "speed": "Monumental circular glide at constant radius", "framing": "Subject anchored dead-center", "end": "Counter-axis continuity tableau", "default_lens_mm": 35.0, "energy": 0.65},
    # Human Camera (2)
    {"id": "handheld_shot", "code": "23", "name": "Handheld Shot", "category": "Human Camera", "movement": "Shoulder-mounted organic breathing drift", "speed": "Intimate documentary rhythm with subtle sway", "framing": "Alive slightly off-center reactive framing", "end": "Raw emotional pause close-to-medium frame", "default_lens_mm": 35.0, "energy": 0.62},
    {"id": "snorricam", "code": "24", "name": "Snorricam", "category": "Human Camera", "movement": "Body-mounted chest rig locked facing subject", "speed": "Immediate disorienting physical pulse", "framing": "Head and torso pinned center as walls sway", "end": "Tight psychological portrait", "default_lens_mm": 20.0, "energy": 0.84},
    # Drone/Crane (5)
    {"id": "crane_up", "code": "25", "name": "Crane Up", "category": "Drone/Crane", "movement": "Grand jib arm lifting upward and back", "speed": "Majestic sweeping rise into aerial overview", "framing": "Transitions from medium to high-angle wide", "end": "Elevated panorama revealing full set", "default_lens_mm": 28.0, "energy": 0.56},
    {"id": "crane_down", "code": "25B", "name": "Crane Down", "category": "Drone/Crane", "movement": "Grand jib arm descending to eye level", "speed": "Poised cinematic descent", "framing": "Contracts from overhead tableau into subject", "end": "Intimate eye-level medium shot", "default_lens_mm": 28.0, "energy": 0.54},
    {"id": "drone_push_in", "code": "26", "name": "Drone Push In", "category": "Drone/Crane", "movement": "Stabilized aerial forward glide descending inward", "speed": "Expansive frictionless forward flight", "framing": "Symmetry narrows toward solitary subject", "end": "Crisp medium-wide aerial lock", "default_lens_mm": 24.0, "energy": 0.66},
    {"id": "drone_pull_back", "code": "26B", "name": "Drone Pull Back", "category": "Drone/Crane", "movement": "Stabilized aerial retreat climbing skyward", "speed": "Sweeping bittersweet expansion", "framing": "Subject anchored below rising horizon", "end": "Monumental high wide finale", "default_lens_mm": 24.0, "energy": 0.6},
    {"id": "helicopter_shot", "code": "27", "name": "Helicopter Shot", "category": "Drone/Crane", "movement": "High-altitude banking aerial orbit", "speed": "Blockbuster wide arc with gentle bank roll", "framing": "Full architectural footprint centered", "end": "Commanding aerial establishing frame", "default_lens_mm": 35.0, "energy": 0.78},
    # Specials (6)
    {"id": "fpv", "code": "S1", "name": "FPV Dive", "category": "Specials", "movement": "Agile acrobatic banking dive through space", "speed": "High-velocity dive with dynamic roll recovery", "framing": "Forward horizon rushing toward subject", "end": "Levels out close in heroic framing", "default_lens_mm": 18.0, "energy": 0.96},
    {"id": "tilt_shift", "code": "S2", "name": "Tilt Shift", "category": "Specials", "movement": "High-angle miniature-plane lateral drift", "speed": "Dreamlike diorama-smooth translation", "framing": "Narrow horizontal focus band isolates subject", "end": "Poised architectural miniature frame", "default_lens_mm": 85.0, "energy": 0.34},
    {"id": "infinite_zoom", "code": "S3", "name": "Infinite Zoom", "category": "Specials", "movement": "Continuous optical-and-spatial dive inward", "speed": "Relentless exponential glide", "framing": "Nested frames expand past periphery", "end": "Arrival deep inside focal portal", "default_lens_mm": 35.0, "energy": 0.88},
    {"id": "earth_zoom_out", "code": "S4", "name": "Earth Zoom Out", "category": "Specials", "movement": "Exponential vertical pull-back to high orbit", "speed": "Accelerating logarithmic scale expansion", "framing": "Subject shrinks centered inside world", "end": "Stratospheric top-down vista", "default_lens_mm": 24.0, "energy": 0.94},
    {"id": "time_lapse", "code": "S5", "name": "Time Lapse", "category": "Specials", "movement": "Ultra-slow creeping track with time light sweep", "speed": "Measured mechanical crawl across hours", "framing": "Rock-solid lines while shadows sweep", "end": "Shifted atmospheric wide vista", "default_lens_mm": 28.0, "energy": 0.5},
    {"id": "pass_through", "code": "S6", "name": "Pass Through", "category": "Specials", "movement": "Bold axial push past subject plane into beyond", "speed": "Fluid hypnotic forward inertia", "framing": "Subject parts as lens dives past", "end": "Clean vista ready for match cut", "default_lens_mm": 24.0, "energy": 0.72},
]

MOVE_ALIASES: dict[str, str] = {
    "slow_dolly_in": "dolly_in",
    "slow_dolly_out": "dolly_out",
    "push_in": "dolly_in",
    "pull_back": "dolly_out",
    "orbit": "orbit_cw",
    "static": "static_shot",
    "locked_off": "static_shot",
    "handheld": "handheld_shot",
    "zoom_in": "slow_zoom_in",
    "zoom_out": "slow_zoom_out",
    "fpv_dive": "fpv",
    "tracking": "tracking_shot",
}

_BY_ID = {m["id"]: m for m in CAMERA_VAULT}
_BY_CODE = {m["code"].upper(): m for m in CAMERA_VAULT}


def resolve_move_id(name: str | None) -> str:
    if not name:
        return "static_shot"
    key = str(name).strip().lower().replace("-", "_").replace(" ", "_")
    if key in _BY_ID:
        return key
    if key in MOVE_ALIASES:
        return MOVE_ALIASES[key]
    if key.upper() in _BY_CODE:
        return _BY_CODE[key.upper()]["id"]
    return "dolly_in" if "dolly" in key else "static_shot"


def get_camera_move(id_or_code: str | None) -> dict[str, Any]:
    mid = resolve_move_id(id_or_code)
    return _BY_ID.get(mid, _BY_ID["static_shot"])


def query_camera_vault(category: str = "", query: str = "") -> list[dict[str, Any]]:
    cat = (category or "").strip().lower()
    q = (query or "").strip().lower()
    out = []
    for m in CAMERA_VAULT:
        if cat and cat != "all" and m["category"].lower() != cat:
            continue
        if q and q not in m["id"].lower() and q not in m["name"].lower() and q not in m["code"].lower() and q not in m["movement"].lower():
            continue
        out.append(m)
    return out


def build_camera_formula(move_or_id: str | dict[str, Any]) -> str:
    m = get_camera_move(move_or_id) if isinstance(move_or_id, str) else move_or_id
    return f"{m['name']}. Movement: {m['movement']}. Speed: {m['speed']}. Framing: {m['framing']}. End: {m['end']}."


_LEAK_PATTERNS = [
    ("pan", re.compile(r"\b(whip\s+pan|pan(?:s|ning|ned)?\s+(?:left|right|across))\b", re.I)),
    ("tilt", re.compile(r"\b(tilt(?:s|ing|ed)?\s+(?:up|down))\b", re.I)),
    ("dolly", re.compile(r"\b(dolly(?:\s+in|\s+out|ing)?)\b", re.I)),
    ("zoom", re.compile(r"\b(zoom(?:s|ing|ed)?(?:\s+in|\s+out)?|crash\s+zoom)\b", re.I)),
    ("orbit", re.compile(r"\b(orbit(?:s|ing|ed)?\s+(?:around|cw|ccw)?)\b", re.I)),
    ("crane", re.compile(r"\b(crane\s+(?:up|down|shot))\b", re.I)),
    ("camera pushes", re.compile(r"\b(camera\s+(?:pushes|pulls|pans|tilts|zooms|orbits))\b", re.I)),
]


def strip_camera_terms(text: str) -> str:
    out = str(text or "")
    for _, rx in _LEAK_PATTERNS:
        out = rx.sub("", out)
    return re.sub(r"\s{2,}", " ", out).strip()


def lint_camera_rules(scene_description: str, move_id: str) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    resolved = resolve_move_id(move_id)
    if resolved not in _BY_ID:
        errors.append({"rule": "ONE_MOVE_PER_SHOT", "message": f"Unknown move_id '{move_id}'."})
    leaked = [label for label, rx in _LEAK_PATTERNS if rx.search(scene_description or "")]
    if leaked:
        warnings.append({
            "rule": "SCENE_CAMERA_SEPARATION",
            "message": f"Scene description leaks camera words ({', '.join(leaked)}).",
        })
    return errors, warnings


def _clamp01(t: float) -> float:
    return 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)


def _ease_io(t: float) -> float:
    return 2 * t * t if t < 0.5 else 1 - ((-2 * t + 2) ** 2) / 2


def _ease_out(t: float) -> float:
    return 1 - ((1 - t) ** 3)


def _ease_in(t: float) -> float:
    return t * t * t


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def lens_to_fov_deg(lens_mm: float, sensor_h: float = SENSOR_HEIGHT_16_9_MM) -> float:
    safe = max(8.0, float(lens_mm or 35.0))
    return round(2.0 * math.degrees(math.atan(sensor_h / (2.0 * safe))), 3)


def eval_camera_pose(
    move_id: str,
    t_norm: float,
    subject: list[float] | tuple[float, float, float] = (0.0, 1.45, 0.0),
    base_dist: float = 5.4,
    lens_mm: float | None = None,
) -> dict[str, Any]:
    move = get_camera_move(move_id)
    mid = move["id"]
    raw_t = _clamp01(float(t_norm))
    e = _ease_io(raw_t)
    sx, sy, sz = float(subject[0]), float(subject[1]), float(subject[2])
    lens = float(lens_mm) if lens_mm else float(move["default_lens_mm"])

    pos = [sx, sy + 0.12, sz + base_dist]
    target = [sx, sy, sz]
    roll = 0.0

    if mid == "static_shot":
        pass
    elif mid == "pan_right":
        target = [sx + _lerp(-2.0, 2.0, e), sy, sz]
    elif mid == "pan_left":
        target = [sx + _lerp(2.0, -2.0, e), sy, sz]
    elif mid == "whip_pan_right":
        target = [sx + _lerp(-4.0, 1.2, _ease_out(min(1.0, raw_t * 1.8))), sy, sz]
    elif mid == "whip_pan_left":
        target = [sx + _lerp(4.0, -1.2, _ease_out(min(1.0, raw_t * 1.8))), sy, sz]
    elif mid == "tilt_up":
        pos = [sx, sy - 0.15, sz + base_dist]
        target = [sx, sy + _lerp(-1.4, 1.1, e), sz]
    elif mid == "tilt_down":
        pos = [sx, sy + 0.25, sz + base_dist]
        target = [sx, sy + _lerp(1.4, -0.9, e), sz]
    elif mid == "slow_zoom_in":
        lens = _lerp(32.0, 85.0, raw_t)
    elif mid == "slow_zoom_out":
        lens = _lerp(85.0, 28.0, raw_t)
    elif mid == "fast_zoom_in":
        lens = _lerp(28.0, 100.0, _ease_out(min(1.0, raw_t * 1.5)))
    elif mid == "fast_zoom_out":
        lens = _lerp(100.0, 24.0, _ease_out(min(1.0, raw_t * 1.5)))
    elif mid == "crash_zoom_in":
        lens = _lerp(24.0, 135.0, _ease_out(min(1.0, raw_t * 3.0)))
    elif mid == "crash_zoom_out":
        lens = _lerp(135.0, 22.0, _ease_out(min(1.0, raw_t * 3.0)))
    elif mid == "dolly_in":
        pos = [sx, sy + 0.1, sz + _lerp(base_dist * 1.25, base_dist * 0.48, e)]
        target = [sx, sy + _lerp(0.0, 0.15, e), sz]
    elif mid == "dolly_out":
        pos = [sx, sy + 0.1, sz + _lerp(base_dist * 0.48, base_dist * 1.45, e)]
    elif mid == "tracking_shot":
        pos = [sx + _lerp(-1.4, 0.5, raw_t), sy + 0.08, sz + _lerp(base_dist * 1.3, base_dist * 0.62, raw_t)]
    elif mid == "follow_ots":
        pos = [sx + 0.65, sy + 0.25, sz - _lerp(2.6, 1.4, e)]
        target = [sx - 0.1, sy, sz + 2.4]
    elif mid == "reverse_tracking":
        pos = [sx + _lerp(-0.35, 0.35, e), sy + 0.08, sz + _lerp(2.6, 5.8, raw_t)]
    elif mid == "side_tracking":
        pos = [sx + _lerp(-3.6, 3.6, raw_t), sy + 0.05, sz + 1.4]
    elif mid == "low_tracking":
        pos = [sx + _lerp(-0.7, 0.0, e), 0.45, sz + _lerp(base_dist * 1.25, base_dist * 0.58, e)]
        target = [sx, sy + 0.25, sz]
    elif mid == "vehicle_tracking":
        pos = [sx + _lerp(-4.8, 4.0, raw_t), 1.2, sz + _lerp(4.0, 3.0, e)]
        roll = math.sin(raw_t * math.pi) * -2.5
    elif mid == "chase_shot":
        pos = [sx + math.sin(raw_t * math.pi * 2) * 0.45, 1.4, sz - _lerp(5.2, 2.1, _ease_in(raw_t))]
        target = [sx, sy + 0.05, sz + 1.2]
        roll = math.sin(raw_t * math.pi * 2) * 3.5
    elif mid == "truck_right":
        pos = [sx + _lerp(-2.4, 2.4, e), sy + 0.05, sz + base_dist * 0.95]
        target = [sx + _lerp(-2.4, 2.4, e), sy, sz]
    elif mid == "truck_left":
        pos = [sx + _lerp(2.4, -2.4, e), sy + 0.05, sz + base_dist * 0.95]
        target = [sx + _lerp(2.4, -2.4, e), sy, sz]
    elif mid == "pedestal_up":
        pos = [sx, _lerp(0.6, 2.9, e), sz + base_dist]
        target = [sx, _lerp(0.6, 2.9, e), sz]
    elif mid == "pedestal_down":
        pos = [sx, _lerp(2.9, 0.6, e), sz + base_dist]
        target = [sx, _lerp(2.9, 0.6, e), sz]
    elif mid == "slider_right":
        pos = [sx + _lerp(-0.95, 0.95, e), sy + 0.05, sz + base_dist * 0.82]
    elif mid == "slider_left":
        pos = [sx + _lerp(0.95, -0.95, e), sy + 0.05, sz + base_dist * 0.82]
    elif mid == "push_past":
        pos = [sx + _lerp(-1.2, 0.2, e), sy + 0.06, sz + _lerp(base_dist * 1.32, base_dist * 0.5, e)]
    elif mid == "arc_right":
        a = _lerp(-0.55, 0.55, e)
        r = base_dist * 0.95
        pos = [sx + math.sin(a) * r, sy + 0.15, sz + math.cos(a) * r]
    elif mid == "arc_left":
        a = _lerp(0.55, -0.55, e)
        r = base_dist * 0.95
        pos = [sx + math.sin(a) * r, sy + 0.15, sz + math.cos(a) * r]
    elif mid == "orbit_cw":
        a = _lerp(-math.pi * 0.25, math.pi * 0.75, e)
        r = base_dist
        pos = [sx + math.sin(a) * r, sy + 0.22, sz + math.cos(a) * r]
    elif mid == "orbit_ccw":
        a = _lerp(math.pi * 0.25, -math.pi * 0.75, e)
        r = base_dist
        pos = [sx + math.sin(a) * r, sy + 0.22, sz + math.cos(a) * r]
    elif mid == "handheld_shot":
        bx = math.sin(raw_t * 6.3) * 0.12 + math.sin(raw_t * 13.7) * 0.03
        by = math.cos(raw_t * 5.1) * 0.07
        pos = [sx + bx, sy + 0.1 + by, sz + base_dist * 0.76]
        target = [sx + bx * 0.35, sy + 0.05 + by * 0.35, sz]
        roll = math.sin(raw_t * 4.4) * 1.5
    elif mid == "snorricam":
        sw = math.sin(raw_t * 8.0)
        pos = [sx + sw * 0.06, sy + 0.08, sz + 1.35]
        roll = sw * 4.5
    elif mid == "crane_up":
        pos = [sx + _lerp(-0.8, 1.0, e), _lerp(1.2, 5.4, e), sz + _lerp(base_dist * 0.85, base_dist * 1.6, e)]
    elif mid == "crane_down":
        pos = [sx + _lerp(1.0, -0.4, e), _lerp(5.4, 1.55, e), sz + _lerp(base_dist * 1.6, base_dist * 0.82, e)]
    elif mid == "drone_push_in":
        pos = [sx + _lerp(1.6, 0.0, e), _lerp(6.0, 2.0, e), sz + _lerp(base_dist * 2.1, base_dist * 0.76, e)]
    elif mid == "drone_pull_back":
        pos = [sx + _lerp(0.0, -1.8, e), _lerp(2.0, 6.5, e), sz + _lerp(base_dist * 0.76, base_dist * 2.25, e)]
    elif mid == "helicopter_shot":
        a = _lerp(-0.9, 1.2, raw_t)
        r = base_dist * 2.1
        pos = [sx + math.sin(a) * r, 5.5 + math.sin(raw_t * math.pi) * 1.2, sz + math.cos(a) * r]
        roll = math.sin(raw_t * math.pi) * -4.5
    elif mid == "fpv":
        dive = _ease_io(raw_t)
        pos = [sx + math.sin(raw_t * math.pi * 1.6) * 3.8 * (1 - dive * 0.8), _lerp(6.8, 1.5, dive), sz + _lerp(9.8, 2.4, dive)]
        roll = math.sin(raw_t * math.pi * 2) * 16.0 * (1 - dive * 0.65)
    elif mid == "tilt_shift":
        pos = [sx + _lerp(-2.2, 2.2, e), 5.8, sz + 7.5]
        target = [sx, sy - 0.35, sz]
    elif mid == "infinite_zoom":
        pos = [sx, sy + 0.1, sz + _lerp(base_dist * 1.8, 1.15, _ease_in(raw_t))]
        lens = _lerp(24.0, 92.0, raw_t)
    elif mid == "earth_zoom_out":
        ex = raw_t ** 2.4
        pos = [sx, _lerp(sy + 0.1, 18.0, ex), sz + _lerp(2.6, 24.0, ex)]
    elif mid == "time_lapse":
        pos = [sx + _lerp(-1.6, 1.6, raw_t), 2.1, sz + base_dist * 1.2]
    elif mid == "pass_through":
        pos = [sx + _lerp(-0.15, 0.2, e), sy + 0.15, sz + _lerp(base_dist * 1.05, -base_dist * 0.85, e)]
        target = [sx, sy + 0.05, sz - 5.0]

    return {
        "pos": [round(v, 3) for v in pos],
        "target": [round(v, 3) for v in target],
        "up": [0.0, 1.0, 0.0],
        "lens_mm": round(lens, 3),
        "fov_deg": lens_to_fov_deg(lens),
        "roll_deg": round(roll, 3),
    }


def bake_camera_keyframes(
    move_id: str,
    duration_s: float = 6.0,
    fps: int = 24,
    subject: list[float] | tuple[float, float, float] = (0.0, 1.45, 0.0),
    lens_mm: float | None = None,
    samples: int = 25,
) -> list[dict[str, Any]]:
    dur = max(0.5, float(duration_s))
    rate = max(1, int(fps))
    total_frames = max(1, int(round(dur * rate)))
    kfs: list[dict[str, Any]] = []
    seen: set[int] = set()
    for i in range(samples + 1):
        t_norm = i / samples
        frame = int(round(t_norm * total_frames))
        if frame in seen and i != samples:
            continue
        seen.add(frame)
        pose = eval_camera_pose(move_id, t_norm, subject=subject, lens_mm=lens_mm)
        kfs.append({"t": round(t_norm * dur, 3), "frame": frame, **pose})
    return kfs


def interpolate_keyframes(keyframes: list[dict[str, Any]], local_t: float) -> dict[str, Any]:
    if not keyframes:
        return eval_camera_pose("static_shot", 0.0)
    if len(keyframes) == 1 or local_t <= keyframes[0]["t"]:
        return dict(keyframes[0])
    if local_t >= keyframes[-1]["t"]:
        return dict(keyframes[-1])
    for i in range(len(keyframes) - 1):
        a, b = keyframes[i], keyframes[i + 1]
        if a["t"] <= local_t <= b["t"]:
            span = max(1e-6, b["t"] - a["t"])
            u = (local_t - a["t"]) / span
            return {
                "t": round(local_t, 3),
                "frame": int(round(_lerp(a["frame"], b["frame"], u))),
                "pos": [round(_lerp(a["pos"][j], b["pos"][j], u), 3) for j in range(3)],
                "target": [round(_lerp(a["target"][j], b["target"][j], u), 3) for j in range(3)],
                "up": [0.0, 1.0, 0.0],
                "lens_mm": round(_lerp(a["lens_mm"], b["lens_mm"], u), 3),
                "fov_deg": round(_lerp(a["fov_deg"], b["fov_deg"], u), 3),
                "roll_deg": round(_lerp(a.get("roll_deg", 0.0), b.get("roll_deg", 0.0), u), 3),
            }
    return dict(keyframes[-1])
