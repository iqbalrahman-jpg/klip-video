from app.candidates import local_score, select_for_ai


def segment(index: int, text: str = "A useful standalone idea with a clear ending."):
    return {"start": index * 50.0, "end": (index + 1) * 50.0, "transcript": text}


def test_hook_language_scores_above_filler():
    strong = segment(0, "Why the biggest mistake is actually the habit nobody questions!")
    weak = segment(0, "Um uh hmm eee")
    assert local_score(strong) > local_score(weak)


def test_selection_keeps_limit_and_timeline_coverage():
    segments = [segment(index) for index in range(60)]
    selected = select_for_ai(segments, limit=25)
    assert len(selected) == 25
    ids = {item["candidate_id"] for item in selected}
    assert min(ids) == 0
    assert max(ids) == 59
    assert len(ids) == len(selected)


def test_short_list_keeps_every_segment():
    selected = select_for_ai([segment(0), segment(1)], limit=25)
    assert [item["candidate_id"] for item in selected] == [0, 1]
