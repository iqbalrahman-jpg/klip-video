import pytest
from pydantic import ValidationError

from app.schemas import RenderRequest, SubtitleStyle


def test_render_request_preserves_original_defaults():
    request = RenderRequest(start=2, end=20)
    assert request.format == "vertical_9_16"
    assert request.layout == "blur"
    assert request.crop_focus == "center"
    assert request.caption_position == "bottom"
    assert request.caption_preset == "clean"
    assert request.caption_font == "Arial"
    assert request.caption_size == 64
    assert request.caption_color == "#FFFFFF"
    assert request.caption_bold is True
    assert request.caption_outline_width == 5
    assert request.caption_background == "shadow"
    assert request.caption_background_opacity == 50


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("format", "square"),
        ("layout", "black_bars"),
        ("crop_focus", "automatic"),
        ("caption_position", "lower_third"),
        ("caption_font", "Comic Sans"),
        ("caption_color", "white"),
        ("caption_background", "gradient"),
        ("caption_background_opacity", 101),
    ],
)
def test_render_request_rejects_unknown_options(field, value):
    payload = {"start": 2, "end": 20, field: value}
    with pytest.raises(ValidationError):
        RenderRequest(**payload)


def test_subtitle_style_can_be_used_for_apply_all():
    style = SubtitleStyle(
        caption_preset="custom",
        caption_font="Avenir Next",
        caption_size=72,
        caption_color="#12AbEF",
        caption_bold=False,
        caption_background="box",
        caption_background_opacity=75,
        caption_position="middle",
    )
    assert style.caption_font == "Avenir Next"
    assert style.caption_bold is False
