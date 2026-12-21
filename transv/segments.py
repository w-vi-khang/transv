"""Merge caption fragments into sentence-sized segments with timings."""
from __future__ import annotations

import html
import re

_TAG_RE = re.compile(r"\[[^\]]*\]|\([^)]*(?:music|applause|laughter|nhạc)[^)]*\)|♪", re.I)
# A sentence end: . ! ? but not "..." / "…", which mean the speaker continues on the next line
_END_RE = re.compile(r"(?<!\.\.)[.!?。！？]['\"”’)]*$")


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


def assign_sentences(segments: list[dict], max_pieces: int = 6, max_span: float = 40.0) -> None:
    """Set seg["s"]: segments sharing a value are pieces of one spoken sentence.

    A sentence that runs over several time slots ("they have really..." /
    "really long trunks") must be translated as a whole and then split back,
    otherwise each piece is translated without its meaning.
    """
    sid = 0
    first = 0
    for i, seg in enumerate(segments):
        if i > first and (
            i - first >= max_pieces
            or seg["end"] - segments[first]["start"] > max_span
            or seg["start"] - segments[i - 1]["end"] > 2.5
        ):
            sid += 1
            first = i
        seg["s"] = sid
        if _END_RE.search(seg["text"]):
            sid += 1
            first = i + 1


def sentence_groups(segments: list[dict]) -> list[list[dict]]:
    groups: list[list[dict]] = []
    for seg in segments:
        if groups and groups[-1][-1].get("s") == seg.get("s"):
            groups[-1].append(seg)
        else:
            groups.append([seg])
    return groups


def split_proportional(text: str, weights: list[int]) -> list[str]:
    """Split a translated sentence into len(weights) pieces, sized like the source pieces."""
    words = text.split()
    n = len(weights)
    if n == 1 or len(words) < n:
        return [text] + [""] * (n - 1)
    # cum[c] = characters in words[:c]
    cum = [0]
    for w in words:
        cum.append(cum[-1] + len(w) + 1)
    total_w = sum(max(1, w) for w in weights)
    cuts = []
    prev = 0
    acc = 0
    for k in range(1, n):
        acc += max(1, weights[k - 1])
        target = acc / total_w * cum[-1]
        lo, hi = prev + 1, len(words) - (n - k)
        ideal = min(range(lo, hi + 1), key=lambda c: abs(cum[c] - target))
        # Prefer cutting right after punctuation close to the ideal point
        best = ideal
        for d in range(0, 4):
            hit = next((c for c in (ideal - d, ideal + d)
                        if lo <= c <= hi and _CUT_RE.search(words[c - 1])), None)
            if hit:
                best = hit
                break
        cuts.append(best)
        prev = best
    bounds = [0] + cuts + [len(words)]
    return [" ".join(words[a:b]) for a, b in zip(bounds, bounds[1:])]


_CUT_RE = re.compile(r"[,.;:!?…)\]]$")
