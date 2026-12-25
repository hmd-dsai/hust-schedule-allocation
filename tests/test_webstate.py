from dataclasses import replace

from schedule_alloc.models import MORNING, BlockedSlot, CourseRequest, Preferences
from schedule_alloc.webstate import CoursePick, UIState, decode, encode, from_json, to_json


def _state():
    return UIState(
        semester="20262",
        courses=[CoursePick("MI1131E"), CoursePick("SSH1121", False, ["176700"])],
        min_credits=10, max_credits=18,
        blocked=[(3, 780, 1020)],
        chosen=["176700", "168001"],
    )


def test_round_trip():
    s = _state()
    assert decode(encode(s)) == s


def test_token_is_url_safe_and_short():
    token = encode(_state())
    assert all(c.isalnum() or c in "-_" for c in token)
    assert len(token) < 300


def test_bad_tokens_give_none():
    for token in ("", "not-base64!!", encode(_state())[:-5], "aGVsbG8"):
        assert decode(token) is None


def test_lenient_about_bad_fields():
    # early_level and target_count: links made when the app had preferences
    s = UIState.from_dict({"semester": "20262", "early_level": 3, "target_count": 5, "bogus": 1,
                           "courses": [{"course_id": "MI1131E"}], "max_credits": 18})
    assert s == UIState(semester="20262", courses=[CoursePick("MI1131E")], max_credits=18)


def test_to_core_types():
    s = _state()
    assert s.constraints().blocked == (BlockedSlot(3, 780, 1020),)
    assert s.requests()[1] == CourseRequest("SSH1121", False, ("176700",))


def test_default_choices_are_the_default_preferences():
    assert UIState().preferences() == Preferences()
    assert UIState().to_dict() == {"v": 1}  # nothing in the link


def test_choices_round_trip():
    s = replace(_state(), days="spread", session="afternoon", early=None, late=1050, lunch=False,
                idle=False, long_block=True, pe=False, free_days=[7, 8])
    assert decode(encode(s)) == s


def test_bad_choices_fall_back_to_defaults():
    s = UIState.from_dict({"days": "most", "session": 3, "early": 506, "late": "950", "lunch": "yes",
                           "pe": 0, "free_days": [7, 7, 1, "2", 3]})
    assert s == replace(UIState(), free_days=[3, 7])
    assert UIState.from_dict({"free_days": 5}).free_days == []


def test_choices_to_preferences():
    p = replace(UIState(), days="spread", session="morning", early=None, late=1050,
                lunch=False, long_block=True, free_days=[7]).preferences()
    assert (p.unique_day_weight, p.gap_day_weight) == (0, 0)
    assert p.full_day_weight > 0 and p.busiest_day_weight > 0
    assert p.session == MORNING and p.early_morning_weight == 0
    assert (p.late_afternoon_threshold, p.late_afternoon_weight) == (1050, Preferences().late_afternoon_weight)
    assert p.lunch_weight == 0 and p.idle_weight > 0 and p.long_session_weight > 0 and p.pe_weight > 0
    assert p.free_days == (7,)
    anything = replace(UIState(), days="any", session="any").preferences()
    assert (anything.unique_day_weight, anything.full_day_weight, anything.session) == (0, 0, "")


def test_file_round_trip():
    s = _state()
    text = to_json(s)
    assert "\n" in text and from_json(text) == s and from_json(text.encode()) == s


def test_bad_files_give_none():
    for text in ("", "not json", "[1, 2]", b"\xff\xfe"):
        assert from_json(text) is None
