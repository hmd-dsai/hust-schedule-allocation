from schedule_alloc.models import BlockedSlot, CourseRequest
from schedule_alloc.webstate import CoursePick, UIState, decode, encode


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
