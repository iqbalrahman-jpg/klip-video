from __future__ import annotations

import mimetypes
import shutil
import uuid
from pathlib import Path
from typing import Any, Dict

import uvicorn
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.ai import OpenAIService
from app.config import settings
from app.db import Database
from app.media import binaries_ready
from app.pipeline import JobManager
from app.schemas import RenderRequest, SubtitleStyle, UploadIntent, UrlProjectRequest
from app.storage import ObjectStorage, StorageError

db = Database(settings.database_path)
try:
    storage = ObjectStorage(settings)
    storage_error = ""
except StorageError as exc:
    storage = None
    storage_error = str(exc)
ai = OpenAIService(settings)
jobs = JobManager(settings, db, storage, ai) if storage else None

app = FastAPI(title="Klip Video", version="0.1.0")


def require_storage() -> ObjectStorage:
    if storage is None:
        raise HTTPException(status_code=503, detail=storage_error or "Storage is not configured")
    return storage


def require_jobs() -> JobManager:
    if jobs is None:
        raise HTTPException(status_code=503, detail=storage_error or "Job runner is unavailable")
    return jobs


def project_payload(project: Dict[str, Any], include_clips: bool = False) -> Dict[str, Any]:
    result = dict(project)
    result["has_source"] = bool(project.get("source_key"))
    result["preview_url"] = (
        f"/api/projects/{project['id']}/source" if project.get("source_key") else None
    )
    if include_clips:
        clips = db.get_clips(project["id"])
        for clip in clips:
            clip["download_url"] = (
                f"/api/clips/{clip['id']}/download" if clip.get("output_key") else None
            )
        result["clips"] = clips
        result["segments"] = db.get_segments(project["id"])
    return result


@app.get("/api/health")
def health() -> Dict[str, Any]:
    disk = shutil.disk_usage(settings.work_dir)
    return {
        "ok": True,
        "ffmpeg": binaries_ready(),
        "openai": bool(settings.openai_api_key),
        "storage": bool(storage),
        "storage_backend": settings.storage_backend,
        "storage_error": storage_error,
        "disk_free_bytes": disk.free,
    }


@app.get("/api/budget")
def budget() -> Dict[str, Any]:
    spent = db.monthly_spend()
    return {
        "spent": round(spent, 4),
        "cap": settings.monthly_budget_usd,
        "remaining": round(max(0, settings.monthly_budget_usd - spent), 4),
        "transcription_model": settings.transcription_model,
        "ranking_model": settings.ranking_model,
    }


@app.get("/api/storage")
def storage_usage() -> Dict[str, Any]:
    return require_storage().usage()


@app.get("/api/projects")
def list_projects() -> Dict[str, Any]:
    return {"projects": [project_payload(item) for item in db.list_projects()]}


@app.get("/api/projects/{project_id}")
def get_project(project_id: str) -> Dict[str, Any]:
    project = db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project_payload(project, include_clips=True)


@app.post("/api/projects/upload-intent")
def upload_intent(request: UploadIntent) -> Dict[str, Any]:
    store = require_storage()
    project_id = uuid.uuid4().hex
    suffix = Path(request.filename).suffix.lower() or ".mp4"
    key = f"projects/{project_id}/source{suffix}"
    title = request.title.strip() or Path(request.filename).stem[:180]
    project = db.create_project(project_id, title, "upload", request.filename)
    db.update_project(project_id, source_key=key)
    if settings.storage_backend == "r2":
        return {
            "project": project_payload(db.get_project(project_id) or project),
            "upload": {
                "method": "PUT",
                "url": store.presign_put(key, request.content_type),
                "headers": {"Content-Type": request.content_type},
            },
        }
    return {
        "project": project_payload(db.get_project(project_id) or project),
        "upload": {"method": "POST", "url": f"/api/projects/{project_id}/upload", "headers": {}},
    }


@app.post("/api/projects/{project_id}/upload")
def proxy_upload(project_id: str, file: UploadFile = File(...)) -> Dict[str, Any]:
    project = db.get_project(project_id)
    if not project or not project.get("source_key"):
        raise HTTPException(status_code=404, detail="Project not found")
    content_type = file.content_type or mimetypes.guess_type(file.filename or "")[0] or "video/mp4"
    require_storage().put_fileobj(file.file, project["source_key"], content_type)
    db.update_project(project_id, status="uploaded", progress=10, error=None)
    return project_payload(db.get_project(project_id) or project)


@app.post("/api/projects/{project_id}/upload-complete")
def upload_complete(project_id: str) -> Dict[str, Any]:
    project = db.get_project(project_id)
    if not project or not project.get("source_key"):
        raise HTTPException(status_code=404, detail="Project not found")
    if not require_storage().exists(project["source_key"]):
        raise HTTPException(status_code=400, detail="Uploaded object was not found")
    db.update_project(project_id, status="uploaded", progress=10, error=None)
    require_jobs().submit_analysis(project_id)
    return project_payload(db.get_project(project_id) or project)


