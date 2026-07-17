from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _path(name: str, default: str) -> Path:
    return Path(os.getenv(name, default)).expanduser().resolve()


@dataclass(frozen=True)
class Settings:
    host: str = os.getenv("APP_HOST", "127.0.0.1")
    port: int = int(os.getenv("APP_PORT", "8787"))
    database_path: Path = _path("DATABASE_PATH", "data/klip.db")
    work_dir: Path = _path("WORK_DIR", "work")
    local_storage_dir: Path = _path("LOCAL_STORAGE_DIR", "data/objects")

    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    transcription_model: str = os.getenv("OPENAI_TRANSCRIPTION_MODEL", "gpt-4o-mini-transcribe")
    high_quality_transcription_model: str = os.getenv(
        "OPENAI_HIGH_QUALITY_TRANSCRIPTION_MODEL", "gpt-4o-transcribe"
    )
    ranking_model: str = os.getenv("OPENAI_RANKING_MODEL", "gpt-5.6-terra")
    monthly_budget_usd: float = float(os.getenv("MONTHLY_AI_BUDGET_USD", "10"))
    transcription_usd_per_minute: float = float(os.getenv("TRANSCRIPTION_USD_PER_MINUTE", "0.003"))
    high_quality_transcription_usd_per_minute: float = float(
        os.getenv("HIGH_QUALITY_TRANSCRIPTION_USD_PER_MINUTE", "0.006")
    )
    ranking_input_usd_per_million: float = float(os.getenv("RANKING_INPUT_USD_PER_MILLION", "2.50"))
    ranking_output_usd_per_million: float = float(
        os.getenv("RANKING_OUTPUT_USD_PER_MILLION", "15.00")
    )

    storage_backend: str = os.getenv("STORAGE_BACKEND", "local").lower()
    r2_endpoint_url: str = os.getenv("R2_ENDPOINT_URL", "")
    r2_access_key_id: str = os.getenv("R2_ACCESS_KEY_ID", "")
    r2_secret_access_key: str = os.getenv("R2_SECRET_ACCESS_KEY", "")
    r2_bucket_name: str = os.getenv("R2_BUCKET_NAME", "klip-video")

    max_candidates_for_ai: int = int(os.getenv("MAX_CANDIDATES_FOR_AI", "25"))
    top_clips: int = int(os.getenv("TOP_CLIPS", "10"))

    def prepare(self) -> None:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.local_storage_dir.mkdir(parents=True, exist_ok=True)

    @property
    def r2_configured(self) -> bool:
        return bool(
            self.r2_endpoint_url
            and self.r2_access_key_id
            and self.r2_secret_access_key
            and self.r2_bucket_name
        )

    @property
    def storage_ready(self) -> bool:
        return self.storage_backend == "local" or self.r2_configured


settings = Settings()
settings.prepare()
