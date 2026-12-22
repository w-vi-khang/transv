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
RETRY_WAIT = 4  # seconds
GIVE_UP_AFTER = 4  # lines failing in a row


def _key(text: str, voice: str) -> str:
    return hashlib.sha1(f"{voice}|{text}".encode("utf-8")).hexdigest()[:12]


async def _synth(text: str, voice: str, rate: int, path: Path) -> float:
    """Write the clip to path and return its length. path is only replaced on success."""
    tmp = path.with_suffix(".part")
    last_exc = None
    for attempt in range(2):  # edge-tts also retries on its own
        try:
            await edge_tts.Communicate(text, voice, rate=f"{rate:+d}%").save(str(tmp))
            length = MP3(str(tmp)).info.length
            tmp.replace(path)
            return length
        except Exception as exc:  # noqa: BLE001 - the service drops connections now and then
            last_exc = exc
            if attempt == 0:
                await asyncio.sleep(RETRY_WAIT)
    tmp.unlink(missing_ok=True)
    raise RuntimeError(f"edge-tts lỗi: {last_exc}")


async def _run(segments, voice, out_dir: Path, on_progress, concurrency=3) -> int:
    sem = asyncio.Semaphore(concurrency)
    total = len(segments)
    done = failed = streak = 0

    async def one(i, seg):
        nonlocal done, failed, streak
        text = (seg.get("tr") or "").strip()
        key = _key(text, voice)
        if text and (seg.get("tts") or {}).get("key") != key:
            seg.pop("tts", None)  # voice of an older translation
            # Time available before the next line starts
            nxt = segments[i + 1]["start"] if i + 1 < total else seg["end"] + 2.0
            slot = max(seg["end"] - seg["start"], nxt - seg["start"], 0.5)
            path = out_dir / f"{seg['id']}.mp3"
            async with sem:
                if streak >= GIVE_UP_AFTER:  # service is down or blocking us: stop asking
                    failed += 1
                else:
                    try:
                        dur, rate = await _synth(text, voice, 0, path), 0
                        streak = 0
                        if dur > slot * 1.02:
                            faster = min(MAX_SPEEDUP, math.ceil((dur / slot - 1) * 100) + 5)
                            try:
                                dur, rate = await _synth(text, voice, faster, path), faster
                            except RuntimeError:
                                pass  # keep the normal-speed clip
                        seg["tts"] = {"file": f"tts/{seg['id']}.mp3", "dur": round(dur, 3), "rate": rate, "key": key}
                    except RuntimeError:
                        failed += 1
                        streak += 1
        done += 1
        on_progress(done, total)

    await asyncio.gather(*(one(i, s) for i, s in enumerate(segments)))
    return failed


def synthesize(segments: list[dict], voice: str, video_dir: Path, on_progress: Callable[[int, int], None]) -> int:
    """Fill seg["tts"] where missing or outdated. Returns how many lines have no voice."""
    out_dir = video_dir / "tts"
    out_dir.mkdir(parents=True, exist_ok=True)
    return asyncio.run(_run(segments, voice, out_dir, on_progress))


async def _list_voices(prefix: str):
    voices = await edge_tts.list_voices()
    return [
        {"name": v["ShortName"], "gender": v.get("Gender", ""), "locale": v["Locale"]}
        for v in voices
        if v["Locale"].lower().startswith(prefix.lower())
    ]


def list_voices(lang: str) -> list[dict]:
    return asyncio.run(_list_voices(lang))
