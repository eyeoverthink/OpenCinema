"""
Local Audio Engine for OpenCinema v0.1:
  - Real spoken dialogue TTS using local Windows SAPI (System.Speech.Synthesis)
    passing text/voice/output strictly via environment variables (zero injection risk).
  - 48kHz 16-bit stereo procedural ambient score & SFX synthesizer (ocean_drone,
    sonar_ping, whoosh, riser, room_tone) with equal-power L/C/R/WIDE panning.
  - Automatic -4 dB ambience ducking under spoken dialogue.
  - Standard .srt subtitle file generator.
"""

from __future__ import annotations

from io import BytesIO
import math
import os
import subprocess
import wave
from pathlib import Path
from typing import Any

import numpy as np

from ..expression import decode_embedded


def list_sapi_voices() -> list[str]:
    if os.name != "nt":
        return []
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() | ForEach-Object { $_.VoiceInfo.Name }"],
            capture_output=True,
            text=True,
            timeout=6,
        )
        return [line.strip() for line in r.stdout.splitlines() if line.strip()]
    except Exception:
        return []


def synthesize_dialogue_wav(text: str, voice: str, out_wav: Path, target_sr: int = 48000) -> bool:
    """Synthesizes real spoken WAV via Windows SAPI using env-var parameter passing."""
    clean = str(text or "").strip()
    if not clean or os.name != "nt":
        return False
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    ps_script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "if ($env:OPENCINEMA_TTS_VOICE) { try { $s.SelectVoice($env:OPENCINEMA_TTS_VOICE) } catch {} }; "
        "$s.SetOutputToWaveFile($env:OPENCINEMA_TTS_OUT); "
        "$s.Speak($env:OPENCINEMA_TTS_TEXT); "
        "$s.Dispose()"
    )
    env = os.environ.copy()
    env["OPENCINEMA_TTS_TEXT"] = clean
    env["OPENCINEMA_TTS_VOICE"] = voice or ""
    env["OPENCINEMA_TTS_OUT"] = str(out_wav)
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            env=env,
            capture_output=True,
            timeout=20,
        )
        return res.returncode == 0 and out_wav.exists() and out_wav.stat().st_size > 100
    except Exception:
        return False


def _read_wav_mono_resampled(wav_path: Path | BytesIO, target_sr: int = 48000) -> np.ndarray:
    with wave.open(str(wav_path) if isinstance(wav_path, Path) else wav_path, "rb") as wf:
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        frames = wf.readframes(wf.getnframes())
    if sw == 2:
        data = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    elif sw == 1:
        data = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        return np.zeros(0, dtype=np.float32)
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    if sr != target_sr and len(data) > 1:
        new_len = int(round(len(data) * target_sr / sr))
        x_old = np.linspace(0.0, 1.0, len(data))
        x_new = np.linspace(0.0, 1.0, new_len)
        data = np.interp(x_new, x_old, data).astype(np.float32)
    return data


def _pan_gains(pan: str) -> tuple[float, float]:
    p = str(pan or "CENTER").upper()
    if p == "LEFT":
        return (0.95, 0.25)
    if p == "RIGHT":
        return (0.25, 0.95)
    if p == "WIDE":
        return (0.82, 0.82)
    return (0.707, 0.707)


