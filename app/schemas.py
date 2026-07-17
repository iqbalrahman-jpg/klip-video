from __future__ import annotations

from typing import List, Literal

from pydantic import BaseModel, Field, field_validator


class RankedClip(BaseModel):
    candidate_id: int
    score: float = Field(ge=0, le=100)
    title: str = Field(min_length=1, max_length=90)
    reason: str = Field(min_length=1, max_length=300)
    hook: str = Field(default="", max_length=180)
    start_adjustment_seconds: float = Field(default=0, ge=-3, le=3)
    end_adjustment_seconds: float = Field(default=0, ge=-3, le=3)


class RankingResponse(BaseModel):
    clips: List[RankedClip]


class UploadIntent(BaseModel):
    filename: str
    content_type: str = "video/mp4"
    title: str = ""

    @field_validator("filename")
    @classmethod
    def safe_filename(cls, value: str) -> str:
        value = value.replace("\\", "/").split("/")[-1].strip()
        if not value:
            raise ValueError("A filename is required")
        return value[:180]


class UrlProjectRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2048)
    title: str = Field(default="", max_length=180)


class SubtitleStyle(BaseModel):
    caption_preset: Literal["clean", "bold_social", "boxed", "custom"] = "clean"
    caption_font: Literal[
        "Arial", "Helvetica", "Impact", "Georgia", "Courier New", "Avenir Next"
    ] = "Arial"
    caption_size: int = Field(default=64, ge=36, le=96)
    caption_color: str = Field(default="#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")
    caption_bold: bool = True
    caption_outline_color: str = Field(default="#101010", pattern=r"^#[0-9A-Fa-f]{6}$")
    caption_outline_width: int = Field(default=5, ge=0, le=8)
    caption_background: Literal["none", "shadow", "box"] = "shadow"
    caption_background_color: str = Field(default="#000000", pattern=r"^#[0-9A-Fa-f]{6}$")
    caption_background_opacity: int = Field(default=50, ge=0, le=100)
    caption_position: Literal["top", "middle", "bottom"] = "bottom"


class RenderRequest(SubtitleStyle):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    title: str = Field(default="", max_length=90)
    format: Literal["vertical_9_16", "landscape_16_9"] = "vertical_9_16"
    layout: Literal["crop", "blur"] = "blur"
    crop_focus: Literal["left", "center", "right"] = "center"

    @field_validator("end")
    @classmethod
    def sensible_end(cls, value: float) -> float:
        return round(value, 3)
