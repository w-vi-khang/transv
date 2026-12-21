"""AI voice with edge-tts (Microsoft neural voices), fitted to each segment's time slot."""
from __future__ import annotations

import asyncio
import hashlib
import math
from pathlib import Path
from typing import Callable

import edge_tts
from mutagen.mp3 import MP3

MAX_SPEEDUP = 70  # percent


def _key(text: str, voice: str) -> str:
    return hashlib.sha1(f"{voice}|{text}".encode("utf-8")).hexdigest()[:12]


async def _synth(text: str, voice: str, rate: int, path: Path) -> float:
    last_exc = None
    for attempt in range(5):
        try:
            await edge_tts.Communicate(text, voice, rate=f"{rate:+d}%").save(str(path))
            return MP3(str(path)).info.length
        except Exception as exc:  # noqa: BLE001 - the service drops connections now and then
            last_exc = exc
            await asyncio.sleep(2 * (attempt + 1))
    raise RuntimeError(f"edge-tts lỗi: {last_exc}")


async def _run(segments, voice, out_dir: Path, on_progress, concurrency=4):
    sem = asyncio.Semaphore(concurrency)
    total = len(segments)
    done = 0

    async def one(i, seg):
        nonlocal done
        text = (seg.get("tr") or "").strip()
        key = _key(text, voice)
        if not text or (seg.get("tts") or {}).get("key") == key:
            done += 1
            on_progress(done, total)
            return
        # Time available before the next line starts
        nxt = segments[i + 1]["start"] if i + 1 < total else seg["end"] + 2.0
        slot = max(seg["end"] - seg["start"], nxt - seg["start"], 0.5)
        path = out_dir / f"{seg['id']}.mp3"
        async with sem:
            dur = await _synth(text, voice, 0, path)
            rate = 0
            if dur > slot * 1.02:
                rate = min(MAX_SPEEDUP, math.ceil((dur / slot - 1) * 100) + 5)
                dur = await _synth(text, voice, rate, path)
        seg["tts"] = {"file": f"tts/{seg['id']}.mp3", "dur": round(dur, 3), "rate": rate, "key": key}
        done += 1
        on_progress(done, total)

    await asyncio.gather(*(one(i, s) for i, s in enumerate(segments)))


def synthesize(segments: list[dict], voice: str, video_dir: Path, on_progress: Callable[[int, int], None]):
    out_dir = video_dir / "tts"
    out_dir.mkdir(parents=True, exist_ok=True)
    asyncio.run(_run(segments, voice, out_dir, on_progress))


async def _list_voices(prefix: str):
    voices = await edge_tts.list_voices()
    return [
        {"name": v["ShortName"], "gender": v.get("Gender", ""), "locale": v["Locale"]}
        for v in voices
        if v["Locale"].lower().startswith(prefix.lower())
    ]


def list_voices(lang: str) -> list[dict]:
    return asyncio.run(_list_voices(lang))
