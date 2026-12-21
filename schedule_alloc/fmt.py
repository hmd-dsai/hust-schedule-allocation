"""Short text for times, weeks and meetings."""
from __future__ import annotations


def mins_to_time(mins: int) -> str:
    return f"{mins // 60:02d}:{mins % 60:02d}"


def format_weeks(weeks) -> str:
    """(22, 25, 26, 27, 30) -> '22,25-27,30'."""
    weeks = sorted(set(weeks))
    parts, i = [], 0
    while i < len(weeks):
        j = i
        while j + 1 < len(weeks) and weeks[j + 1] == weeks[j] + 1:
            j += 1
        parts.append(str(weeks[i]) if i == j else f"{weeks[i]}-{weeks[j]}")
        i = j + 1
    return ",".join(parts)


def format_day(dotw: int) -> str:
    return "CN" if dotw == 8 else f"T{dotw}"


def format_slot(dotw: int, start: int, end: int) -> str:
    return f"{format_day(dotw)} {mins_to_time(start)}-{mins_to_time(end)}"


def weekly_meetings(intervals) -> list[tuple[int, int, int, str, tuple[int, ...]]]:
    """(dotw, start, end, room, weeks) per weekly meeting, by day and time. Rows
    for the same meeting in different weeks are merged."""
    weeks: dict[tuple[int, int, int, str], set[int]] = {}
    for iv in intervals:
        weeks.setdefault((iv.dotw, iv.day_start, iv.day_end, iv.room), set()).update(iv.weeks)
    return [(*key, tuple(sorted(w))) for key, w in sorted(weeks.items())]


def describe_meetings(intervals) -> str:
    """'T3 08:25-10:05 C7-223; T5 ...' (one entry per weekly meeting)."""
    return "; ".join(f"{format_slot(d, a, b)} {room}" for d, a, b, room, _ in weekly_meetings(intervals))
