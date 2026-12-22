"""Build the dubbed audio track.

The video's audio is split into "vocals" and "everything else" with Demucs.
Human voice is removed only while a subtitle line is being spoken, the AI voice
is added there, and every other sound (music, effects, singing between lines)
is kept as it was.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Callable

import numpy as np

from .config import find_ffmpeg

SR = 44100
_FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def _ffmpeg() -> str:
    exe = find_ffmpeg()
    if not exe:
        raise RuntimeError("Không tìm thấy ffmpeg. Chạy setup.ps1 để cài.")
    return exe


def decode(path: Path) -> np.ndarray:
    """Any audio file -> float32 array (n, 2) at 44.1 kHz."""
    proc = subprocess.run(
        [_ffmpeg(), "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"],
        capture_output=True, creationflags=_FLAGS, check=True,
    )
    return np.frombuffer(proc.stdout, dtype=np.float32).reshape(-1, 2).copy()


def encode(audio: np.ndarray, path: Path) -> None:
    """float32 (n, 2) -> file; codec from extension (.m4a = AAC, .flac = lossless)."""
    np.clip(audio, -1.0, 1.0, out=audio)
    codec = ["-c:a", "flac"] if path.suffix == ".flac" else ["-c:a", "aac", "-b:a", "160k"]
    subprocess.run(
        [_ffmpeg(), "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-",
         *codec, str(path)],
        input=audio.astype(np.float32).tobytes(), creationflags=_FLAGS, check=True,
    )


def separate_vocals(mix: np.ndarray, on_progress: Callable[[float], None], chunk_sec: int = 120) -> np.ndarray:
    """Return the vocals stem (n, 2). Processes in chunks with crossfade to bound memory."""
    import torch
    from demucs.apply import apply_model
    from demucs.pretrained import get_model

    model = get_model("htdemucs")
    model.eval()
    v_idx = model.sources.index("vocals")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model.to(device)

    n = len(mix)
    chunk = chunk_sec * SR
    fade = 2 * SR
    vocals = np.zeros_like(mix)
    weight = np.zeros((n, 1), dtype=np.float32)
    pos = 0
    while pos < n:
        a = max(0, pos - fade)
        b = min(n, pos + chunk)
        wav = torch.from_numpy(mix[a:b].T.copy()).to(device)
        ref = wav.mean(0)
        mean, std = ref.mean(), ref.std() + 1e-8
        with torch.no_grad():
            out = apply_model(model, ((wav - mean) / std)[None], device=device, split=True,
                              overlap=0.25, progress=False)[0]
        voc = (out[v_idx] * std + mean).cpu().numpy().T
        # Linear crossfade weights at both edges of the chunk
        w = np.ones((b - a, 1), dtype=np.float32)
        if a > 0:
            ramp = min(fade, b - a)
            w[:ramp, 0] = np.linspace(0, 1, ramp, dtype=np.float32)
        if b < n:
            ramp = min(fade, b - a)
            w[-ramp:, 0] = np.minimum(w[-ramp:, 0], np.linspace(1, 0, ramp, dtype=np.float32))
        vocals[a:b] += voc * w
        weight[a:b] += w
        pos = b
        on_progress(min(1.0, pos / n))
    return vocals / np.maximum(weight, 1e-6)


def speech_mask(segments: list[dict], n: int, fade_sec: float = 0.12) -> np.ndarray:
    """1.0 while a dubbed line plays (original line or AI voice, whichever is longer), else 0."""
    mask = np.zeros((n, 1), dtype=np.float32)
    fade = int(fade_sec * SR)
    for seg in segments:
        if not seg.get("tts"):
            continue
        end = max(seg["end"], seg["start"] + seg["tts"]["dur"])
        a, b = int(seg["start"] * SR), min(n, int(end * SR) + fade)
        mask[max(0, a - fade) : b] = 1.0
    # Smooth the edges with a moving average (cumsum keeps it O(n))
    if fade > 1:
        c = np.concatenate([[0.0], np.cumsum(mask[:, 0], dtype=np.float64)])
        half = fade // 2
        idx = np.arange(n)
        lo = np.clip(idx - half, 0, n)
        hi = np.clip(idx + half + 1, 0, n)
        mask[:, 0] = ((c[hi] - c[lo]) / (hi - lo)).astype(np.float32)
    return mask


def ensure_vocals(video_dir: Path, source_audio: Path, on_progress: Callable[[float], None]) -> None:
    """Create vocals.flac once per video. It does not depend on the translation or the AI voice."""
    stems = video_dir / "vocals.flac"
    if not stems.exists():
        tmp = video_dir / "vocals.part.flac"
        encode(separate_vocals(decode(source_audio), on_progress), tmp)
        tmp.replace(stems)


def build_dub_track(
    segments: list[dict],
    video_dir: Path,
    source_audio: Path,
    on_progress: Callable[[str, float], None],
) -> Path:
    ensure_vocals(video_dir, source_audio, lambda p: on_progress("Tách giọng người", p))
    mix = decode(source_audio)
    vocals = decode(video_dir / "vocals.flac")
    if len(vocals) != len(mix):
        m = min(len(vocals), len(mix))
        mix, vocals = mix[:m], vocals[:m]

    on_progress("Ghép lồng tiếng", 0.0)
    n = len(mix)
    out = mix - vocals * speech_mask(segments, n)
    with_tts = [s for s in segments if s.get("tts")]
    for i, seg in enumerate(with_tts):
        clip = decode(video_dir / seg["tts"]["file"])
        a = int(seg["start"] * SR)
        b = min(n, a + len(clip))
        if b > a:
            out[a:b] += clip[: b - a] * 0.95
        if i % 20 == 0:
            on_progress("Ghép lồng tiếng", i / max(1, len(with_tts)))
    dest = video_dir / "dub.m4a"
    encode(out, dest)
    on_progress("Ghép lồng tiếng", 1.0)
    return dest
