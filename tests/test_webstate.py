from schedule_alloc.models import BlockedSlot, CourseRequest
from schedule_alloc.webstate import CoursePick, UIState, decode, encode


def _state():
    return UIState(
        semester="20262",
        courses=[CoursePick("MI1131E"), CoursePick("SSH1121", False, ["176700"])],
        min_credits=10, max_credits=18,
        blocked=[(3, 780, 1020)],
        early_level=3, gap_level=0, target_count=5, diversity_ratio=0.5,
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
    s = UIState.from_dict({"semester": "20262", "early_level": 9, "bogus": 1,
                           "courses": [{"course_id": "MI1131E"}]})
    assert s.early_level == 2 and s.courses == [CoursePick("MI1131E")]


def test_levels_scale_default_weights():
    p = _state().preferences()
    assert p.early_morning_weight == 200   # "Nhiều" = 2 x 100
    assert p.gap_day_weight == 0           # "Không" switches it off
    assert p.unique_day_weight == 300      # "Vừa" = default


def test_custom_weights_override_levels():
    s = _state()
    s.custom_weights = {"early_morning_weight": 7, "late_afternoon_weight": 8,
                        "unique_day_weight": 9, "gap_day_weight": 10}
    assert s.preferences().early_morning_weight == 7


def test_to_core_types():
    s = _state()
    assert s.constraints().blocked == (BlockedSlot(3, 780, 1020),)
    assert s.requests()[1] == CourseRequest("SSH1121", False, ("176700",))
    assert s.solver_settings(10).max_time_per_round == 10