@app.post("/api/projects/url")
def create_url_project(request: UrlProjectRequest) -> Dict[str, Any]:
    require_jobs()
    if not request.url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Only HTTP(S) URLs are supported")
    project_id = uuid.uuid4().hex
    project = db.create_project(
        project_id, request.title.strip() or "Video from URL", "url", source_url=request.url
    )
    require_jobs().submit_url(project_id)
    return project_payload(project)


@app.post("/api/projects/{project_id}/retry")
def retry_project(project_id: str) -> Dict[str, Any]:
    project = db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.get("source_key"):
        require_jobs().submit_analysis(project_id)
    elif project.get("source_url"):
        require_jobs().submit_url(project_id)
    else:
        raise HTTPException(status_code=400, detail="No source is available for retry")
    return {"ok": True}


@app.post("/api/projects/{project_id}/reanalyze-high-quality")
def reanalyze_high_quality(project_id: str) -> Dict[str, Any]:
    project = db.get_project(project_id)
    if not project or not project.get("source_key"):
        raise HTTPException(status_code=404, detail="A retained source video is required")
    if any(clip.get("output_key") for clip in db.get_clips(project_id)):
        raise HTTPException(
            status_code=400,
            detail="Delete rendered outputs before replacing the transcript and candidates",
        )
    require_jobs().submit_analysis(project_id, high_quality=True)
    return {"ok": True}


@app.get("/api/projects/{project_id}/source")
def project_source(project_id: str):
    project = db.get_project(project_id)
    if not project or not project.get("source_key"):
        raise HTTPException(status_code=404, detail="Source not found")
    location = require_storage().presign_get(project["source_key"], expires=3600)
    if settings.storage_backend == "r2":
        return RedirectResponse(location)
    return FileResponse(location, media_type="video/mp4", filename=project.get("source_filename"))


@app.post("/api/clips/{clip_id}/render")
def render_clip(clip_id: int, request: RenderRequest) -> Dict[str, Any]:
    clip = db.get_clip(clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    project = db.get_project(clip["project_id"])
    if not project or not project.get("source_key"):
        raise HTTPException(status_code=400, detail="The source has already been finalized")
    if request.end <= request.start:
        raise HTTPException(status_code=400, detail="End time must be after start time")
    if request.end - request.start > 180:
        raise HTTPException(status_code=400, detail="Clips cannot exceed 180 seconds")
    db.update_clip(
        clip_id,
        start=request.start,
        end=request.end,
        title=request.title.strip() or clip["title"],
        status="queued",
        render_settings={
            "caption_preset": request.caption_preset,
            "caption_font": request.caption_font,
            "caption_size": request.caption_size,
            "caption_color": request.caption_color,
            "caption_bold": request.caption_bold,
            "caption_outline_color": request.caption_outline_color,
            "caption_outline_width": request.caption_outline_width,
            "caption_background": request.caption_background,
            "caption_background_color": request.caption_background_color,
            "caption_background_opacity": request.caption_background_opacity,
            "format": request.format,
            "layout": request.layout,
            "crop_focus": request.crop_focus,
            "caption_position": request.caption_position,
        },
    )
    require_jobs().submit_render(clip_id)
    return {"ok": True}


@app.put("/api/projects/{project_id}/subtitle-style")
def apply_project_subtitle_style(project_id: str, request: SubtitleStyle) -> Dict[str, Any]:
    project = db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if not project.get("source_key"):
        raise HTTPException(status_code=400, detail="The source has already been finalized")
    clips = db.get_clips(project_id)
    if any(clip.get("status") in {"queued", "rendering"} for clip in clips):
        raise HTTPException(status_code=409, detail="Wait for active renders to finish")
    updated = db.merge_project_clip_render_settings(project_id, request.model_dump())
    return {"ok": True, "updated": updated, "project": project_payload(project, include_clips=True)}


@app.get("/api/clips/{clip_id}/download")
def download_clip(clip_id: int):
    clip = db.get_clip(clip_id)
    if not clip or not clip.get("output_key"):
        raise HTTPException(status_code=404, detail="Rendered clip not found")
    location = require_storage().presign_get(clip["output_key"], expires=3600)
    if settings.storage_backend == "r2":
        return RedirectResponse(location)
    render_settings = clip.get("render_settings") or {}
    format_suffix = (
        "16x9" if render_settings.get("format") == "landscape_16_9" else "9x16"
    )
    return FileResponse(
        location,
        media_type="video/mp4",
        filename=f"{clip['title']}-{format_suffix}.mp4",
    )


@app.post("/api/projects/{project_id}/finalize")
def finalize_project(project_id: str) -> Dict[str, Any]:
    project = db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if not any(clip.get("output_key") for clip in db.get_clips(project_id)):
        raise HTTPException(status_code=400, detail="Render at least one clip before finalizing")
    require_jobs().finalize(project_id)
    return project_payload(db.get_project(project_id) or project, include_clips=True)


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str) -> Dict[str, Any]:
    if not db.get_project(project_id):
        raise HTTPException(status_code=404, detail="Project not found")
    require_jobs().delete_project_files(project_id)
    db.delete_project(project_id)
    return {"ok": True}


STATIC_DIR = Path(__file__).parent / "static"
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")


def run() -> None:
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=False)


if __name__ == "__main__":
    run()
