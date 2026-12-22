"""HTTP server: JSON API + static web UI + media files."""
from __future__ import annotations

import time

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import jobs, offline_tts, translate, tts
from .config import (
    VIDEOS_DIR, WEB_DIR, find_claude, find_ffmpeg, has_demucs, has_whisper,
    load_settings, save_settings,
)
from .youtube import parse_video_id

app = FastAPI(title="TransV")
queue = jobs.JobQueue()
VIDEOS_DIR.mkdir(parents=True, exist_ok=True)


@app.on_event("startup")
def _resume() -> None:
    queue.resume_unfinished()


class SubmitBody(BaseModel):
    url: str
    redo: str | None = None  # all | translate | tts | dub


@app.get("/api/status")
def status():
    return {
        "claude": translate.claude_auth_status(),
        "claude_bin": " ".join(find_claude() or []),
        "ffmpeg": bool(find_ffmpeg()),
        "demucs": has_demucs(),
        "whisper": has_whisper(),
        "offline_voice": offline_tts.available(),
    }


@app.get("/api/settings")
def get_settings():
    return load_settings()


@app.put("/api/settings")
def put_settings(body: dict):
    return save_settings(body)


@app.get("/api/voices")
def voices(lang: str | None = None):
    lang = lang or load_settings()["target_lang"]
    try:
        return tts.list_voices(lang)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"Không lấy được danh sách giọng: {exc}") from exc


@app.get("/api/videos")
def videos():
    return jobs.list_videos()


@app.post("/api/videos")
def submit(body: SubmitBody):
    video_id = parse_video_id(body.url)
    if not video_id:
        raise HTTPException(400, "Link YouTube không hợp lệ")
    video = jobs.load_video(video_id)
    if video and video.get("status") == "ready" and not body.redo:
        return {"id": video_id, "cached": True}
    if not video:
        video = {"id": video_id, "url": f"https://www.youtube.com/watch?v={video_id}",
                 "title": video_id, "created": time.time()}
    if body.redo:
        jobs.reset_for_redo(video, body.redo)
    video.update(status="queued", stage="Đang chờ", progress=0, error=None)
    jobs.save_video(video)
    queue.submit(video_id)
    return {"id": video_id, "cached": False}


@app.get("/api/videos/{video_id}")
def video(video_id: str):
    data = jobs.load_video(video_id)
    if not data:
        raise HTTPException(404, "Chưa có video này")
    return data


@app.delete("/api/videos/{video_id}")
def delete(video_id: str):
    if not parse_video_id(video_id):
        raise HTTPException(400)
    jobs.delete_video(video_id)
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/watch/{video_id}")
def watch(video_id: str):
    return FileResponse(WEB_DIR / "watch.html")


app.mount("/media", StaticFiles(directory=VIDEOS_DIR), name="media")
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
