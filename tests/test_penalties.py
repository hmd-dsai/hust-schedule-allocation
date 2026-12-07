"""Unit tests for scoring. The 20261 golden schedules never trigger the gap-day
penalty (every top schedule uses consecutive days), so it's covered here."""
import penalties

CFG = {
    "early_morning_threshold": 505,
    "early_morning_weight": 100,
    "late_afternoon_threshold": 950,
    "late_afternoon_weight": 50,
    "unique_day_weight": 300,
    "gap_day_weight": 50,
}


def _iv(dotw, start, end):
    return {"dotw": dotw, "dayStart": start, "dayEnd": end}


def _score(*intervals_per_class):
    lookup = {str(i): {"intervals": ivs} for i, ivs in enumerate(intervals_per_class)}
    return penalties.calculate_score({"classes": list(lookup)}, lookup, CFG)


def test_single_midday_class():
    assert _score([_iv(2, 600, 700)]) == 300  # one day, no time penalties


def test_early_and_late_per_interval():
    # starts 06:45 (< 08:25) and ends 17:30 (> 15:50) -> both penalties
    assert _score([_iv(2, 405, 1050)]) == 300 + 100 + 50


def test_threshold_boundaries_are_strict():
    assert _score([_iv(2, 505, 950)]) == 300


def test_consecutive_days_no_gap():
    assert _score([_iv(2, 600, 700)], [_iv(3, 600, 700)]) == 2 * 300


def test_gap_penalty_scales_with_gap_size():
    # Mon(2) and Thu(5): gap of 3 -> 3 * 50
    assert _score([_iv(2, 600, 700)], [_iv(5, 600, 700)]) == 2 * 300 + 3 * 50


def test_same_day_counted_once():
    assert _score([_iv(4, 600, 700)], [_iv(4, 800, 900)]) == 300
