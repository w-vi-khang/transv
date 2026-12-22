"""Per-video storage and the background processing queue."""
from __future__ import annotations

import json
import queue
import shutil
import threading
import time
import traceback
from pathlib import Path

from . import dub, offline_tts, segments as seglib, translate, tts, youtube
from .config import VIDEOS_DIR, find_ffmpeg, has_demucs, has_whisper, load_settings

_save_lock = threading.RLock()

VOICE_PATIENCE = 60  # seconds to wait for a refusing voice service when nothing else is running
MIX_LIMIT = 0.1  # above this share of missing lines, the whole video gets the offline voice


def video_dir(video_id: str) -> Path:
    return VIDEOS_DIR / video_id


def load_video(video_id: str) -> dict | None:
    path = video_dir(video_id) / "video.json"
    if not path.exists():
        return None
    try:
        with _save_lock:  # Windows refuses to replace a file that is open for reading
            text = path.read_text(encoding="utf-8")
        return json.loads(text)
    except ValueError:
        return None


def save_video(video: dict) -> None:
    with _save_lock:
        folder = video_dir(video["id"])
        folder.mkdir(parents=True, exist_ok=True)
        video["updated"] = time.time()
        tmp = folder / "video.json.tmp"
        tmp.write_text(json.dumps(video, ensure_ascii=False), encoding="utf-8")
        for wait in (0.05, 0.1, 0.2, 0.5, 1, 2, None):
            try:
                tmp.replace(folder / "video.json")
                break
            except PermissionError:  # another program (antivirus, sync, backup) has it open
                if wait is None:
                    raise
                time.sleep(wait)


def list_videos() -> list[dict]:
    out = []
    if VIDEOS_DIR.exists():
        for folder in VIDEOS_DIR.iterdir():
            video = load_video(folder.name)
            if video:
                video.pop("segments", None)
                video.pop("context", None)
                out.append(video)
    out.sort(key=lambda v: v.get("created", 0), reverse=True)
    return out


def delete_video(video_id: str) -> None:
    shutil.rmtree(video_dir(video_id), ignore_errors=True)


def reset_for_redo(video: dict, redo: str) -> None:
    folder = video_dir(video["id"])
    if redo == "all":
        for key in ("segments", "context", "source_lang", "dub"):
            video.pop(key, None)
        shutil.rmtree(folder / "tts", ignore_errors=True)
        for name in ("dub.m4a", "vocals.flac"):
            (folder / name).unlink(missing_ok=True)
    elif redo == "translate":
        if video.get("seg_version") != seglib.VERSION:
            video.pop("segments", None)  # cut by older rules: rebuild from the captions
        video.pop("context", None)
        for seg in video.get("segments", []):
            seg.pop("tr", None)
            seg.pop("s", None)  # regroup sentences with the current rules
        video.pop("dub", None)
        (folder / "dub.m4a").unlink(missing_ok=True)
    elif redo == "tts":
        for seg in video.get("segments", []):
            seg.pop("tts", None)
        video.pop("dub", None)
        (folder / "dub.m4a").unlink(missing_ok=True)
    elif redo == "dub":
        video.pop("dub", None)
        (folder / "dub.m4a").unlink(missing_ok=True)


class JobQueue:
    def __init__(self) -> None:
        self._queue: queue.Queue[str] = queue.Queue()
        self._pending: set[str] = set()
        self._lock = threading.Lock()
        threading.Thread(target=self._worker, daemon=True).start()

    def submit(self, video_id: str) -> None:
        with self._lock:
            if video_id in self._pending:
                return
            self._pending.add(video_id)
        self._queue.put(video_id)

    def resume_unfinished(self) -> None:
        for video in list_videos():
            if video.get("status") in ("queued", "processing"):
                self.submit(video["id"])

    def _worker(self) -> None:
        while True:
            video_id = self._queue.get()
            try:
                process(video_id)
            except Exception:  # noqa: BLE001 - recorded in video.json
                traceback.print_exc()
            finally:
                with self._lock:
                    self._pending.discard(video_id)


def _set(video: dict, stage: str, progress: float | None = None, **extra) -> None:
    video["status"] = "processing"
    video["stage"] = stage
    if progress is not None:
        video["progress"] = round(progress, 3)
    video.update(extra)
    save_video(video)


class _Separation(threading.Thread):
    """Download the original audio and split off the human voice in the background."""

    def __init__(self, video_id: str, folder: Path) -> None:
        super().__init__(daemon=True)
        self.video_id, self.folder = video_id, folder
        self.audio: Path | None = None
        self.error: Exception | None = None
        self.stage, self.progress = "Tải audio gốc", 0.0
        self.start()

    def run(self) -> None:
        try:
            self.audio = youtube.download_audio(self.video_id, self.folder / "audio")
            self.stage = "Tách giọng người"
            dub.ensure_vocals(self.folder, self.audio, lambda p: setattr(self, "progress", p))
        except Exception as exc:  # noqa: BLE001 - reported by process(), which falls back to ducking
            self.error = exc


