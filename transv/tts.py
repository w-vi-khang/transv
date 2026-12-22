"""AI voice (edge-tts or the offline voice), fitted to each segment's time slot."""
from __future__ import annotations

import asyncio
import hashlib
import math
import subprocess
import sys
from pathlib import Path
from typing import Callable

import edge_tts
from mutagen import MutagenError
from mutagen.mp3 import MP3

from . import offline_tts
from .config import find_ffmpeg

MAX_SPEEDUP = 70  # percent
RETRY_WAIT = 4  # seconds
GIVE_UP_AFTER = 4  # lines failing in a row
REQUEST_TIMEOUT = 20  # seconds; a healthy request takes about one
COOLDOWNS = (20, 45)  # pauses before asking a refusing service again
_FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def _key(text: str, voice: str) -> str:
    return hashlib.sha1(f"{voice}|{text}".encode("utf-8")).hexdigest()[:12]


async def _synth(text: str, voice: str, rate: int, path: Path) -> float:
    """Write the clip to path and return its length. path is only replaced on success."""
    tmp = path.with_suffix(".part")
    last_exc = None
    for attempt in range(2):
        try:
            request = edge_tts.Communicate(text, voice, rate=f"{rate:+d}%")
            await asyncio.wait_for(request.save(str(tmp)), REQUEST_TIMEOUT)
            length = MP3(str(tmp)).info.length
            tmp.replace(path)
            return length
        except Exception as exc:  # noqa: BLE001 - the service drops connections now and then
            last_exc = exc
            if attempt == 0:
                await asyncio.sleep(RETRY_WAIT)
    tmp.unlink(missing_ok=True)
    raise RuntimeError(f"edge-tts lỗi: {last_exc!r}")


def _speed_up(path: Path, percent: int) -> float:
    """Shorten a clip on this machine (same pitch) and return its new length."""
    tmp = path.with_suffix(".fast.mp3")
    try:
        subprocess.run(
            [find_ffmpeg(), "-v", "error", "-y", "-i", str(path), "-filter:a", f"atempo={1 + percent / 100:.2f}",
             "-b:a", "64k", str(tmp)],
            creationflags=_FLAGS, check=True, capture_output=True,
        )
        length = MP3(str(tmp)).info.length
        tmp.replace(path)
        return length
    finally:
        tmp.unlink(missing_ok=True)


async def _fit(seg: dict, slot: float, voice: str, path: Path) -> None:
    """Speed up a clip that would run into the next line. On failure the normal-speed clip stays."""
    clip = seg["tts"]
    if clip["rate"] or clip["dur"] <= slot * 1.02:
        return
    percent = min(MAX_SPEEDUP, math.ceil((clip["dur"] / slot - 1) * 100) + 2)
    try:
        if find_ffmpeg():
            dur = await asyncio.to_thread(_speed_up, path, percent)
        else:
            dur = await _synth(seg["tr"].strip(), voice, percent, path)
        clip.update(dur=round(dur, 3), rate=percent)
    except (RuntimeError, OSError, subprocess.SubprocessError, MutagenError):
        pass


def _slot(segments: list[dict], i: int) -> float:
    """Time available before the next line starts."""
    seg = segments[i]
    nxt = segments[i + 1]["start"] if i + 1 < len(segments) else seg["end"] + 2.0
    return max(seg["end"] - seg["start"], nxt - seg["start"], 0.5)


def _has_voice(seg: dict, voice: str) -> bool:
    text = (seg.get("tr") or "").strip()
    return not text or (seg.get("tts") or {}).get("key") == _key(text, voice)


async def _run(segments, voice, out_dir: Path, on_progress, keep_trying=None, concurrency=3) -> int:
    sem = asyncio.Semaphore(concurrency)
    total = len(segments)
    streak = 0

    def has_voice(seg) -> bool:
        return _has_voice(seg, voice)

    def out_of_time() -> bool:
        return bool(keep_trying and not keep_trying())

    def missing() -> int:
        return sum(1 for s in segments if not has_voice(s))

    async def one(i, seg):
        nonlocal streak
        async with sem:
            path = out_dir / f"{seg['id']}.mp3"
            if not has_voice(seg):
                seg.pop("tts", None)  # voice of an older translation
                if streak >= GIVE_UP_AFTER or (streak >= 2 and out_of_time()):  # service is down or blocking us: stop asking for now
                    return
                text = seg["tr"].strip()
                try:
                    dur = await _synth(text, voice, 0, path)
                except RuntimeError:
                    streak += 1
                    return
                streak = 0
                seg["tts"] = {"file": f"tts/{seg['id']}.mp3", "dur": round(dur, 3), "rate": 0, "key": _key(text, voice)}
            if seg.get("tts"):
                await _fit(seg, _slot(segments, i), voice, path)
        on_progress(total - missing(), total)

    cooldowns = list(COOLDOWNS)
    while True:
        before = missing()
        streak = 0
        await asyncio.gather(*(one(i, s) for i, s in enumerate(segments)))
        left = missing()
        if out_of_time():
            return left
        if left < before or keep_trying:
            cooldowns = cooldowns or list(COOLDOWNS)[-1:]  # still worth asking
        if not left or not cooldowns:
            return left
        await asyncio.sleep(cooldowns.pop(0))


def synthesize(
    segments: list[dict],
    voice: str,
    video_dir: Path,
    on_progress: Callable[[int, int], None],
    keep_trying: Callable[[], bool] | None = None,
) -> int:
    """Fill seg["tts"] where missing or outdated. Returns how many lines have no voice.

    keep_trying: while the online service is refusing lines, go on only as long as this returns True.
    """
    out_dir = video_dir / "tts"
    out_dir.mkdir(parents=True, exist_ok=True)
    if offline_tts.is_offline(voice):
        todo = [i for i, s in enumerate(segments) if not _has_voice(s, voice)]
        return speak_offline(segments, todo, voice, video_dir, on_progress)
    return asyncio.run(_run(segments, voice, out_dir, on_progress, keep_trying))


def speak_offline(segments: list[dict], todo: list[int], voice: str, video_dir: Path, on_progress) -> int:
    """Voice the lines in todo (indexes) on this machine. Returns how many failed."""
    out_dir = video_dir / "tts"
    todo = [i for i in todo if (segments[i].get("tr") or "").strip()]
    lines = [(segments[i]["tr"].strip(), _slot(segments, i), out_dir / f"{segments[i]['id']}.wav") for i in todo]
    failed = 0

    def on_line(n: int, clip: dict | None) -> None:
        nonlocal failed
        seg = segments[todo[n]]
        if clip:
            seg["tts"] = {"file": f"tts/{seg['id']}.wav", **clip, "key": _key(lines[n][0], voice)}
        else:
            seg.pop("tts", None)
            failed += 1
        on_progress(n + 1, len(lines))

    if lines:
        offline_tts.speak(voice, lines, on_line)
    return failed


async def _list_voices(prefix: str):
    voices = await edge_tts.list_voices()
    return [
        {"name": v["ShortName"], "gender": v.get("Gender", ""), "locale": v["Locale"]}
        for v in voices
        if v["Locale"].lower().startswith(prefix.lower())
    ]


def list_voices(lang: str) -> list[dict]:
    offline = [
        {"name": v["name"], "label": v["label"], "gender": v["gender"], "locale": code}
        for code, v in offline_tts.VOICES.items()
        if code == lang and offline_tts.available()
    ]
    try:
        return asyncio.run(_list_voices(lang)) + offline
    except Exception:  # noqa: BLE001 - no internet: the offline voice still works
        if offline:
            return offline
        raise
