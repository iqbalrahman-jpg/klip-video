from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from openai import OpenAI

from app.config import Settings
from app.schemas import RankingResponse


class AIError(RuntimeError):
    pass


SYSTEM_PROMPT = """You are an expert short-form video editor selecting highlights from a
podcast or talking-head video. Rank moments for TikTok, Reels, and YouTube Shorts. Reward a
strong immediate hook, standalone clarity, a useful insight or satisfying story, emotional or
surprising language, and a clear payoff. Penalize sections requiring earlier context, generic
small talk, repetition, unfinished thoughts, and clickbait that the section does not deliver.
Return only the strongest, diverse clips. Keep timing adjustments small and within the supplied
candidate boundaries. Titles must be truthful, concise, and use the transcript's language."""


class OpenAIService:
    def __init__(self, config: Settings, client: Optional[OpenAI] = None):
        self.config = config
        self._client = client

    @property
    def client(self) -> OpenAI:
        if not self.config.openai_api_key:
            raise AIError("OPENAI_API_KEY is not configured")
        if self._client is None:
            self._client = OpenAI(api_key=self.config.openai_api_key)
        return self._client

    def transcribe(
        self, audio_path: Path, previous_context: str = "", model: Optional[str] = None
    ) -> str:
        prompt = (
            "Podcast transcript. Preserve the spoken language, punctuation, names, and technical "
            "terms. Previous context: " + previous_context[-500:]
            if previous_context
            else "Podcast transcript. Preserve the spoken language, punctuation, names, and technical terms."
        )
        try:
            with audio_path.open("rb") as audio_file:
                response = self.client.audio.transcriptions.create(
                    model=model or self.config.transcription_model,
                    file=audio_file,
                    response_format="text",
                    prompt=prompt,
                )
        except Exception as exc:
            raise AIError(f"Transcription failed: {exc}") from exc
        if isinstance(response, str):
            return response.strip()
        return str(getattr(response, "text", response)).strip()

    def rank(
        self, candidates: List[Dict[str, Any]], top_n: int
    ) -> Tuple[RankingResponse, int, int]:
        compact = [
            {
                "candidate_id": item["candidate_id"],
                "start_seconds": round(float(item["start"]), 2),
                "end_seconds": round(float(item["end"]), 2),
                "local_signal_score": item.get("local_score", 0),
                "transcript": item["transcript"],
            }
            for item in candidates
        ]
        user_prompt = (
            f"Select and rank up to {top_n} distinct clips from these candidates. Scores must "
            "reflect quality rather than merely filling the quota.\n\n"
            + json.dumps(compact, ensure_ascii=False)
        )
        try:
            response = self.client.responses.parse(
                model=self.config.ranking_model,
                reasoning={"effort": "medium"},
                input=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                text_format=RankingResponse,
            )
        except Exception as exc:
            raise AIError(f"Highlight ranking failed: {exc}") from exc
        parsed = response.output_parsed
        if parsed is None:
            raise AIError("The ranking model returned no structured result")
        usage = getattr(response, "usage", None)
        input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
        output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
        return parsed, input_tokens, output_tokens
