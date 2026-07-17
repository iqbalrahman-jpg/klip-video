from __future__ import annotations

import shutil
import threading
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List

from yt_dlp import YoutubeDL

from app import media
from app.ai import OpenAIService
from app.candidates import select_for_ai
from app.config import Settings
from app.db import Database
from app.storage import ObjectStorage


class BudgetExceeded(RuntimeError):
    pass


class JobManager:
    def __init__(
        self,
        config: Settings,
        database: Database,
        storage: ObjectStorage,
        ai: OpenAIService,
    ):
        self.config = config
        self.db = database
        self.storage = storage
        self.ai = ai
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="klip-worker")
        self._jobs: Dict[str, Future] = {}
        self._lock = threading.Lock()

    def _submit(self, key: str, function: Any, *args: Any) -> None:
        with self._lock:
            current = self._jobs.get(key)
            if current and not current.done():
                raise RuntimeError("This job is already running")
            self._jobs[key] = self.executor.submit(function, *args)

    def submit_analysis(self, project_id: str, high_quality: bool = False) -> None:
        self._submit(f"project:{project_id}", self._analysis_guard, project_id, high_quality)

    def submit_url(self, project_id: str) -> None:
        self._submit(f"project:{project_id}", self._url_guard, project_id)

    def submit_render(self, clip_id: int) -> None:
        self._submit(f"clip:{clip_id}", self._render_guard, clip_id)

    def _fail_project(self, project_id: str, exc: Exception) -> None:
        status = "budget_blocked" if isinstance(exc, BudgetExceeded) else "failed"
        self.db.update_project(project_id, status=status, error=str(exc)[:2000])

    def _analysis_guard(self, project_id: str, high_quality: bool = False) -> None:
        try:
            self.analyze(project_id, high_quality=high_quality)
        except Exception as exc:
            self._fail_project(project_id, exc)
        finally:
            shutil.rmtree(self.config.work_dir / project_id / "analysis", ignore_errors=True)

    def _url_guard(self, project_id: str) -> None:
        try:
            self.ingest_url(project_id)
            self.analyze(project_id)
        except Exception as exc:
            self._fail_project(project_id, exc)
        finally:
            shutil.rmtree(self.config.work_dir / project_id / "analysis", ignore_errors=True)
            shutil.rmtree(self.config.work_dir / project_id / "download", ignore_errors=True)

    def _render_guard(self, clip_id: int) -> None:
        clip = self.db.get_clip(clip_id)
        if not clip:
            return
        try:
            self.render(clip_id)
        except Exception as exc:
            self.db.update_clip(clip_id, status="failed")
            self.db.update_project(clip["project_id"], error=f"Render failed: {exc}"[:2000])
        finally:
            shutil.rmtree(
                self.config.work_dir / clip["project_id"] / f"render-{clip_id}",
                ignore_errors=True,
            )

    def _ensure_budget(self, estimated: float) -> None:
        spent = self.db.monthly_spend()
        if spent + estimated > self.config.monthly_budget_usd:
            remaining = max(0, self.config.monthly_budget_usd - spent)
            raise BudgetExceeded(
                f"Estimated AI cost ${estimated:.3f} exceeds the remaining monthly budget "
                f"of ${remaining:.3f}."
            )

    def ingest_url(self, project_id: str) -> None:
        project = self.db.get_project(project_id)
        if not project or not project.get("source_url"):
            raise RuntimeError("Project URL is missing")
        self.db.update_project(project_id, status="downloading", progress=5, error=None)
        work = self.config.work_dir / project_id / "download"
        work.mkdir(parents=True, exist_ok=True)
        template = str(work / "source.%(ext)s")
        options = {
            "outtmpl": template,
            "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            "merge_output_format": "mp4",
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
        }
        with YoutubeDL(options) as downloader:
            info = downloader.extract_info(project["source_url"], download=True)
            prepared = Path(downloader.prepare_filename(info))
        possible = [prepared, prepared.with_suffix(".mp4")] + list(work.glob("source.*"))
        source = next((path for path in possible if path.is_file()), None)
        if source is None:
            raise RuntimeError("The video URL downloaded but no media file was produced")
        key = f"projects/{project_id}/source{source.suffix.lower()}"
        self.storage.put_path(source, key, "video/mp4")
        title = project["title"] or str(info.get("title") or "Untitled video")[:180]
        self.db.update_project(
            project_id,
            source_key=key,
            title=title,
            status="uploaded",
            progress=10,
        )
        shutil.rmtree(work, ignore_errors=True)

    def analyze(self, project_id: str, high_quality: bool = False) -> None:
        project = self.db.get_project(project_id)
        if not project or not project.get("source_key"):
            raise RuntimeError("Upload is incomplete")
        if not self.storage.exists(project["source_key"]):
            raise RuntimeError("The source video was not found in storage")
        if not media.binaries_ready():
            raise RuntimeError(
                "FFmpeg Full is required. Install it with `brew install ffmpeg-full`."
            )

        work = self.config.work_dir / project_id / "analysis"
        shutil.rmtree(work, ignore_errors=True)
        chunks_dir = work / "chunks"
        chunks_dir.mkdir(parents=True, exist_ok=True)
        audio_path = work / "audio.mp3"
        source = self.storage.presign_get(project["source_key"], expires=6 * 3600)

        self.db.update_project(project_id, status="extracting", progress=12, error=None)
        duration = media.probe_duration(source)
        transcription_model = (
            self.config.high_quality_transcription_model
            if high_quality
            else self.config.transcription_model
        )
        transcription_rate = (
            self.config.high_quality_transcription_usd_per_minute
            if high_quality
            else self.config.transcription_usd_per_minute
        )
        estimated = duration / 60 * transcription_rate + 0.08
        self._ensure_budget(estimated)
        self.db.update_project(project_id, duration=duration, estimated_cost=estimated)
        media.extract_audio(source, audio_path)

        self.db.update_project(project_id, status="transcribing", progress=20)
        silence_ends = media.detect_silence_ends(audio_path)
        ranges = media.choose_segments(duration, silence_ends)
        segments: List[Dict[str, Any]] = []
        previous_context = ""
        for index, (start, end) in enumerate(ranges):
            chunk_path = chunks_dir / f"{index:04d}.mp3"
            media.extract_audio_chunk(audio_path, start, end, chunk_path)
            transcript = self.ai.transcribe(chunk_path, previous_context, model=transcription_model)
            if transcript:
                segment = {"start": start, "end": end, "transcript": transcript}
                segments.append(segment)
                previous_context = transcript
            minutes = (end - start) / 60
            self.db.add_usage(
                project_id,
                "transcription",
                transcription_model,
                minutes * transcription_rate,
                audio_minutes=minutes,
            )
            progress = 20 + round(43 * (index + 1) / max(1, len(ranges)))
            self.db.update_project(project_id, progress=progress)
            chunk_path.unlink(missing_ok=True)

        if not segments:
            raise RuntimeError("No speech could be transcribed from this video")

        candidates = select_for_ai(segments, self.config.max_candidates_for_ai)
        candidate_by_id = {item["candidate_id"]: item for item in candidates}
        self.db.replace_segments(project_id, candidates)
        estimated_input = sum(len(item["transcript"]) for item in candidates) // 4 + 1200
        estimated_output = self.config.top_clips * 140
        ranking_estimate = (
            estimated_input / 1_000_000 * self.config.ranking_input_usd_per_million
            + estimated_output / 1_000_000 * self.config.ranking_output_usd_per_million
        )
        self._ensure_budget(ranking_estimate)

        self.db.update_project(project_id, status="ranking", progress=72)
        ranking, input_tokens, output_tokens = self.ai.rank(candidates, self.config.top_clips)
        ranking_cost = (
            input_tokens / 1_000_000 * self.config.ranking_input_usd_per_million
            + output_tokens / 1_000_000 * self.config.ranking_output_usd_per_million
        )
        self.db.add_usage(
            project_id,
            "ranking",
            self.config.ranking_model,
            ranking_cost,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

        clips = []
        used = set()
        for ranked in sorted(ranking.clips, key=lambda item: item.score, reverse=True):
            candidate = candidate_by_id.get(ranked.candidate_id)
            if not candidate or ranked.candidate_id in used:
                continue
            used.add(ranked.candidate_id)
            start = max(
                float(candidate["start"]),
                float(candidate["start"]) + ranked.start_adjustment_seconds,
            )
            end = min(
                float(candidate["end"]), float(candidate["end"]) + ranked.end_adjustment_seconds
            )
            if end - start < 10:
                start, end = float(candidate["start"]), float(candidate["end"])
            clips.append(
                {
                    "candidate_id": ranked.candidate_id,
                    "start": round(start, 3),
                    "end": round(end, 3),
                    "title": ranked.title,
                    "transcript": candidate["transcript"],
                    "score": ranked.score,
                    "reason": ranked.reason,
                    "hook": ranked.hook,
                }
            )
        if not clips:
            raise RuntimeError("The ranking model did not select any valid clips")
        for old_clip in self.db.get_clips(project_id):
            if old_clip.get("output_key"):
                self.storage.delete(old_clip["output_key"])
        self.db.replace_clips(project_id, clips)
        self.db.update_project(project_id, status="candidates_ready", progress=85, error=None)
        shutil.rmtree(work, ignore_errors=True)

    def render(self, clip_id: int) -> None:
        clip = self.db.get_clip(clip_id)
        if not clip:
            raise RuntimeError("Clip not found")
        project = self.db.get_project(clip["project_id"])
        if not project or not project.get("source_key"):
            raise RuntimeError("The source was already finalized and deleted")
        if not self.storage.exists(project["source_key"]):
            raise RuntimeError("The source video is no longer available")
        settings = clip.get("render_settings") or {}
        work = self.config.work_dir / project["id"] / f"render-{clip_id}"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True, exist_ok=True)
        output = work / f"clip-{clip_id}.mp4"
        subtitles = work / "captions.ass"
        duration = float(clip["end"]) - float(clip["start"])
        output_format = str(settings.get("format", "vertical_9_16"))
        layout = str(settings.get("layout", "blur"))
        crop_focus = str(settings.get("crop_focus", "center"))
        caption_position = str(settings.get("caption_position", "bottom"))
        output_width, output_height = media.output_dimensions(output_format)
        media.build_ass_file(
            subtitles,
            clip["title"],
            clip["transcript"],
            duration,
            int(settings.get("caption_size", 64)),
            output_width,
            output_height,
            caption_position,
            str(settings.get("caption_font", "Arial")),
            str(settings.get("caption_color", "#FFFFFF")),
            bool(settings.get("caption_bold", True)),
            str(settings.get("caption_outline_color", "#101010")),
            int(settings.get("caption_outline_width", 5)),
            str(settings.get("caption_background", "shadow")),
            str(settings.get("caption_background_color", "#000000")),
            int(settings.get("caption_background_opacity", 50)),
        )
        self.db.update_clip(clip_id, status="rendering")
        source = self.storage.presign_get(project["source_key"], expires=6 * 3600)
        media.render_video(
            source,
            output,
            float(clip["start"]),
            float(clip["end"]),
            subtitles,
            output_format,
            layout,
            crop_focus,
        )
        key = f"projects/{project['id']}/outputs/clip-{clip_id}-{uuid.uuid4().hex[:8]}.mp4"
        self.storage.put_path(output, key, "video/mp4")
        old_key = clip.get("output_key")
        self.db.update_clip(clip_id, status="rendered", output_key=key)
        if old_key and old_key != key:
            self.storage.delete(old_key)
        shutil.rmtree(work, ignore_errors=True)

    def finalize(self, project_id: str) -> None:
        project = self.db.get_project(project_id)
        if not project:
            raise RuntimeError("Project not found")
        if project.get("source_key"):
            self.storage.delete(project["source_key"])
        shutil.rmtree(self.config.work_dir / project_id, ignore_errors=True)
        self.db.update_project(
            project_id,
            source_key=None,
            status="completed",
            progress=100,
            error=None,
        )

    def delete_project_files(self, project_id: str) -> None:
        project = self.db.get_project(project_id)
        if not project:
            return
        if project.get("source_key"):
            self.storage.delete(project["source_key"])
        for clip in self.db.get_clips(project_id):
            if clip.get("output_key"):
                self.storage.delete(clip["output_key"])
        shutil.rmtree(self.config.work_dir / project_id, ignore_errors=True)
