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


def format_slot(dotw: int, start: int, end: int) -> str:
    return f"T{dotw} {mins_to_time(start)}-{mins_to_time(end)}" if dotw != 8 \
        else f"CN {mins_to_time(start)}-{mins_to_time(end)}"


def describe_meetings(intervals) -> str:
    """'T3 08:25-10:05 C7-223; T5 ...' (one entry per weekly meeting)."""
    seen, out = set(), []
    for iv in sorted(intervals, key=lambda iv: (iv.dotw, iv.day_start)):
        key = (iv.dotw, iv.day_start, iv.day_end, iv.room)
        if key not in seen:
            seen.add(key)
            out.append(f"{format_slot(*key[:3])} {iv.room}")
    return "; ".join(out)
