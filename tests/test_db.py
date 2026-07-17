from app.db import Database


def test_project_lifecycle_and_usage(tmp_path):
    database = Database(tmp_path / "test.db")
    database.create_project("abc", "Episode", "upload", "episode.mp4")
    database.update_project("abc", status="transcribing", progress=45, duration=120)
    project = database.get_project("abc")
    assert project["status"] == "transcribing"
    assert project["progress"] == 45

    database.add_usage("abc", "transcription", "test-model", 0.42, audio_minutes=120)
    database.add_usage("abc", "ranking", "rank-model", 0.08, input_tokens=1000)
    assert database.monthly_spend() == 0.5


def test_clips_round_trip_render_settings(tmp_path):
    database = Database(tmp_path / "test.db")
    database.create_project("abc", "Episode", "upload")
    database.replace_clips(
        "abc",
        [
            {
                "candidate_id": 2,
                "start": 10,
                "end": 50,
                "title": "A useful moment",
                "transcript": "Useful words.",
                "score": 91,
                "reason": "Standalone insight",
                "hook": "Useful words",
            }
        ],
    )
    clip = database.get_clips("abc")[0]
    render_settings = {
        "caption_size": 72,
        "format": "landscape_16_9",
        "layout": "crop",
        "crop_focus": "right",
        "caption_position": "middle",
    }
    database.update_clip(clip["id"], render_settings=render_settings)
    assert database.get_clip(clip["id"])["render_settings"] == render_settings


def test_apply_style_to_all_preserves_other_render_settings(tmp_path):
    database = Database(tmp_path / "test.db")
    database.create_project("abc", "Episode", "upload")
    database.replace_clips(
        "abc",
        [
            {
                "candidate_id": candidate_id,
                "start": 10,
                "end": 50,
                "title": f"Clip {candidate_id}",
                "transcript": "Useful words.",
                "score": 90 - candidate_id,
                "reason": "Standalone insight",
            }
            for candidate_id in (1, 2)
        ],
    )
    first, second = database.get_clips("abc")
    database.update_clip(
        first["id"],
        output_key="projects/abc/outputs/old.mp4",
        status="rendered",
        render_settings={"format": "landscape_16_9", "caption_font": "Arial"},
    )
    database.update_clip(
        second["id"],
        render_settings={"format": "vertical_9_16", "caption_font": "Arial"},
    )

    updated = database.merge_project_clip_render_settings(
        "abc", {"caption_font": "Impact", "caption_color": "#FFD700"}
    )

    assert updated == 2
    changed_first = database.get_clip(first["id"])
    changed_second = database.get_clip(second["id"])
    assert changed_first["render_settings"]["format"] == "landscape_16_9"
    assert changed_second["render_settings"]["format"] == "vertical_9_16"
    assert changed_first["render_settings"]["caption_font"] == "Impact"
    assert changed_first["status"] == "needs_render"
    assert changed_second["status"] == "candidate"
