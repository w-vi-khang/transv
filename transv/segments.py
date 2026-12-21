"""Merge caption fragments into sentence-sized segments with timings."""
from __future__ import annotations

import html
import re

_TAG_RE = re.compile(r"\[[^\]]*\]|\([^)]*(?:music|applause|laughter|nhạc)[^)]*\)|♪", re.I)
_END_RE = re.compile(r"[.!?…。！？]['\"”’)]*$")


def _clean(text: str) -> str:
    text = html.unescape(text).replace("\n", " ")
    text = _TAG_RE.sub(" ", text)
    text = re.sub(r"^\s*>>\s*", "", text)
    return re.sub(r"\s+", " ", text).strip()


def build_segments(
    snippets: list[dict],
    max_dur: float = 7.0,
    min_dur: float = 1.2,
    max_chars: int = 220,
    max_gap: float = 1.2,
) -> list[dict]:
    items = []
    for i, snip in enumerate(snippets):
        text = _clean(snip["text"])
        if not text:
            continue
        start = snip["start"]
        end = start + snip["duration"]
        # Auto captions overlap the next line: cut at the next start
        if i + 1 < len(snippets) and start < snippets[i + 1]["start"] < end:
            end = snippets[i + 1]["start"]
        items.append({"start": start, "end": end, "text": text})

    segments: list[dict] = []
    cur: list[dict] = []

    def flush():
        if cur:
            segments.append(
                {
                    "id": len(segments),
                    "start": round(cur[0]["start"], 3),
                    "end": round(cur[-1]["end"], 3),
                    "text": " ".join(c["text"] for c in cur),
                }
            )
            cur.clear()

    for item in items:
        if cur:
            gap = item["start"] - cur[-1]["end"]
            dur = item["end"] - cur[0]["start"]
            chars = sum(len(c["text"]) for c in cur) + len(item["text"])
            if gap > max_gap or dur > max_dur or chars > max_chars:
                flush()
        cur.append(item)
        dur = cur[-1]["end"] - cur[0]["start"]
        if _END_RE.search(item["text"]) and dur >= min_dur:
            flush()
    flush()
    return segments