def _use_offline_voice(video: dict, segs: list[dict], voice: str, folder: Path) -> int:
    """Voice what the online service refused. Returns how many lines still have no voice."""
    missing = [i for i, s in enumerate(segs) if s.get("tr") and not s.get("tts")]
    # A few lines in another voice are fine; many would keep switching between two speakers
    everything = len(missing) > MIX_LIMIT * len(segs)
    todo = list(range(len(segs))) if everything else missing
    try:
        _set(video, "Tạo giọng offline", 0)
        silent = tts.speak_offline(segs, todo, voice, folder, lambda d, t: _set(video, "Tạo giọng offline", d / t))
    except Exception:  # noqa: BLE001 - e.g. the voice could not be downloaded
        traceback.print_exc()
        return sum(1 for s in segs if s.get("tr") and not s.get("tts"))
    video["warning"] = (
        f"Dịch vụ giọng đọc từ chối {len(missing)}/{len(segs)} câu, nên "
        + ("cả video dùng giọng offline. " if everything else "các câu đó dùng giọng offline. ")
        + "Muốn thử lại giọng Microsoft, chọn 'Thử lại giọng Microsoft'. "
    )
    return silent


def process(video_id: str) -> None:
    video = load_video(video_id)
    if not video:
        return
    settings = load_settings()
    folder = video_dir(video_id)
    video.update(error=None, warning=None, target_lang=settings["target_lang"],
                 engine=settings["engine"], voice=settings["voice"])
    try:
        # 1. Metadata
        if not video.get("title") or video["title"] == video_id:
            _set(video, "Lấy thông tin video", 0)
            video.update(youtube.fetch_meta(video_id))

        # 2. Transcript -> sentence segments
        if not video.get("segments"):
            _set(video, "Lấy phụ đề gốc", 0)
            data = youtube.fetch_transcript(video_id, settings["target_lang"])
            if data is None:
                if not has_whisper():
                    raise RuntimeError(
                        "Video không có phụ đề. Cài 'faster-whisper' (setup.ps1 -WithWhisper) "
                        "để tự nhận dạng giọng nói."
                    )
                _set(video, "Tải audio để nhận dạng giọng nói", 0)
                audio = youtube.download_audio(video_id, folder / "audio")
                _set(video, "Nhận dạng giọng nói (Whisper)", 0)
                data = youtube.transcribe_with_whisper(audio)
            video["source_lang"] = data["lang"]
            video["auto_captions"] = data["generated"]
            video["segments"] = seglib.build_segments(data["snippets"])
            if not video["segments"]:
                raise RuntimeError("Phụ đề gốc rỗng.")
            seglib.assign_sentences(video["segments"])
            video["seg_version"] = seglib.VERSION
        segs = video["segments"]

        # 3. Context + glossary (Claude only)
        if settings["engine"] == "claude" and not video.get("context"):
            _set(video, "Phân tích ngữ cảnh & thuật ngữ", 0)
            video["context"] = translate.build_context(video, segs, settings)

        # 4. Translation
        if any(not s.get("tr") for s in segs):
            _set(video, "Dịch", sum(1 for s in segs if s.get("tr")) / len(segs))
            translate.translate_segments(
                segs, video, video.get("context") or {}, settings,
                lambda done, total: _set(video, "Dịch", done / total),
            )
        video["translated"] = True

        # 5. AI voice
        _set(video, "Tạo giọng đọc AI", 0)
        spare = None
        if settings["offline_fallback"] == "on" and not offline_tts.is_offline(settings["voice"]):
            spare = offline_tts.voice_for(settings["target_lang"])
        separate = settings["separation"] != "off" and has_demucs() and bool(find_ffmpeg())
        # Both steps are slow and independent, so the voice is separated while the AI voice is made
        split = _Separation(video_id, folder) if separate and not (folder / "dub.m4a").exists() else None
        deadline = time.time() + VOICE_PATIENCE

        def keep_trying() -> bool:
            return bool(split and split.is_alive()) or time.time() < deadline

        def speak() -> int:
            return tts.synthesize(segs, settings["voice"], folder,
                                  lambda d, t: _set(video, "Tạo giọng đọc AI", d / t),
                                  keep_trying if spare else None)

        silent = speak()
        if split:
            while split.is_alive():
                _set(video, split.stage, split.progress)
                split.join(1)
            if silent and not spare:  # the voice service has had a rest: ask again
                silent = speak()
        if silent and spare:
            silent = _use_offline_voice(video, segs, spare, folder)
        video["has_tts"] = any(s.get("tts") for s in segs)
        if silent:
            video["warning"] = (video["warning"] or "") + (
                f"{silent}/{len(segs)} câu chưa có giọng AI vì dịch vụ giọng đọc từ chối yêu cầu. "
                "Phụ đề vẫn đầy đủ. Chờ một lúc rồi chọn 'Tạo tiếp giọng còn thiếu'."
            )

        # 6. Dub track with the human voice removed only during spoken lines
        if video["has_tts"] and settings["separation"] != "off" and not (folder / "dub.m4a").exists():
            if separate:
                try:
                    if split.error:
                        raise split.error
                    dub.build_dub_track(segs, folder, split.audio, lambda stage, p: _set(video, stage, p))
                except Exception as exc:  # noqa: BLE001 - fall back to ducking
                    traceback.print_exc()
                    video["warning"] = (video["warning"] or "") + f" Không tách được giọng ({exc}); dùng chế độ hạ âm lượng."
            else:
                video["warning"] = (video["warning"] or "") + (
                    " Chưa cài Demucs/ffmpeg: lồng tiếng sẽ hạ âm lượng video thay vì tách giọng. "
                    "Chạy setup.ps1 -WithSeparation để bật."
                )
        video["dub"] = {"mode": "track", "file": "dub.m4a"} if (folder / "dub.m4a").exists() else {"mode": "duck"}
        shutil.rmtree(folder / "audio", ignore_errors=True)

        video.update(status="ready", stage="Hoàn tất", progress=1.0, finished=time.time())
        save_video(video)
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        video.update(status="error", error=str(exc))
        save_video(video)
