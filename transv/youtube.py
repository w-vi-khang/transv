"""YouTube helpers: video id, metadata, transcript, audio download."""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from .config import find_ffmpeg

DOWNLOAD_TRIES = 4
_ID_RE = re.compile(r"(?:v=|youtu\.be/|/shorts/|/embed/|/live/|/v/)([A-Za-z0-9_-]{11})")


def parse_video_id(url: str) -> str | None:
    url = url.strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", url):
        return url
    match = _ID_RE.search(url)
    return match.group(1) if match else None


def fetch_meta(video_id: str) -> dict:
    """Title and channel through YouTube's public oEmbed endpoint."""
    url = "https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(
        f"https://www.youtube.com/watch?v={video_id}"
    )
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return {"title": data.get("title", video_id), "channel": data.get("author_name", "")}
    except Exception:  # noqa: BLE001 - metadata is optional
        return {"title": video_id, "channel": ""}


def fetch_transcript(video_id: str, target_lang: str) -> dict | None:
    """Return {"lang", "generated", "snippets": [{start, duration, text}]} or None.

    Picks the language actually spoken in the video (the auto-generated track's
    language) and prefers a human-made track in that language.
    """
    from youtube_transcript_api import YouTubeTranscriptApi

    api = YouTubeTranscriptApi()
    try:
        tracks = list(api.list(video_id))
    except Exception:  # noqa: BLE001 - captions disabled / unavailable
        return None
    if not tracks:
        return None

    generated = [t for t in tracks if t.is_generated]
    manual = [t for t in tracks if not t.is_generated]
    chosen = None
    if generated:
        spoken = generated[0].language_code.split("-")[0]
        chosen = next((t for t in manual if t.language_code.split("-")[0] == spoken), generated[0])
    else:
        # No auto track: prefer English, then anything that is not already the target language
        chosen = (
            next((t for t in manual if t.language_code.startswith("en")), None)
            or next((t for t in manual if not t.language_code.startswith(target_lang)), None)
            or manual[0]
        )
    fetched = chosen.fetch()
    snippets = [
        {"start": float(s.start), "duration": float(s.duration), "text": s.text}
        for s in fetched.snippets
    ]
    return {"lang": chosen.language_code, "generated": chosen.is_generated, "snippets": snippets}


def download_audio(video_id: str, out_dir: Path) -> Path:
    """Download the best audio stream with yt-dlp. Used for voice separation / Whisper."""
    import yt_dlp

    out_dir.mkdir(parents=True, exist_ok=True)
    existing = sorted(out_dir.glob("source.*"))
    existing = [p for p in existing if not p.name.endswith((".part", ".ytdl"))]
    if existing:
        return existing[0]
    opts = {
        "format": "bestaudio/best",
        "outtmpl": str(out_dir / "source.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
    }
    ffmpeg = find_ffmpeg()
    if ffmpeg:
        opts["ffmpeg_location"] = str(Path(ffmpeg).parent)
    for attempt in range(DOWNLOAD_TRIES):
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([f"https://www.youtube.com/watch?v={video_id}"])
            break
        except yt_dlp.utils.DownloadError:  # YouTube answers 403 now and then; a new link usually works
            if attempt == DOWNLOAD_TRIES - 1:
                raise
            time.sleep(3 * (attempt + 1))
    files = [p for p in out_dir.glob("source.*") if not p.name.endswith((".part", ".ytdl"))]
    if not files:
        raise RuntimeError("yt-dlp không tải được audio")
    return files[0]


def transcribe_with_whisper(audio_path: Path, model_size: str = "small") -> dict:
    """Fallback when the video has no captions (needs faster-whisper)."""
    from faster_whisper import WhisperModel

    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    segments, info = model.transcribe(str(audio_path), vad_filter=True)
    snippets = [
        {"start": s.start, "duration": max(0.1, s.end - s.start), "text": s.text.strip()}
        for s in segments
    ]
    return {"lang": info.language, "generated": True, "snippets": snippets}
