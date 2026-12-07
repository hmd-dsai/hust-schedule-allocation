"""Penalty scoring for a feasible schedule. Lower is better.

The penalty is computed week by week from the meetings that actually happen
that week, then summed over the semester. So two classes sharing a slot on
alternating weeks (LT on even weeks, BT on odd) count as one meeting a week,
not two, and a course that only runs for part of the semester weighs less.
"""
from __future__ import annotations

from .models import Interval, Preferences, Section


def week_penalty(meetings: list[Interval], prefs: Preferences) -> int:
    """Penalty of one week, given every meeting that happens in it."""
    score = 0
    days = set()
    for iv in meetings:
        days.add(iv.dotw)
        if iv.day_start < prefs.early_morning_threshold:
            score += prefs.early_morning_weight
        if iv.day_end > prefs.late_afternoon_threshold:
            score += prefs.late_afternoon_weight

    score += len(days) * prefs.unique_day_weight

    # Each empty weekday between two campus days costs gap_day_weight
    # (Mon + Thu -> Tue, Wed empty -> 2 x weight).
    ordered = sorted(days)
    for a, b in zip(ordered, ordered[1:]):
        score += (b - a - 1) * prefs.gap_day_weight
    return score


def penalty(class_ids, sections_by_id: dict[str, Section], prefs: Preferences) -> int:
    """Total over all weeks. Meetings with no week list (malformed 'Tuần') are
    not counted - they're already flagged when the timetable is parsed."""
    by_week: dict[int, list[Interval]] = {}
    for class_id in class_ids:
        for iv in sections_by_id[class_id].intervals:
            for w in iv.weeks:
                by_week.setdefault(w, []).append(iv)
    return sum(week_penalty(meetings, prefs) for meetings in by_week.values())