def _fmt_srt_time(sec: float) -> str:
    ms = int(round(max(0.0, sec) * 1000))
    hrs, ms = divmod(ms, 3600000)
    mins, ms = divmod(ms, 60000)
    secs, ms = divmod(ms, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def generate_srt(project: dict[str, Any], out_srt: Path, max_duration_s: float | None = None) -> int:
    lines: list[str] = []
    idx = 1
    limit = float(max_duration_s) if max_duration_s else float(project.get("total_duration_s", 10.0))
    for sc in project.get("scenes", []):
        text = str(sc.get("dialogue", "")).strip()
        if not text:
            continue
        s0 = float(sc.get("start_s", 0.0))
        if s0 >= limit:
            continue
        s1 = min(limit, s0 + float(sc.get("duration", 5.0)) - 0.15)
        if s1 <= s0 + 0.2:
            continue
        lines.append(f"{idx}\n{_fmt_srt_time(s0 + 0.25)} --> {_fmt_srt_time(s1)}\n{text}\n")
        idx += 1
    out_srt.parent.mkdir(parents=True, exist_ok=True)
    out_srt.write_text("\n".join(lines), encoding="utf-8")
    return idx - 1


def build_movie_soundtrack(
    project: dict[str, Any],
    duration_s: float,
    out_wav: Path,
    work_dir: Path | None = None,
    sample_rate: int = 48000,
    enable_tts: bool = True,
) -> dict[str, Any]:
    dur = max(0.5, float(duration_s))
    n = int(math.ceil(dur * sample_rate))
    left = np.zeros(n, dtype=np.float32)
    right = np.zeros(n, dtype=np.float32)
    rng = np.random.default_rng(4242)

    cues = project.get("timeline", {}).get("sfx_cues", {}).get("cues", [])
    for idx, cue in enumerate(cues):
        i0 = max(0, int(float(cue.get("start_s", 0.0)) * sample_rate))
        i1 = min(n, int(float(cue.get("end_s", 0.0)) * sample_rate))
        length = i1 - i0
        if length <= 32:
            continue
        gain = min(0.85, 10.0 ** (float(cue.get("gain_db", -18)) / 20.0))
        gL, gR = _pan_gains(cue.get("pan", "WIDE"))
        patch = str(cue.get("synth_patch", "room_tone"))
        t = np.arange(length, dtype=np.float32) / sample_rate
        u = np.linspace(0.0, 1.0, length, dtype=np.float32)

        fade = min(length // 4, int(sample_rate * 0.08))
        env = np.ones(length, dtype=np.float32)
        if fade > 0:
            env[:fade] = np.linspace(0.0, 1.0, fade)
            env[-fade:] = np.linspace(1.0, 0.0, fade)

        if patch == "ocean_drone":
            noise = rng.normal(0.0, 0.08, length).astype(np.float32)
            # Simple moving-average lowpass for deep underwater rumble
            k = 32
            rumble = np.convolve(noise, np.ones(k, dtype=np.float32) / k, mode="same")
            pulse = 0.7 + 0.3 * np.sin(2 * np.pi * 0.25 * t)
            sL = (np.sin(2 * np.pi * 49.0 * t) * 0.42 + np.sin(2 * np.pi * 73.4 * t) * 0.2 + rumble) * pulse
            sR = (np.sin(2 * np.pi * 49.4 * t) * 0.42 + np.sin(2 * np.pi * 98.0 * t) * 0.16 + rumble) * pulse
        elif patch == "sonar_ping":
            ping_env = np.exp(-t * 3.1).astype(np.float32)
            sL = (np.sin(2 * np.pi * 880.0 * t) * 0.5 + np.sin(2 * np.pi * 1320.0 * t) * 0.22) * ping_env
            sR = (np.sin(2 * np.pi * 882.0 * t) * 0.45 + np.sin(2 * np.pi * 1760.0 * t) * 0.15) * ping_env
            env = np.ones(length, dtype=np.float32)
        elif patch == "riser":
            freq = 95.0 + (u ** 2.1) * 480.0
            phase = np.cumsum(2 * np.pi * freq / sample_rate)
            r_env = (u ** 1.6) * (1.0 - np.clip((u - 0.94) / 0.06, 0.0, 1.0))
            sL = np.sin(phase) * 0.5 * r_env
            sR = np.sin(phase + 0.4) * 0.5 * r_env
            env = np.ones(length, dtype=np.float32)
        elif patch == "whoosh":
            noise = rng.normal(0.0, 0.35, length).astype(np.float32)
            bell = np.sin(np.pi * u)
            sL = np.convolve(noise, np.ones(12, dtype=np.float32) / 12, mode="same") * bell
            sR = sL * 0.92
        else:
            noise = rng.normal(0.0, 0.05, length).astype(np.float32)
            sL = np.convolve(noise, np.ones(24, dtype=np.float32) / 24, mode="same") + np.sin(2 * np.pi * 55 * t) * 0.08
            sR = sL

        left[i0:i1] += sL * gL * gain * env
        right[i0:i1] += sR * gR * gain * env

    # Real spoken dialogue via local Windows SAPI TTS + -4dB ambience ducking
    tts_count = 0
    char_voices = {c.get("id"): c.get("voice", "Microsoft David Desktop") for c in project.get("characters", [])}
    tmp_dir = work_dir or out_wav.parent
    for sc in project.get("scenes", []):
        if not sc.get("voice_wav"):
            continue
        wav_bytes = decode_embedded(sc["voice_wav"], "audio/wav")
        mono = _read_wav_mono_resampled(BytesIO(wav_bytes), sample_rate)
        start_idx = round(float(sc.get("start_s", 0.0)) * sample_rate)
        end_idx = min(n, start_idx + len(mono))
        if 0 <= start_idx < end_idx:
            for channel in (left, right):
                channel[start_idx:end_idx] *= .63
                channel[start_idx:end_idx] += mono[:end_idx - start_idx] * .85

    if enable_tts:
        for sc in project.get("scenes", []):
            dial = str(sc.get("dialogue", "")).strip()
            if not dial or sc.get("voice_wav"):
                continue
            s0 = float(sc.get("start_s", 0.0)) + 0.45
            if s0 >= dur - 0.3:
                continue
            voice = char_voices.get(sc.get("speaker_id", ""), "Microsoft Zira Desktop")
            tts_wav = tmp_dir / f"tts_{sc.get('id', 'S01')}.wav"
            if synthesize_dialogue_wav(dial, voice, tts_wav, target_sr=sample_rate):
                mono = _read_wav_mono_resampled(tts_wav, sample_rate)
                if len(mono) > 10:
                    start_idx = int(s0 * sample_rate)
                    end_idx = min(n, start_idx + len(mono))
                    seg_len = end_idx - start_idx
                    if seg_len > 0:
                        # Duck ambience by ~ -4 dB (0.63x) during spoken line
                        left[start_idx:end_idx] *= 0.63
                        right[start_idx:end_idx] *= 0.63
                        left[start_idx:end_idx] += mono[:seg_len] * 0.85
                        right[start_idx:end_idx] += mono[:seg_len] * 0.85
                        tts_count += 1
                tts_wav.unlink(missing_ok=True)

    # Soft limiter & write 16-bit PCM stereo WAV
    left = np.tanh(left * 1.1)
    right = np.tanh(right * 1.1)
    interleaved = np.empty(n * 2, dtype=np.int16)
    interleaved[0::2] = np.clip(left * 32767.0, -32768, 32767).astype(np.int16)
    interleaved[1::2] = np.clip(right * 32767.0, -32768, 32767).astype(np.int16)

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(interleaved.tobytes())

    return {"wav_path": str(out_wav), "duration_s": dur, "sample_rate": sample_rate, "tts_lines_synthesized": tts_count}
