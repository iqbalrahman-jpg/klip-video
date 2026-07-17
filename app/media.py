from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Sequence, Tuple


class MediaError(RuntimeError):
    pass


RENDER_FORMATS: Dict[str, Tuple[int, int]] = {
    "vertical_9_16": (1080, 1920),
    "landscape_16_9": (1920, 1080),
}

CAPTION_FONTS = {"Arial", "Helvetica", "Impact", "Georgia", "Courier New", "Avenir Next"}


def binaries_ready() -> bool:
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        return False
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, check=False
    )
    return " subtitles " in result.stdout


def _run(command: Sequence[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(command, check=True, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise MediaError(
            "FFmpeg Full is not installed. Run `brew install ffmpeg-full` first."
        ) from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "FFmpeg failed").strip()[-2000:]
        raise MediaError(detail) from exc


def probe_duration(source: str) -> float:
    result = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            source,
        ]
    )
    try:
        return float(result.stdout.strip())
    except ValueError as exc:
        raise MediaError("Could not determine the video duration") from exc


def extract_audio(source: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            source,
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-b:a",
            "48k",
            str(destination),
        ]
    )


def detect_silence_ends(audio: Path) -> List[float]:
    command = [
        "ffmpeg",
        "-hide_banner",
        "-i",
        str(audio),
        "-af",
        "silencedetect=noise=-35dB:d=0.45",
        "-f",
        "null",
        "-",
    ]
    try:
        result = subprocess.run(command, check=False, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise MediaError(
            "FFmpeg Full is not installed. Run `brew install ffmpeg-full` first."
        ) from exc
    return [float(value) for value in re.findall(r"silence_end:\s*([0-9.]+)", result.stderr)]


def choose_segments(
    duration: float,
    silence_ends: Sequence[float],
    target: float = 52,
    minimum: float = 28,
    maximum: float = 72,
) -> List[Tuple[float, float]]:
    if duration <= maximum:
        return [(0.0, round(duration, 3))]
    boundaries = [0.0]
    start = 0.0
    pauses = sorted(value for value in silence_ends if 0 < value < duration)
    while duration - start > maximum:
        choices = [value for value in pauses if start + minimum <= value <= start + maximum]
        end = (
            min(choices, key=lambda value: abs(value - (start + target)))
            if choices
            else start + target
        )
        boundaries.append(round(end, 3))
        start = end
    boundaries.append(round(duration, 3))
    if len(boundaries) > 2 and boundaries[-1] - boundaries[-2] < 15:
        boundaries.pop(-2)
    return [(boundaries[index], boundaries[index + 1]) for index in range(len(boundaries) - 1)]


def extract_audio_chunk(audio: Path, start: float, end: float, destination: Path) -> None:
    _run(
        [
            "ffmpeg",
            "-y",
            "-ss",
            f"{start:.3f}",
            "-to",
            f"{end:.3f}",
            "-i",
            str(audio),
            "-ac",
            "1",
            "-ar",
            "16000",
            "-b:a",
            "48k",
            str(destination),
        ]
    )


def _ass_time(seconds: float) -> str:
    seconds = max(0, seconds)
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    remaining = seconds % 60
    return f"{hours}:{minutes:02d}:{remaining:05.2f}"


def _ass_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", " ")


def ass_color(value: str, opacity: int = 100) -> str:
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
        raise MediaError(f"Invalid caption color: {value}")
    if opacity < 0 or opacity > 100:
        raise MediaError("Caption color opacity must be between 0 and 100")
    red, green, blue = value[1:3], value[3:5], value[5:7]
    alpha = round(255 * (1 - opacity / 100))
    return f"&H{alpha:02X}{blue.upper()}{green.upper()}{red.upper()}"


def caption_groups(transcript: str, max_words: int = 6) -> List[str]:
    words = transcript.split()
    if not words:
        return []
    groups = []
    for index in range(0, len(words), max_words):
        groups.append(" ".join(words[index : index + max_words]))
    return groups


def build_ass_file(
    destination: Path,
    title: str,
    transcript: str,
    duration: float,
    caption_size: int = 64,
    output_width: int = 1080,
    output_height: int = 1920,
    caption_position: str = "bottom",
    caption_font: str = "Arial",
    caption_color: str = "#FFFFFF",
    caption_bold: bool = True,
    caption_outline_color: str = "#101010",
    caption_outline_width: int = 5,
    caption_background: str = "shadow",
    caption_background_color: str = "#000000",
    caption_background_opacity: int = 50,
) -> None:
    if caption_font not in CAPTION_FONTS:
        raise MediaError(f"Unsupported caption font: {caption_font}")
    if caption_background not in {"none", "shadow", "box"}:
        raise MediaError(f"Unsupported caption background: {caption_background}")
    groups = caption_groups(transcript)
    total_words = max(1, sum(len(group.split()) for group in groups))
    scale = output_height / 1920
    scaled_caption_size = max(20, round(caption_size * scale))
    title_size = max(20, round(58 * scale))
    horizontal_margin = max(36, round(90 * scale))
    caption_positions = {
        "top": (8, max(90, round(320 * scale))),
        "middle": (5, 0),
        "bottom": (2, max(60, round(190 * scale))),
    }
    if caption_position not in caption_positions:
        raise MediaError(f"Unsupported caption position: {caption_position}")
    caption_alignment, caption_margin = caption_positions[caption_position]
    title_margin = max(54, round(170 * scale))
    outline = max(0, round(caption_outline_width * scale))
    primary_colour = ass_color(caption_color)
    outline_colour = ass_color(caption_outline_color)
    background_colour = ass_color(caption_background_color, caption_background_opacity)
    border_style = 1
    shadow = 0
    if caption_background == "shadow":
        shadow = max(1, round(scale))
    elif caption_background == "box":
        border_style = 3
        outline = max(2, round(8 * scale))
        outline_colour = background_colour
    else:
        background_colour = ass_color("#000000", 0)
    bold = -1 if caption_bold else 0
    title_outline = max(2, round(4 * scale))
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {output_width}
PlayResY: {output_height}
WrapStyle: 2

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Caption,{caption_font},{scaled_caption_size},{primary_colour},&H0000D7FF,{outline_colour},{background_colour},{bold},0,0,0,100,100,0,0,{border_style},{outline},{shadow},{caption_alignment},{horizontal_margin},{horizontal_margin},{caption_margin},1
Style: Title,Arial,{title_size},&H00FFFFFF,&H0000D7FF,&H00101010,&H90000000,-1,0,0,0,100,100,0,0,1,{title_outline},1,8,{horizontal_margin},{horizontal_margin},{title_margin},1

[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
    events = []
    if title.strip():
        events.append(
            f"Dialogue: 0,0:00:00.00,{_ass_time(duration)},Title,,0,0,0,,{_ass_escape(title.strip())}"
        )
    cursor = 0.0
    for group in groups:
        share = len(group.split()) / total_words
        end = duration if group == groups[-1] else cursor + duration * share
        events.append(
            f"Dialogue: 1,{_ass_time(cursor)},{_ass_time(end)},Caption,,0,0,0,,{_ass_escape(group)}"
        )
        cursor = end
    destination.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def _filter_path(path: Path) -> str:
    return str(path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def output_dimensions(output_format: str) -> Tuple[int, int]:
    try:
        return RENDER_FORMATS[output_format]
    except KeyError as exc:
        raise MediaError(f"Unsupported output format: {output_format}") from exc


def video_filters(
    output_format: str,
    layout: str,
    crop_focus: str,
    subtitles: Path,
) -> str:
    width, height = output_dimensions(output_format)
    subtitle_filter = _filter_path(subtitles)
    if layout == "blur":
        return (
            "[0:v]split=2[bg][fg];"
            f"[bg]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},boxblur=24:12[blur];"
            f"[fg]scale={width}:{height}:force_original_aspect_ratio=decrease[front];"
            "[blur][front]overlay=(W-w)/2:(H-h)/2,"
            f"subtitles='{subtitle_filter}'[outv]"
        )
    if layout != "crop":
        raise MediaError(f"Unsupported layout: {layout}")
    horizontal_positions = {
        "left": "0",
        "center": "(iw-ow)/2",
        "right": "iw-ow",
    }
    if crop_focus not in horizontal_positions:
        raise MediaError(f"Unsupported crop focus: {crop_focus}")
    x_position = horizontal_positions[crop_focus]
    return (
        f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height}:{x_position}:(ih-oh)/2,"
        f"subtitles='{subtitle_filter}'[outv]"
    )


def render_video(
    source: str,
    destination: Path,
    start: float,
    end: float,
    subtitles: Path,
    output_format: str = "vertical_9_16",
    layout: str = "blur",
    crop_focus: str = "center",
) -> None:
    duration = end - start
    if duration <= 0 or duration > 180:
        raise MediaError("Clip duration must be between 1 and 180 seconds")
    destination.parent.mkdir(parents=True, exist_ok=True)
    filters = video_filters(output_format, layout, crop_focus, subtitles)
    _run(
        [
            "ffmpeg",
            "-y",
            "-ss",
            f"{start:.3f}",
            "-i",
            source,
            "-t",
            f"{duration:.3f}",
            "-filter_complex",
            filters,
            "-map",
            "[outv]",
            "-map",
            "0:a?",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "21",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-movflags",
            "+faststart",
            "-pix_fmt",
            "yuv420p",
            str(destination),
        ]
    )


def render_vertical(
    source: str,
    destination: Path,
    start: float,
    end: float,
    subtitles: Path,
) -> None:
    """Backward-compatible wrapper for the original render behavior."""
    render_video(source, destination, start, end, subtitles)
