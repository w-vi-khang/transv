"""Offline AI voice with Piper: runs on this machine, no service that can refuse requests.

`python -m transv.offline_tts` downloads the voices ahead of time (setup.ps1 does this).
"""
from __future__ import annotations

import hashlib
import urllib.request
import wave
from pathlib import Path
from typing import Callable

from .config import DATA_DIR

PREFIX = "offline:"
_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/97f2183611472245675bc257b5849a85ad0e853e/"
# Pinned revision + checksums, so a changed upstream file is never loaded
VOICES = {
    "vi": {
        "name": PREFIX + "vi_VN-vais1000-medium",
        "label": "Giọng offline VAIS1000",
        "gender": "Female",
        "path": "vi/vi_VN/vais1000/medium/",
        "files": {
            "vi_VN-vais1000-medium.onnx": "0567643f67b8329a46b3f0b549befc58e1e7e21ef558677768068d23a41d8471",
            "vi_VN-vais1000-medium.onnx.json": "19240ab1eb13e5eb9c7dd00f9d1de5db08ff88d591c5008cbd24f1a25f51e13a",
        },
    },
}
PACE = 1.15  # this voice is quick by default; >1 is slower
FASTEST = 0.65
_loaded: dict[str, object] = {}


def is_offline(voice: str) -> bool:
    return voice.startswith(PREFIX)


def available() -> bool:
    try:
        import piper_tts  # noqa: F401
    except ImportError:
        return False
    return True


def voice_for(lang: str) -> str | None:
    """Offline voice for a language, or None when there is none or Piper is not installed."""
    return VOICES[lang]["name"] if lang in VOICES and available() else None


def _download(url: str, dest: Path, sha256: str) -> None:
    tmp = dest.with_name(dest.name + ".part")
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(url, timeout=30) as res, tmp.open("wb") as out:
            while block := res.read(1 << 20):
                digest.update(block)
                out.write(block)
        if digest.hexdigest() != sha256:
            raise RuntimeError(f"File giọng offline tải về không đúng: {dest.name}")
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)


def ensure_voice(voice: str) -> Path:
    """Path of the voice model; downloads it (about 63 MB) the first time."""
    info = next((v for v in VOICES.values() if v["name"] == voice), None)
    if not info:
        raise RuntimeError(f"Không có giọng offline: {voice}")
    folder = DATA_DIR / "voices"
    folder.mkdir(parents=True, exist_ok=True)
    for name, sha256 in info["files"].items():
        if not (folder / name).exists():
            _download(_BASE + info["path"] + name, folder / name, sha256)
    return folder / next(iter(info["files"]))


def _say(model, text: str, pace: float, path: Path) -> float:
    from piper_tts import SynthesisConfig

    tmp = path.with_suffix(".part")
    try:
        with wave.open(str(tmp), "wb") as out:
            model.synthesize_wav(text, out, syn_config=SynthesisConfig(length_scale=pace))
        with wave.open(str(tmp), "rb") as clip:
            length = clip.getnframes() / clip.getframerate()
        tmp.replace(path)
        return length
    finally:
        tmp.unlink(missing_ok=True)


def speak(voice: str, jobs: list[tuple[str, float, Path]], on_line: Callable[[int, dict | None], None]) -> None:
    """Read each (text, seconds available, path). Calls on_line(index, clip info or None if it failed)."""
    path = ensure_voice(voice)
    model = _loaded.get(voice)
    if model is None:
        from piper_tts import PiperVoice

        model = _loaded[voice] = PiperVoice.load(path)
    for i, (text, slot, path) in enumerate(jobs):
        try:
            dur, rate = _say(model, text, PACE, path), 0
            pace = PACE
            while dur > slot * 1.02 and pace > FASTEST:  # pauses do not shrink evenly: may take two rounds
                pace = max(FASTEST, pace * min(slot / dur, 0.97) * 0.98)
                dur, rate = _say(model, text, pace, path), round((PACE / pace - 1) * 100)
        except Exception:  # noqa: BLE001 - e.g. a line with nothing to pronounce
            on_line(i, None)
        else:
            on_line(i, {"dur": round(dur, 3), "rate": rate})


if __name__ == "__main__":
    for item in VOICES.values():
        print(ensure_voice(item["name"]))
