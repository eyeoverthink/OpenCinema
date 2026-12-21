"""18% Neutral Mid-Gray Asset Sheets & Rule 7 (ASSET_PLATE_HYGIENE) Linter."""

from __future__ import annotations

import re
from typing import Any

NEUTRAL_18_GRAY = {
    "hex": "#777777",
    "rgb": [119, 119, 119],
    "linear": [0.18, 0.18, 0.18],
    "label": "18% neutral mid-gray",
}

CHARACTER_NEGATIVE = (
    "Avoid: white background, studio bounce glare, dramatic shadows, "
    "wide-angle distortion, head or face in full-body panels."
)

LOCATION_BANS = [
    "no sunbeams",
    "no god rays",
    "no rain streaks",
    "no overexposure",
    "no stray people",
    "no random vehicles",
]


def generate_asset_sheet(
    kind: str = "character_sheet",
    name: str = "Unnamed",
    description: str = "",
    wardrobe: str = "",
    crop_full_body_heads: bool = True,
) -> dict[str, Any]:
    if kind == "character_sheet":
        prompt = (
            f"3-panel character turnaround sheet (16:9, 2K) for {name} on solid flat "
            f"18% neutral mid-gray ({NEUTRAL_18_GRAY['hex']}) backdrop, shadowless lighting. "
            f"{description} {('Wardrobe: ' + wardrobe + '.') if wardrobe else ''} "
            "Panel 1 (left): crisp 3/4 face + shoulders close-up (single canonical face). "
            "Panel 2 (center): full-body front neutral stance, cropped cleanly at neck/collar (NO head or face). "
            "Panel 3 (right): full-body back neutral stance, cropped cleanly at neck/collar (NO head or face). "
            f"{CHARACTER_NEGATIVE}"
        ).strip()
        return {
            "kind": "character_sheet",
            "name": name,
            "background": NEUTRAL_18_GRAY,
            "single_face_rule": bool(crop_full_body_heads),
            "crop_full_body_heads": bool(crop_full_body_heads),
            "face_count": 1 if crop_full_body_heads else 2,
            "prompt": prompt,
            "negative_prompt": CHARACTER_NEGATIVE,
        }
    if kind == "prop_sheet":
        prompt = (
            f"2-view prop turnaround sheet (16:9, 2K) for {name} on solid flat "
            f"18% neutral mid-gray ({NEUTRAL_18_GRAY['hex']}) backdrop, shadowless neutral lighting. "
            f"{description} Left panel: full orthographic side profile. Right panel: 3/4 front hero view. "
            "Avoid: white background, harsh specular glare, cast drop shadows."
        ).strip()
        return {
            "kind": "prop_sheet",
            "name": name,
            "background": NEUTRAL_18_GRAY,
            "prompt": prompt,
        }
    ban_line = ", ".join(LOCATION_BANS)
    prompt = (
        f"Clean 3/4 architectural location plate (16:9, 2K) for {name}. {description} "
        f"Two intersecting walls matching camera height. Strict hygiene: {ban_line}."
    ).strip()
    return {
        "kind": "location_plate",
        "name": name,
        "background": NEUTRAL_18_GRAY,
        "ban_list": list(LOCATION_BANS),
        "prompt": prompt,
    }


def lint_asset_plate_hygiene(sheet: dict[str, Any]) -> list[dict[str, str]]:
    warnings: list[dict[str, str]] = []
    kind = sheet.get("kind", "character_sheet")
    bg_hex = str(sheet.get("background", {}).get("hex", "")).lower()
    raw_prompt = str(sheet.get("prompt", ""))
    positive = re.sub(r"Avoid:[^.]*\.?", "", raw_prompt, flags=re.I)
    positive = re.sub(r"Strict hygiene:[^.]*\.?", "", positive, flags=re.I)

    if bg_hex in ("#fff", "#ffffff") or re.search(r"\b(white\s+background|white\s+backdrop|white\s+studio)\b", positive, re.I):
        warnings.append({"rule": "ASSET_PLATE_HYGIENE", "message": "White background detected — must use 18% neutral mid-gray (#777777)."})
    if kind == "character_sheet" and (sheet.get("crop_full_body_heads") is False or sheet.get("face_count", 1) > 1):
        warnings.append({"rule": "ASSET_PLATE_HYGIENE", "message": "Character sheet violates Single-Face Rule (full-body panels must crop heads)."})
    if kind == "location_plate":
        bad = [t for t in ("sunbeams", "god rays", "rain streaks", "overexposure", "stray people", "random vehicles") if t in positive.lower()]
        if bad:
            warnings.append({"rule": "ASSET_PLATE_HYGIENE", "message": f"Location plate includes banned terms: {', '.join(bad)}."})
    return warnings
