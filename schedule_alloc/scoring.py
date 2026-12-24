"""Penalty scoring for a feasible schedule. Lower is better.

The penalty is computed week by week from the meetings that actually happen
that week, then summed over the semester. So two classes sharing a slot on
alternating weeks (LT on even weeks, BT on odd) count as one meeting a week,
not two, and a course that only runs for part of the semester weighs less.

This is the reference the solver's objective is tested against
(tests/test_solver.py): every rule here has its twin in
solver.add_penalty_objective.
"""
from __future__ import annotations

from .models import AFTERNOON, MORNING, NOON, SAME, Interval, Preferences, Section, is_pe


def _minutes(meetings) -> int:
    return sum(iv.day_end - iv.day_start for iv in meetings)


LUNCH_START = 705  # 11:45, when HUST's morning ends; lunch lasts prefs.lunch_minutes


def idle_window(start: int, hours: int, prefs: Preferences) -> int:
    """Where the `hours`-hour wait before a class starting at `start` begins.
    Time in the lunch hour isn't idle, so a wait across it reaches back further."""
    lunch_end = LUNCH_START + prefs.lunch_minutes
    begin = start - 60 * hours
    if start > LUNCH_START and begin < lunch_end:
        begin -= min(start, lunch_end) - LUNCH_START
    return begin


def idle_hours(meetings: list[Interval], prefs: Preferences) -> int:
    """Full hours without class before each class of the day, up to
    idle_hours_cap per wait, counted per start time. The first class of the
    day has nothing before it: its idle_hours_cap are taken off."""
    if not meetings:
        return 0
    hours = 0
    for start in {iv.day_start for iv in meetings}:
        for k in range(1, prefs.idle_hours_cap + 1):
            begin = idle_window(start, k, prefs)
            if not any(begin < iv.day_end <= start for iv in meetings):
                hours += 1
    return hours - prefs.idle_hours_cap


def day_penalty(meetings: list[Interval], prefs: Preferences) -> int:
    """The rules about the shape of one day, given its meetings. The busiest
    day of the week and PE classes are counted by week_penalty."""
    score = 0
    am = [iv for iv in meetings if iv.day_start < NOON]
    pm = [iv for iv in meetings if iv.day_start >= NOON]

    if am and pm:
        score += prefs.full_day_weight
        if min(iv.day_start for iv in pm) - max(iv.day_end for iv in am) < prefs.lunch_minutes:
            score += prefs.lunch_weight
    score += prefs.idle_weight * idle_hours(meetings, prefs)
    for part in (am, pm):
        score += prefs.long_session_weight * max(0, _minutes(part) - prefs.long_session_minutes)
    if meetings and meetings[0].dotw in prefs.free_days:
        score += prefs.free_day_weight
    return score


def week_penalty(meetings: list[Interval], prefs: Preferences, pe: list[Interval] = ()) -> int:
    """Penalty of one week, given every meeting that happens in it, and which
    of them are PE classes."""
    score = 0
    by_day: dict[int, list[Interval]] = {}
    for iv in meetings:
        by_day.setdefault(iv.dotw, []).append(iv)
        if iv.day_start < prefs.early_morning_threshold:
            score += prefs.early_morning_weight
        if iv.day_end > prefs.late_afternoon_threshold:
            score += prefs.late_afternoon_weight
        if prefs.session == MORNING and iv.day_start >= NOON or prefs.session == AFTERNOON and iv.day_start < NOON:
            score += prefs.session_weight * (iv.day_end - iv.day_start)

    score += len(by_day) * prefs.unique_day_weight

    # Each empty weekday between two campus days costs gap_day_weight
    # (Mon + Thu -> Tue, Wed empty -> 2 x weight).
    ordered = sorted(by_day)
    for a, b in zip(ordered, ordered[1:]):
        score += (b - a - 1) * prefs.gap_day_weight

    for day in by_day.values():
        score += day_penalty(day, prefs)
    if by_day:
        score += prefs.busiest_day_weight * max(_minutes(day) for day in by_day.values())

    # Sessions (day, morning or not) with a PE class, beyond the first.
    halves = {(iv.dotw, iv.day_start < NOON) for iv in pe}
    score += prefs.pe_weight * max(0, len(halves) - 1)
    return score


def penalty(class_ids, sections_by_id: dict[str, Section], prefs: Preferences,
            course_of: dict[str, str] | None = None) -> int:
    """Total over all weeks. Meetings with no week list (malformed 'Tuần') are
    not counted - they're already flagged when the timetable is parsed.
    `course_of` (class ID -> course ID) tells which classes are PE."""
    course_of = course_of or {}
    by_week: dict[int, list[Interval]] = {}
    pe_by_week: dict[int, list[Interval]] = {}
    am = pm = 0
    for class_id in class_ids:
        pe = is_pe(course_of.get(class_id, ""))
        for iv in sections_by_id[class_id].intervals:
            for w in iv.weeks:
                by_week.setdefault(w, []).append(iv)
                if pe:
                    pe_by_week.setdefault(w, []).append(iv)
            if iv.day_start < NOON:
                am += (iv.day_end - iv.day_start) * len(iv.weeks)
            else:
                pm += (iv.day_end - iv.day_start) * len(iv.weeks)
    score = sum(week_penalty(meetings, prefs, pe_by_week.get(w, [])) for w, meetings in by_week.items())
    if prefs.session == SAME:
        score += prefs.session_weight * min(am, pm)
    return score
