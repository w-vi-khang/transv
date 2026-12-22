"""Merge caption fragments into sentence-sized segments with timings."""
from __future__ import annotations

import html
import math
import re

# Bump when build_segments cuts differently, so "translate again" rebuilds old videos
VERSION = 2

_TAG_RE = re.compile(r"\[[^\]]*\]|\([^)]*(?:music|applause|laughter|nhạc)[^)]*\)|♪", re.I)
# A sentence end: . ! ? but not "..." / "…", which mean the speaker continues on the next line
_END_RE = re.compile(r"(?<!\.\.)[.!?。！？]['\"”’)]*$")


def _clean(text: str) -> str:
    text = html.unescape(text).replace("\n", " ")
    text = _TAG_RE.sub(" ", text)
    text = re.sub(r"^\s*>>\s*", "", text)
    return re.sub(r"\s+", " ", text).strip()


# Not sentence ends: "Dr.", "e.g.", "U.S.", a single initial
_ABBR_RE = re.compile(r"^(?:mr|mrs|ms|dr|prof|st|vs|no|fig|etc|e\.g|i\.e|(?:[a-z]\.)*[a-z])\.$", re.I)
_CLAUSE_RE = re.compile(r"[,;:，、；：…)–—]$|\.\.\.$")
# English words that usually open a clause (good to cut before) ...
_OPENERS = set("and but or so because which who that when where while if then although though as until unless".split())
# ... and words that belong with what follows (bad to cut after)
_CLINGY = set(
    "a an the this that these those my your his her its our their of to in on at by for with from into as is are was "
    "were be been and or but so if which who because when some any each every no not very just i you we they he she it "
    "can could will would should may might must do does did have has had how what".split()
)


def _to_words(snippets: list[dict]) -> list[dict]:
    """Snippets -> words with times interpolated inside each snippet by text length."""
    words = []
    for i, snip in enumerate(snippets):
        # Whitespace, plus CJK punctuation which has no space after it
        tokens = [t for t in re.split(r"\s+|(?<=[。！？、，])", _clean(snip["text"])) if t]
        if not tokens:
            continue
        start = snip["start"]
        end = start + snip["duration"]
        # Auto captions overlap the next line: cut at the next start
        if i + 1 < len(snippets) and start < snippets[i + 1]["start"] < end:
            end = snippets[i + 1]["start"]
        total = sum(len(t) + 1 for t in tokens)
        pos = 0
        for k, tok in enumerate(tokens):
            a = start + (end - start) * pos / total
            pos += len(tok) + 1
            b = start + (end - start) * pos / total
            words.append({"start": a, "end": b, "text": tok, "snip_end": k == len(tokens) - 1})
    return words


def _ends_sentence(word: str) -> bool:
    return bool(_END_RE.search(word)) and not _ABBR_RE.match(word)


def _span(words: list[dict]) -> float:
    return words[-1]["end"] - words[0]["start"]


def _chars(words: list[dict]) -> int:
    return sum(len(w["text"]) + 1 for w in words)


def _cut_penalty(left: dict, right: dict) -> float:
    """How unnatural a pause between two words of one sentence is (0 = natural)."""
    if _ends_sentence(left["text"]) or _CLAUSE_RE.search(left["text"]):
        return 0.0
    penalty = 2.0
    if right["text"].lower().strip("\"'“‘(") in _OPENERS:
        penalty = 0.8
    if left["text"].lower() in _CLINGY:
        penalty += 2.0
    if left["snip_end"]:
        penalty -= 0.3  # exact timing, and often a real pause
    return penalty


def _split_long(words: list[dict], max_dur: float, max_chars: int) -> list[list[dict]]:
    """Cut a long sentence into pieces that fit, at the most natural points."""
    out = []
    while len(words) > 1 and (_span(words) > max_dur or _chars(words) > max_chars):
        pieces = max(2, math.ceil(max(_span(words) / max_dur, _chars(words) / max_chars)))
        ideal = _span(words) / pieces
        best, best_score = 1, float("inf")
        for c in range(1, len(words)):
            left = words[:c]
            if c > 1 and (_span(left) > max_dur or _chars(left) > max_chars):
                break
            score = _cut_penalty(words[c - 1], words[c]) + 2.0 * abs(_span(left) - ideal) / ideal
            if min(_span(left), _span(words[c:])) < 1.5:
                score += 3.0
            if score < best_score:
                best, best_score = c, score
        out.append(words[:best])
        words = words[best:]
    out.append(words)
    return out


def build_segments(
    snippets: list[dict],
    max_dur: float = 7.0,
    min_dur: float = 1.2,
    max_chars: int = 220,
    max_gap: float = 1.2,
) -> list[dict]:
    """Cut at sentence ends and pauses, wherever YouTube happened to break its lines."""
    sentences: list[list[dict]] = []
    cur: list[dict] = []
    for word in _to_words(snippets):
        if cur and word["start"] - cur[-1]["end"] > max_gap:
            sentences.append(cur)
            cur = []
        cur.append(word)
        # A very short sentence ("Right.") stays with the next one
        if _ends_sentence(word["text"]) and _span(cur) >= min_dur:
            sentences.append(cur)
            cur = []
    if cur:
        sentences.append(cur)

    pieces = [p for sent in sentences for p in _split_long(sent, max_dur, max_chars)]
    return [
        {
            "id": i,
            "start": round(p[0]["start"], 3),
            "end": round(p[-1]["end"], 3),
            "text": " ".join(w["text"] for w in p),
        }
        for i, p in enumerate(pieces)
    ]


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
