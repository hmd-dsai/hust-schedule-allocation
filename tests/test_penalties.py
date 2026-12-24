"""Unit tests for scoring. The 20261 golden schedules never trigger the gap-day
penalty (every top schedule uses consecutive days), so it's covered here."""
from dataclasses import replace

from schedule_alloc.models import AFTERNOON, MORNING, SAME, Interval, Preferences, Section
from schedule_alloc.scoring import penalty

# Only the rules about times and days: 505/100, 950/50, day 300, gap 50.
PREFS = Preferences(lunch_weight=0, idle_weight=0, pe_weight=0)
# No rule at all, to test the others one by one.
NONE = Preferences(early_morning_weight=0, late_afternoon_weight=0, unique_day_weight=0, gap_day_weight=0,
                   session_weight=0, lunch_weight=0, idle_weight=0, pe_weight=0, free_day_weight=0)


def _iv(dotw, start, end):
    return Interval(dotw=dotw, day_start=start, day_end=end, room="", weeks=(1,))


def _score(*intervals_per_class):
    sections = {
        str(i): Section(class_id=str(i), type="LT+BT", attached_class_id=None, intervals=tuple(ivs))
        for i, ivs in enumerate(intervals_per_class)
    }
    return penalty(list(sections), sections, PREFS)


def test_single_midday_class():
    assert _score([_iv(2, 600, 700)]) == 300  # one day, no time penalties


def test_early_and_late_per_interval():
    # starts 06:45 (< 08:25) and ends 17:30 (> 15:50) -> both penalties
    assert _score([_iv(2, 405, 1050)]) == 300 + 100 + 50


def test_threshold_boundaries_are_strict():
    assert _score([_iv(2, 505, 950)]) == 300


def test_consecutive_days_no_gap():
    assert _score([_iv(2, 600, 700)], [_iv(3, 600, 700)]) == 2 * 300


def test_gap_penalty_counts_empty_days():
    # Mon(2) and Thu(5): Tue + Wed empty -> 2 * 50
    assert _score([_iv(2, 600, 700)], [_iv(5, 600, 700)]) == 2 * 300 + 2 * 50


def test_one_empty_day():
    # Mon, Wed, Fri: Tue and Thu empty -> 2 * 50
    assert _score([_iv(2, 600, 700)], [_iv(4, 600, 700)], [_iv(6, 600, 700)]) == 3 * 300 + 2 * 50


def test_same_day_counted_once():
    assert _score([_iv(4, 600, 700)], [_iv(4, 800, 900)]) == 300


def _sections(*intervals):
    return {str(i): Section(str(i), "LT+BT", None, (iv,)) for i, iv in enumerate(intervals)}


def test_alternating_weeks_count_once_per_week():
    # LT on even weeks, BT on odd weeks, same late Thursday slot (ends 17:30).
    secs = _sections(
        Interval(5, 905, 1050, "", (22, 24, 26)),
        Interval(5, 905, 1050, "", (23, 25, 27)),
    )
    # each of the 6 weeks: one campus day (300) + one late meeting (50)
    assert penalty(list(secs), secs, PREFS) == 6 * (300 + 50)


def test_partial_semester_course_weighs_less():
    full = _sections(Interval(2, 600, 700, "", tuple(range(1, 11))))
    half = _sections(Interval(2, 600, 700, "", tuple(range(1, 6))))
    assert penalty(list(half), half, PREFS) * 2 == penalty(list(full), full, PREFS)


def test_days_counted_per_week():
    # Mon every week, Wed only in week 1 -> week 1: 2 days + 1 gap; week 2: 1 day
    secs = _sections(Interval(2, 600, 700, "", (1, 2)), Interval(4, 600, 700, "", (1,)))
    assert penalty(list(secs), secs, PREFS) == (2 * 300 + 50) + 300


def _only(prefs, *intervals_per_class, course_of=None):
    sections = {
        str(i): Section(class_id=str(i), type="LT+BT", attached_class_id=None, intervals=tuple(ivs))
        for i, ivs in enumerate(intervals_per_class)
    }
    return penalty(list(sections), sections, prefs, course_of)


MORNING_CLASS, AFTERNOON_CLASS = _iv(2, 560, 705), _iv(2, 750, 895)  # 09:20-11:45, 12:30-14:55


