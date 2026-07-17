import shutil
import subprocess

import pytest

from app.media import (
    ass_color,
    binaries_ready,
    build_ass_file,
    caption_groups,
    choose_segments,
    output_dimensions,
    render_video,
    video_filters,
)


def test_segments_use_nearby_silences_and_cover_duration():
    segments = choose_segments(180, [48, 101, 152])
    assert segments == [(0.0, 48), (48, 101), (101, 152), (152, 180)]
    assert segments[0][0] == 0
    assert segments[-1][1] == 180


def test_tiny_tail_is_merged():
    segments = choose_segments(110, [52, 103])
    assert segments[-1][1] == 110
    assert segments[-1][1] - segments[-1][0] >= 15


def test_ass_file_contains_title_and_caption_events(tmp_path):
    path = tmp_path / "captions.ass"
    build_ass_file(path, "A title", "one two three four five six seven", 7, 60)
    content = path.read_text()
    assert "Style: Caption" in content
    assert "A title" in content
    assert len(caption_groups("one two three four five six seven")) == 2


def test_ass_color_converts_web_rgb_and_opacity():
    assert ass_color("#12AbEF") == "&H00EFAB12"
    assert ass_color("#112233", 60) == "&H66332211"
    assert ass_color("#000000", 0) == "&HFF000000"


def test_custom_ass_caption_style(tmp_path):
    path = tmp_path / "custom.ass"
    build_ass_file(
        path,
        "Title",
        "caption example",
        3,
        caption_size=78,
        caption_font="Impact",
        caption_color="#FFD700",
        caption_bold=False,
        caption_outline_color="#050505",
        caption_outline_width=7,
        caption_background="none",
    )
    caption_style = next(
        line for line in path.read_text().splitlines() if line.startswith("Style: Caption")
    )
    assert caption_style.startswith("Style: Caption,Impact,78,&H0000D7FF")
    assert ",&H00050505,&HFF000000,0," in caption_style
    assert ",1,7,0,2," in caption_style


def test_boxed_ass_caption_uses_background_color(tmp_path):
    path = tmp_path / "boxed.ass"
    build_ass_file(
        path,
        "Title",
        "caption example",
        3,
        caption_font="Helvetica",
        caption_background="box",
        caption_background_color="#112233",
        caption_background_opacity=60,
    )
    caption_style = next(
        line for line in path.read_text().splitlines() if line.startswith("Style: Caption")
    )
    assert ",&H66332211,&H66332211," in caption_style
    assert ",3,8,0,2," in caption_style


def test_landscape_ass_file_scales_playfield_and_fonts(tmp_path):
    path = tmp_path / "captions.ass"
    build_ass_file(path, "Landscape", "one two three", 3, 64, 1920, 1080)
    content = path.read_text()
    assert "PlayResX: 1920" in content
    assert "PlayResY: 1080" in content
    assert "Style: Caption,Arial,36" in content


@pytest.mark.parametrize(
    ("position", "style_tail"),
    [
        ("top", ",8,90,90,320,1"),
        ("middle", ",5,90,90,0,1"),
        ("bottom", ",2,90,90,190,1"),
    ],
)
def test_ass_caption_positions(tmp_path, position, style_tail):
    path = tmp_path / f"{position}.ass"
    build_ass_file(path, "Title", "caption example", 3, 64, 1080, 1920, position)
    caption_style = next(
        line for line in path.read_text().splitlines() if line.startswith("Style: Caption")
    )
    assert caption_style.endswith(style_tail)


def test_render_presets_and_filter_layouts(tmp_path):
    subtitles = tmp_path / "captions.ass"
    assert output_dimensions("vertical_9_16") == (1080, 1920)
    assert output_dimensions("landscape_16_9") == (1920, 1080)

    blurred = video_filters("vertical_9_16", "blur", "center", subtitles)
    assert "scale=1080:1920" in blurred
    assert "boxblur=24:12" in blurred

    left_crop = video_filters("vertical_9_16", "crop", "left", subtitles)
    center_crop = video_filters("landscape_16_9", "crop", "center", subtitles)
    right_crop = video_filters("vertical_9_16", "crop", "right", subtitles)
    assert "crop=1080:1920:0:(ih-oh)/2" in left_crop
    assert "crop=1920:1080:(iw-ow)/2:(ih-oh)/2" in center_crop
    assert "crop=1080:1920:iw-ow:(ih-oh)/2" in right_crop


@pytest.mark.skipif(not binaries_ready(), reason="FFmpeg Full is not installed")
@pytest.mark.parametrize(
    ("output_format", "layout", "expected_dimensions", "caption_style"),
    [
        ("vertical_9_16", "blur", "1080,1920", {}),
        (
            "vertical_9_16",
            "crop",
            "1080,1920",
            {
                "caption_size": 78,
                "caption_font": "Impact",
                "caption_color": "#FFD700",
                "caption_outline_width": 7,
                "caption_background": "none",
            },
        ),
        (
            "landscape_16_9",
            "blur",
            "1920,1080",
            {
                "caption_size": 58,
                "caption_font": "Helvetica",
                "caption_background": "box",
                "caption_background_opacity": 62,
            },
        ),
        (
            "landscape_16_9",
            "crop",
            "1920,1080",
            {
                "caption_font": "Georgia",
                "caption_color": "#55FF88",
                "caption_bold": False,
                "caption_outline_color": "#112233",
                "caption_background": "shadow",
                "caption_background_opacity": 80,
            },
        ),
    ],
)
def test_real_render_dimensions(
    tmp_path, output_format, layout, expected_dimensions, caption_style
):
    source = tmp_path / "source.mp4"
    subtitles = tmp_path / "captions.ass"
    output = tmp_path / f"{output_format}.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=blue:s=320x180:d=0.25",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source),
        ],
        check=True,
        capture_output=True,
    )
    width, height = output_dimensions(output_format)
    build_ass_file(
        subtitles,
        "Test",
        "short caption",
        0.25,
        output_width=width,
        output_height=height,
        **caption_style,
    )
    render_video(source.as_posix(), output, 0, 0.25, subtitles, output_format, layout, "right")
    result = subprocess.run(
        [
            shutil.which("ffprobe") or "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height", "-of", "csv=p=0", str(output),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == expected_dimensions
