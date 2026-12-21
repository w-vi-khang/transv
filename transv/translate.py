"""Translation engines: Claude CLI (default) and Google Translate (free fallback)."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from .config import DATA_DIR, find_claude
from .segments import assign_sentences, sentence_groups, split_proportional

LANG_NAMES = {
    "vi": "Vietnamese", "en": "English", "ja": "Japanese", "ko": "Korean", "zh": "Chinese",
    "fr": "French", "de": "German", "es": "Spanish", "ru": "Russian", "th": "Thai",
    "pt": "Portuguese", "it": "Italian", "id": "Indonesian",
}
# Rough speaking speed of a TTS voice, characters per second
CHARS_PER_SEC = {"vi": 15, "en": 15, "ja": 8, "zh": 6, "ko": 8}

SYSTEM_PROMPT = (
    "You are a precise subtitle translation engine. Follow the instructions exactly "
    "and output only the JSON that is asked for."
)


class TranslateError(RuntimeError):
    pass


def lang_name(code: str) -> str:
    return LANG_NAMES.get(code.split("-")[0], code)


# --------------------------------------------------------------------------- Claude CLI

def run_claude(prompt: str, model: str, timeout: int = 900) -> str:
    cmd = find_claude()
    if not cmd:
        raise TranslateError("Không tìm thấy Claude CLI. Chạy setup.ps1 hoặc cài Claude Code.")
    workdir = DATA_DIR / "claude-work"
    workdir.mkdir(parents=True, exist_ok=True)
    args = cmd + [
        "-p",
        "--model", model,
        "--output-format", "json",
        "--tools", "",
        "--no-session-persistence",
        "--system-prompt", SYSTEM_PROMPT,
    ]
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        proc = subprocess.run(
            args, input=prompt, capture_output=True, text=True, encoding="utf-8",
            errors="replace", cwd=workdir, timeout=timeout, creationflags=flags,
        )
    except subprocess.TimeoutExpired as exc:
        raise TranslateError("Claude CLI quá thời gian chờ") from exc
    try:
        data = json.loads(proc.stdout)
    except ValueError as exc:
        raise TranslateError(f"Claude CLI lỗi: {(proc.stderr or proc.stdout)[:400]}") from exc
    if data.get("is_error") or proc.returncode != 0:
        msg = str(data.get("result") or proc.stderr)[:400]
        if "login" in msg.lower():
            msg += " — chạy 'claude auth login' trong terminal để đăng nhập."
        raise TranslateError(f"Claude CLI: {msg}")
    return str(data.get("result", ""))


def claude_auth_status() -> dict:
    cmd = find_claude()
    if not cmd:
        return {"installed": False, "loggedIn": False}
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        proc = subprocess.run(
            cmd + ["auth", "status", "--json"], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=30, creationflags=flags,
        )
        data = json.loads(proc.stdout)
    except Exception:  # noqa: BLE001
        return {"installed": True, "loggedIn": None}
    return {
        "installed": True,
        "loggedIn": bool(data.get("loggedIn")),
        "authMethod": data.get("authMethod"),
        "email": data.get("email"),
    }


def extract_json(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    starts = [i for i in (text.find("["), text.find("{")) if i >= 0]
    if not starts:
        raise ValueError("no JSON in reply")
    start = min(starts)
    end = max(text.rfind("]"), text.rfind("}"))
    return json.loads(text[start : end + 1])


def parse_glossary(text: str) -> list[dict]:
    out = []
    for line in (text or "").splitlines():
        if "=" in line:
            term, tr = line.split("=", 1)
            if term.strip():
                out.append({"term": term.strip(), "translation": tr.strip()})
    return out


def build_context(meta: dict, segments: list[dict], settings: dict) -> dict:
    tgt = lang_name(settings["target_lang"])
    transcript = "\n".join(s["text"] for s in segments)
    if len(transcript) > 15000:
        transcript = transcript[:15000] + "\n[...]"
    user_gloss = parse_glossary(settings.get("glossary", ""))
    prompt = f"""Read this YouTube transcript and prepare to translate it into {tgt}.
Video title: {meta.get('title', '')}
Channel: {meta.get('channel', '')}

Return ONLY JSON with this shape:
{{"summary": "2-4 sentences in {tgt} describing the topic",
 "style": "one sentence in {tgt}: tone, register, how to address the viewer (pronouns)",
 "glossary": [{{"term": "source term", "translation": "translation to use in {tgt}"}}]}}

Glossary: up to 40 domain terms, jargon, names and recurring phrases from the transcript, with the
translation professionals in {tgt} actually use (keep the English term when that is the usual practice).
These user-defined translations are mandatory: {json.dumps(user_gloss, ensure_ascii=False)}

Transcript:
{transcript}"""
    try:
        ctx = extract_json(run_claude(prompt, settings["claude_model"]))
    except ValueError:
        ctx = {"summary": "", "style": ""}
    ctx.setdefault("glossary", [])
    # User entries override generated ones
    seen = {g["term"].lower() for g in user_gloss}
    ctx["glossary"] = user_gloss + [g for g in ctx["glossary"] if g.get("term", "").lower() not in seen]
    return ctx


def _chunk_prompt(items, prev_lines, meta, ctx, settings) -> str:
    tgt_code = settings["target_lang"]
    tgt = lang_name(tgt_code)
    cps = CHARS_PER_SEC.get(tgt_code.split("-")[0], 14)
    gloss = "\n".join(f"- {g['term']} → {g['translation']}" for g in ctx.get("glossary", [])) or "(none)"
    prev = "\n".join(prev_lines) or "(start of video)"
    return f"""Translate these YouTube subtitle lines into {tgt}. The translation is shown as subtitles
