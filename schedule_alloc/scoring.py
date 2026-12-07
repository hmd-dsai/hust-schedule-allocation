"""Penalty scoring for a feasible schedule. Lower is better."""
from __future__ import annotations

from .models import Preferences, Section


def penalty(class_ids, sections_by_id: dict[str, Section], prefs: Preferences) -> int:
    score = 0
    active_days = set()

    for class_id in class_ids:
        for interval in sections_by_id[class_id].intervals:
            active_days.add(interval.dotw)
            if interval.day_start < prefs.early_morning_threshold:
                score += prefs.early_morning_weight
            if interval.day_end > prefs.late_afternoon_threshold:
                score += prefs.late_afternoon_weight

    score += len(active_days) * prefs.unique_day_weight

    # Each empty weekday between two campus days costs gap_day_weight
    # (Mon + Thu -> Tue, Wed empty -> 2 x weight).
    days = sorted(active_days)
    for a, b in zip(days, days[1:]):
        score += (b - a - 1) * prefs.gap_day_weight

    return score
