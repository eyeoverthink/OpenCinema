"""
Deterministic 3D Physics Engine for OpenCinema v0.1.
Simulates world objects & characters consistently at any timestamp t_s across:
  - deep_ocean (gravity + upward buoyancy + fluid drag + gentle sinusoidal ocean currents + bobbing)
  - land / studio (gravity + floor collision with restitution bounce)
"""

from __future__ import annotations

import math
from typing import Any


def simulate_world_at_time(
    objects: list[dict[str, Any]],
    characters: list[dict[str, Any]],
    world: dict[str, Any],
    t_s: float,
) -> dict[str, Any]:
    env = str(world.get("environment", "deep_ocean"))
    gravity = float(world.get("gravity", -9.81))
    fluid_density = float(world.get("fluid_density", 1.025 if env == "deep_ocean" else 0.0))
    is_underwater = env == "deep_ocean" or fluid_density > 0.2

    dt = 1.0 / 24.0
    steps = max(0, int(round(max(0.0, t_s) / dt)))
    # Cap simulation step count for instant scrubbing on very long movies
    eff_steps = min(steps, 480)

    obj_states: dict[str, dict[str, Any]] = {}
    for idx, obj in enumerate(objects):
        oid = obj.get("id", f"obj_{idx}")
        base_pos = [float(v) for v in obj.get("position", [0.0, 0.0, 0.0])]
        base_rot = [float(v) for v in obj.get("rotation", [0.0, 0.0, 0.0])]
        scale = [float(v) for v in obj.get("scale", [1.0, 1.0, 1.0])]
        phys = obj.get("physics", {}) or {}

        dynamic = bool(phys.get("dynamic", False))
        mass = max(0.1, float(phys.get("mass", 1.0)))
        buoyancy = float(phys.get("buoyancy", 1.0 if is_underwater else 0.0))
        drag = max(0.0, float(phys.get("drag", 0.35 if is_underwater else 0.02)))
        restitution = max(0.0, min(0.95, float(phys.get("restitution", 0.35))))
        bob_amp = float(phys.get("bob_amplitude", 0.08 if is_underwater else 0.0))
        bob_freq = float(phys.get("bob_freq", 0.7))

        x, y, z = base_pos
        rx, ry, rz = base_rot
        vx = vy = vz = 0.0
        min_y = scale[1] * 0.5

        if dynamic and eff_steps > 0:
            for s in range(eff_steps):
                st = s * dt
                if is_underwater:
                    # Buoyant equilibrium + gentle underwater current drift
                    f_grav = gravity * mass
                    f_buoy = -gravity * mass * buoyancy
                    f_curr_x = math.sin(st * 0.45 + idx * 1.3) * 0.25
                    f_curr_z = math.cos(st * 0.38 + idx * 0.9) * 0.18
                    ax = (f_curr_x - drag * vx) / mass
                    ay = (f_grav + f_buoy - drag * vy) / mass
                    az = (f_curr_z - drag * vz) / mass
                    vx += ax * dt
                    vy += ay * dt
                    vz += az * dt
                    x += vx * dt
                    y += vy * dt
                    z += vz * dt
                    if y < min_y * 0.4:
                        y = min_y * 0.4
                        vy = abs(vy) * restitution
                else:
                    # Land gravity with floor collision restitution
                    ay = gravity - (drag * vy) / mass
                    vy += ay * dt
                    y += vy * dt
                    if y < min_y:
                        y = min_y
                        if abs(vy) > 0.05:
                            vy = -vy * restitution
                        else:
                            vy = 0.0

        # Harmonic bobbing & slow monumental drift for glowing/ring props
        if bob_amp > 0:
            y += math.sin(t_s * bob_freq + idx * 1.1) * bob_amp
            ry += math.sin(t_s * 0.3 + idx) * 0.12 if obj.get("geometry") == "ring" else 0.0
        if obj.get("geometry") == "ring":
            ry += t_s * 0.42
            rx += math.sin(t_s * 0.55) * 0.18

        obj_states[oid] = {
            "id": oid,
            "position": [round(x, 4), round(y, 4), round(z, 4)],
            "rotation": [round(rx, 4), round(ry, 4), round(rz, 4)],
            "scale": [round(v, 4) for v in scale],
            "underwater": is_underwater,
        }

    char_states: dict[str, dict[str, Any]] = {}
    for idx, ch in enumerate(characters):
        cid = ch.get("id", f"char_{idx}")
        bp = [float(v) for v in ch.get("base_position", ch.get("position", [0.0, 0.0, 1.5]))]
        breath = math.sin(t_s * (1.15 if is_underwater else 1.8) + idx) * (0.06 if is_underwater else 0.025)
        char_states[cid] = {
            "id": cid,
            "position": [round(bp[0], 4), round(bp[1] + breath, 4), round(bp[2], 4)],
            "breath_offset": round(breath, 4),
            "sway_rad": round(math.sin(t_s * 0.8 + idx) * (0.05 if is_underwater else 0.015), 4),
        }

    return {
        "t_s": round(t_s, 3),
        "environment": env,
        "underwater": is_underwater,
        "objects": obj_states,
        "characters": char_states,
    }