and read aloud by a TTS voice as a dub.

Video: "{meta.get('title', '')}" — {meta.get('channel', '')}
Topic: {ctx.get('summary', '')}
Style: {ctx.get('style', '')}
Glossary (use these translations consistently):
{gloss}

How the lines are structured:
- Each line is a time slot of the video ("id"). Lines with the same "s" are consecutive pieces of ONE
  sentence that the speaker spread over several slots (a trailing "..." also means the sentence goes on).
- First understand and translate each whole sentence in context. Then split your translation of that
  sentence across its ids in order, so each piece says what is spoken during that slot as closely as
  natural {tgt} word order allows. Words may move to a neighbouring piece of the same sentence if
  {tgt} grammar needs it, but the meaning of every piece must come from the sentence as a whole.
  Example (English → Vietnamese): s=3 "the cool thing about these guys is that they have really..." /
  s=3 "really really long trunks" → "điều thú vị ở mấy chú voi này là chúng có những cái vòi" /
  "rất, rất dài" (never translate "trunks" alone as "rương": it is an elephant's trunk).

Rules:
- One output per input id, same ids. Never skip an id; a piece may be short but not empty.
- "sec" is how long the line lasts. Keep each translation natural and speakable within that time
  (at most about {cps} characters per second); shorten wording rather than overflow.
- Auto-captions may lack punctuation or contain speech-recognition errors: use context to infer meaning.
- Keep code, file names, product names and terms usually left untranslated as they are.
- Output ONLY a JSON array like [{{"id": 0, "t": "..."}}].

Previous lines (context only, do not translate):
{prev}

Lines:
{json.dumps(items, ensure_ascii=False)}"""


def _translate_items(segs, prev_lines, meta, ctx, settings) -> dict[int, str]:
    items = [
        {"id": s["id"], "s": s.get("s", s["id"]), "sec": round(s["end"] - s["start"], 1), "text": s["text"]}
        for s in segs
    ]
    result: dict[int, str] = {}
    for _ in range(2):
        todo = [it for it in items if it["id"] not in result]
        if not todo:
            break
        try:
            reply = extract_json(run_claude(_chunk_prompt(todo, prev_lines, meta, ctx, settings), settings["claude_model"]))
        except ValueError:
            continue
        for row in reply if isinstance(reply, list) else []:
            try:
                rid = int(row["id"])
            except (KeyError, TypeError, ValueError):
                continue
            text = str(row.get("t", "")).strip()
            if text:
                result[rid] = text
    return result


# --------------------------------------------------------------------------- Google (fallback)

def google_translate(text: str, tgt: str) -> str:
    url = (
        "https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&dt=t&tl="
        + urllib.parse.quote(tgt) + "&q=" + urllib.parse.quote(text)
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return "".join(part[0] for part in data[0] if part and part[0])


# --------------------------------------------------------------------------- Orchestration

def translate_segments(
    segments: list[dict],
    meta: dict,
    ctx: dict,
    settings: dict,
    on_progress: Callable[[int, int], None],
) -> None:
    """Fill seg["tr"] for every segment that has none. Calls on_progress(done, total)."""
    if any("s" not in s for s in segments):
        assign_sentences(segments)
    # Work sentence by sentence: a sentence is only (re)translated as a whole
    groups = [g for g in sentence_groups(segments) if any(not s.get("tr") for s in g)]
    total = len(segments)
    lock = threading.Lock()

    def done_count():
        return sum(1 for s in segments if s.get("tr"))

    if settings["engine"] == "google":
        def one(group):
            source = " ".join(s["text"] for s in group)
            try:
                whole = google_translate(source, settings["target_lang"])
            except Exception:  # noqa: BLE001
                whole = source
            pieces = split_proportional(whole, [len(s["text"]) for s in group])
            with lock:
                for seg, piece in zip(group, pieces):
                    seg["tr"] = piece or "…"
                on_progress(done_count(), total)

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(one, groups))
        return

    # Chunks of about chunk_size lines that never cut a sentence in two
    size = max(10, int(settings.get("chunk_size", 60)))
    chunks: list[list[dict]] = []
    for group in groups:
        if chunks and len(chunks[-1]) + len(group) <= size:
            chunks[-1].extend(group)
        else:
            chunks.append(list(group))
    by_id = {s["id"]: s for s in segments}

    def run_chunk(chunk):
        first = chunk[0]["id"]
        prev = [by_id[i]["text"] for i in range(max(0, first - 4), first) if i in by_id]
        res = _translate_items(chunk, prev, meta, ctx, settings)
        with lock:
            for seg in chunk:
                seg["tr"] = res.get(seg["id"]) or seg.get("tr")
            on_progress(done_count(), total)

    if not chunks:
        return
    # The first chunk goes alone so the start of the video is ready quickly
    run_chunk(chunks[0])
    with ThreadPoolExecutor(max_workers=max(1, int(settings.get("parallel", 3)))) as pool:
        list(pool.map(run_chunk, chunks[1:]))

    missing = [s for s in segments if not s.get("tr")]
    if missing:
        raise TranslateError(f"Claude không trả về bản dịch cho {len(missing)} câu. Bấm 'Xử lý lại' để thử tiếp.")
