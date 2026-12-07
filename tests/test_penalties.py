"""Unit tests for scoring. The 20261 golden schedules never trigger the gap-day
penalty (every top schedule uses consecutive days), so it's covered here."""
from schedule_alloc.models import Interval, Preferences, Section
from schedule_alloc.scoring import penalty

PREFS = Preferences()  # defaults: 505/100, 950/50, day 300, gap 50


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
