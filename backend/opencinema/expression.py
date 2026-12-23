"""Portable Fraymus expression assets and scene-local timing."""

import base64
import binascii
from bisect import bisect_right
from functools import lru_cache
from io import BytesIO
import re
import wave

from PIL import Image
from pydantic import BaseModel, Field, field_validator

from .cypher_contract import ReferenceBinding

CELLS = tuple(f"{row}{col}" for row in "ABCD" for col in range(1, 5))
MAX_EMBEDDED = 4_000_000


def decode_embedded(value: str, mime: str) -> bytes:
    prefix = f"data:{mime};base64,"
    if not value.startswith(prefix) or len(value) > MAX_EMBEDDED:
        raise ValueError(f"Expected an embedded {mime} asset under 3 MB.")
    try:
        return base64.b64decode(value[len(prefix):], validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Invalid embedded base64 data.") from exc


@lru_cache(maxsize=8)
def atlas_cells(uri: str) -> tuple[Image.Image, ...]:
    with Image.open(BytesIO(decode_embedded(uri, "image/png")), formats=["PNG"]) as image:
        width, height = image.size
        if width != height or width % 4 or not 64 <= width <= 2048:
            raise ValueError("Use a square 4 by 4 PNG atlas (64–2048 pixels).")
        side = width // 4
        rgba = image.convert("RGBA")
        cells = tuple(
            rgba.crop((col * side, row * side, (col + 1) * side, (row + 1) * side))
            for row in range(4)
            for col in range(4)
        )
        if any(cell.getchannel("A").getbbox() is None for cell in cells):
            raise ValueError("The expression atlas contains an empty cell.")
        return cells


@lru_cache(maxsize=96)
def compile_cypher(code: str) -> tuple[tuple[int, ...], tuple[str, ...]]:
    tokens = [part for part in re.split(r"(?:\s+|,|->|→)+", code.strip().upper()) if part]
    if not 1 <= len(tokens) <= 1024:
        raise ValueError("Use 1 to 1024 expression cues.")
    ends = []
    cells = []
    for token in tokens:
        match = re.fullmatch(r"([A-D][1-4])(?::([0-9]{1,5}))?", token)
        if not match or not 20 <= (duration := int(match[2] or "180")) <= 10000:
            raise ValueError(f"Invalid expression cue {token[:30]!r}. Use A1:180 format.")
        ends.append((ends[-1] if ends else 0) + duration)
        cells.append(match[1])
    if ends[-1] > 60000:
        raise ValueError("An expression take is limited to 60 seconds.")
    return tuple(ends), tuple(cells)


def cell_at(code: str, ms: int) -> str:
    ends, cells = compile_cypher(code)
    return cells[min(len(cells) - 1, bisect_right(ends, ms))]


class ExpressionAtlas(BaseModel):
    png: str = Field(max_length=MAX_EMBEDDED)
    height_m: float = Field(default=1.05, gt=0, le=5)
    center_y_m: float = Field(default=1.56, ge=0, le=8)

    @field_validator("png")
    @classmethod
    def validate_png(cls, value: str) -> str:
        try:
            atlas_cells(value)
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise ValueError(f"Invalid expression atlas. {exc}") from exc
        return value


class ExpressionTake(BaseModel):
    cypher: str = Field(min_length=1, max_length=10000)
    reference_binding: ReferenceBinding | None = None

    @field_validator("cypher")
    @classmethod
    def validate_cypher(cls, value: str) -> str:
        compile_cypher(value)
        return value


def voice_duration(uri: str) -> float:
    try:
        with wave.open(BytesIO(decode_embedded(uri, "audio/wav")), "rb") as audio:
            frames = audio.getnframes()
            if audio.getsampwidth() != 2 or not 1 <= audio.getnchannels() <= 2 or not 8000 <= audio.getframerate() <= 48000:
                raise ValueError("Use mono or stereo 16-bit PCM WAV at 8–48 kHz.")
            if len(audio.readframes(frames)) != frames * audio.getsampwidth() * audio.getnchannels():
                raise ValueError("Truncated PCM data.")
            return frames / audio.getframerate()
    except (EOFError, wave.Error) as exc:
        raise ValueError("Invalid PCM WAV.") from exc
