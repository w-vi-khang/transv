"""Paths, settings and discovery of external tools (Claude CLI, ffmpeg)."""
from __future__ import annotations

import json
import os
import shutil
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
DATA_DIR = Path(os.environ.get("TRANSV_DATA", ROOT / "data"))
VIDEOS_DIR = DATA_DIR / "videos"
SETTINGS_FILE = DATA_DIR / "settings.json"

DEFAULT_SETTINGS = {
    # Ngôn ngữ đích của bản dịch
    "target_lang": "vi",
    # "claude" (Claude CLI trên máy) hoặc "google" (Google Translate miễn phí, kém chính xác hơn)
    "engine": "claude",
    # Model Claude dùng để dịch: "sonnet" (cân bằng) hoặc "haiku" (nhanh, rẻ)
    "claude_model": "sonnet",
    # Số câu mỗi lần gọi Claude
    "chunk_size": 60,
    # Số lần gọi Claude chạy song song
    "parallel": 3,
    # Giọng đọc edge-tts
    "voice": "vi-VN-HoaiMyNeural",
    # "on": câu nào dịch vụ giọng đọc từ chối thì đọc bằng giọng offline trên máy
    "offline_fallback": "on",
    # "auto": tách giọng người bằng Demucs nếu đã cài, "off": chỉ hạ âm lượng video khi lồng tiếng
    "separation": "auto",
    # Âm lượng video (0-100) khi đang phát lồng tiếng ở chế độ không tách giọng
    "duck_volume": 15,
    # Thuật ngữ dùng chung cho mọi video, mỗi dòng: "term = cách dịch"
    "glossary": "",
}

_lock = threading.Lock()


def load_settings() -> dict:
    data = dict(DEFAULT_SETTINGS)
    if SETTINGS_FILE.exists():
        try:
            data.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    return data


def save_settings(new: dict) -> dict:
    with _lock:
        data = load_settings()
        for key, value in new.items():
            if key in DEFAULT_SETTINGS:
                data[key] = value
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return data


def find_claude() -> list[str] | None:
    """Return the command prefix that runs the Claude CLI, or None."""
    env = os.environ.get("TRANSV_CLAUDE_BIN")
    if env:
        return [env]
    candidates = [shutil.which("claude.exe"), shutil.which("claude")]
    home = Path.home()
    candidates += [str(home / ".local" / "bin" / "claude.exe"), str(home / ".local" / "bin" / "claude")]
    for cand in candidates:
        if not cand or not Path(cand).exists():
            continue
        if cand.lower().endswith((".cmd", ".ps1", ".bat")):
            # npm shim: run the real binary to avoid cmd.exe quoting problems
            pkg = Path(cand).parent / "node_modules" / "@anthropic-ai" / "claude-code"
            exe = pkg / "bin" / "claude.exe"
            if exe.exists():
                return [str(exe)]
            cli = pkg / "cli.js"
            node = shutil.which("node")
            if cli.exists() and node:
                return [node, str(cli)]
            continue
        return [cand]
    return None


def find_ffmpeg() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    # winget installs ffmpeg here; the PATH change only applies to new shells
    winget = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    if winget.exists():
        for exe in winget.glob("Gyan.FFmpeg*/*/bin/ffmpeg.exe"):
            return str(exe)
    return None


def has_demucs() -> bool:
    try:
        import demucs  # noqa: F401
        import torch  # noqa: F401
    except ImportError:
        return False
    return True


def has_whisper() -> bool:
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return False
    return True