def test_default_preferences():
    assert Preferences() == replace(PREFS, lunch_weight=150, idle_weight=60, pe_weight=150)


def test_short_lunch():
    prefs = replace(NONE, lunch_weight=150)
    assert _only(prefs, [MORNING_CLASS], [AFTERNOON_CLASS]) == 150  # 45 min
    assert _only(prefs, [MORNING_CLASS], [_iv(2, 765, 895)]) == 0  # 11:45 -> 12:45: an hour
    assert _only(prefs, [MORNING_CLASS], [_iv(3, 750, 895)]) == 0  # another day


def test_idle_hours_less_an_hour_for_lunch():
    prefs = replace(NONE, idle_weight=1)
    early = _iv(2, 405, 550)  # 06:45-09:10
    assert _only(prefs, [early], [_iv(2, 560, 705)]) == 0  # 10 min break
    assert _only(prefs, [early], [_iv(2, 615, 705)]) == 1  # 09:10 -> 10:15: one full hour
    assert _only(prefs, [early], [AFTERNOON_CLASS]) == 2  # 09:10 -> 12:30: 200 min, less 11:45-12:30
    assert _only(prefs, [MORNING_CLASS], [AFTERNOON_CLASS]) == 0  # 45 min lunch
    assert _only(prefs, [MORNING_CLASS], [_iv(2, 850, 895)]) == 1  # 11:45 -> 14:10: 145 min, less the lunch hour
    assert _only(prefs, [_iv(2, 405, 465)], [_iv(2, 1005, 1050)]) == 4  # 07:45 -> 16:45: at most 4
    assert _only(prefs, [early], [_iv(3, 750, 895)]) == 0  # another day
    # Counted per wait: 09:10 -> 10:15 and 11:45 -> 14:10.
    assert _only(prefs, [early], [_iv(2, 615, 705)], [_iv(2, 850, 895)]) == 2


def test_full_days_and_busiest_day():
    prefs = replace(NONE, full_day_weight=100, busiest_day_weight=1)
    assert _only(prefs, [MORNING_CLASS], [AFTERNOON_CLASS]) == 100 + 2 * 145
    assert _only(prefs, [MORNING_CLASS], [_iv(3, 750, 895)]) == 145


def test_session():
    morning = replace(NONE, session=MORNING, session_weight=3)
    afternoon = replace(morning, session=AFTERNOON)
    same = replace(morning, session=SAME)
    assert _only(morning, [MORNING_CLASS], [AFTERNOON_CLASS]) == 3 * 145
    assert _only(afternoon, [MORNING_CLASS], [_iv(3, 750, 1050)]) == 3 * 145
    # Over the semester: 145 min of mornings, 145 + 300 of afternoons.
    assert _only(same, [MORNING_CLASS], [AFTERNOON_CLASS], [_iv(3, 750, 1050)]) == 3 * 145


def test_long_session():
    prefs = replace(NONE, long_session_weight=2)
    assert _only(prefs, [_iv(2, 405, 550)], [_iv(2, 560, 705)]) == 2 * (145 + 145 - 240)
    assert _only(prefs, [_iv(2, 405, 550)], [AFTERNOON_CLASS]) == 0


def test_pe_in_one_session():
    prefs = replace(NONE, pe_weight=150)
    pe = {"0": "PE1015", "1": "PE2101", "2": "MI1111"}
    one, two = _iv(2, 810, 870), _iv(2, 890, 950)  # 13:30, 14:50
    assert _only(prefs, [one], [two], [_iv(3, 810, 870)], course_of=pe) == 0  # MI1111 isn't PE
    assert _only(prefs, [one], [_iv(3, 810, 870)], [two], course_of=pe) == 150
    assert _only(prefs, [_iv(2, 405, 465)], [two], course_of=pe) == 150  # morning and afternoon
    assert _only(prefs, [_iv(2, 405, 465)], [two]) == 0  # not known as PE


def test_free_days():
    prefs = replace(NONE, free_days=(7,), free_day_weight=400)
    assert _only(prefs, [_iv(7, 405, 465)], [_iv(7, 600, 700)]) == 400
    assert _only(prefs, [_iv(6, 405, 465)]) == 0
