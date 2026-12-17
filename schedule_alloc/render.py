"""Turning schedules into Markdown / HTML text. Returns strings; no file I/O."""
from __future__ import annotations

import html
import json
from dataclasses import dataclass
from datetime import date, timedelta

from .catalog import week_start
from .models import LT, Interval, Schedule, SelectedCourse
from .validation import describe, schedule_issues

DAY_NAMES = {2: "Thứ 2", 3: "Thứ 3", 4: "Thứ 4", 5: "Thứ 5", 6: "Thứ 6", 7: "Thứ 7", 8: "Chủ Nhật"}
COLORS = ["#e2f0cb", "#ffdfba", "#ffb3ba", "#b5ead7", "#c7ceea", "#f1cbff", "#e0feff", "#ffd1d1"]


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


def describe_meetings(intervals) -> str:
    """'T3 08:25-10:05 C7-223; T5 ...' (one entry per weekly meeting)."""
    seen, out = set(), []
    for iv in sorted(intervals, key=lambda iv: (iv.dotw, iv.day_start)):
        key = (iv.dotw, iv.day_start, iv.day_end, iv.room)
        if key not in seen:
            seen.add(key)
            out.append(f"T{iv.dotw} {mins_to_time(iv.day_start)}-{mins_to_time(iv.day_end)} {iv.room}")
    return "; ".join(out)


@dataclass(frozen=True)
class _Row:
    course_id: str
    course_name: str
    credits: int
    type: str | None
    intervals: tuple[Interval, ...]


def _lookup(courses: list[SelectedCourse]) -> dict[str, _Row]:
    return {
        s.class_id: _Row(c.course.course_id, c.course.name, c.course.credits, s.type, s.intervals)
        for c in courses
        for s in c.sections
    }


def registration_codes(schedule: Schedule, courses: list[SelectedCourse]) -> list[str]:
    """Codes to enter on the registration portal: every selected class except
    plain lectures (LT), which come with the BT they're attached to."""
    lookup = _lookup(courses)
    return [cid for cid in schedule.class_ids if lookup[cid].type != LT]


def total_credits(schedule: Schedule, courses: list[SelectedCourse]) -> int:
    lookup = _lookup(courses)
    seen = {}
    for cid in schedule.class_ids:
        row = lookup[cid]
        seen[row.course_id] = row.credits
    return sum(seen.values())


def to_markdown(schedules: list[Schedule], courses: list[SelectedCourse], semester: str = "?") -> str:
    lookup = _lookup(courses)
    lines = [f"# Top Recommended Schedules - HUST {semester}\n"]

    for i, sched in enumerate(schedules):
        course_ids = {lookup[cid].course_id for cid in sched.class_ids}
        lines.append(f"## Option {i + 1} (Penalty per week: {sched.per_week:.0f})")
        lines.append(f"**Total Courses:** {len(course_ids)} | "
                     f"**Total Credits:** {total_credits(sched, courses)}")
        lines.append(f"**Registration Codes:** `{', '.join(registration_codes(sched, courses))}`\n")
        lines.extend(f"> ⚠️ {describe(i)}\n" for i in schedule_issues(sched, courses))
        lines.append("| Course ID | Course Name | Class ID | Type | Room | Day | Time | Weeks |")
        lines.append("|---|---|---|---|---|---|---|---|")

        rows = []
        for cid in sched.class_ids:
            info = lookup[cid]
            for iv in info.intervals:
                rows.append(((iv.dotw, iv.day_start),
                             f"| **{info.course_id}** | {info.course_name} | {cid} | {info.type} | "
                             f"{iv.room} | Thứ {iv.dotw} | {mins_to_time(iv.day_start)} - "
                             f"{mins_to_time(iv.day_end)} | {','.join(map(str, iv.weeks))} |"))
        rows.sort(key=lambda r: r[0])
        lines.extend(r[1] for r in rows)
        lines.append("\n---\n")

    return "\n".join(lines)


def week_labels(min_week: int, max_week: int, week_1_start: date | None) -> dict[int, str]:
    labels = {}
    for w in range(min_week, max_week + 1):
        if week_1_start is None:
            labels[w] = f"Tuần {w}"
        else:
            start = week_start(w, week_1_start)
            end = start + timedelta(days=6)
            labels[w] = f"Tuần {w} ({start:%d/%m} - {end:%d/%m})"
    return labels


_CSS = """
body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; background: #f4f4f9; color: #333; margin: 0; padding: 20px; padding-top: 80px; }
.sticky-controls { position: fixed; top: 0; left: 0; right: 0; background: white; padding: 15px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); display: flex; justify-content: center; align-items: center; gap: 20px; z-index: 1000; }
.semester-tag { font-weight: bold; color: #0056b3; font-size: 1.1rem; padding-right: 20px; border-right: 1px solid #ddd; }
.btn { padding: 8px 16px; border: none; border-radius: 4px; background: #0056b3; color: white; font-weight: bold; cursor: pointer; transition: background 0.2s; }
.btn:hover { background: #003d82; }
.btn:disabled { background: #ccc; cursor: not-allowed; }
#week-display { margin: 0; font-size: 1.2rem; min-width: 250px; text-align: center; }
.schedule-wrapper { background: white; margin: 20px auto; padding: 20px; border-radius: 8px; box-shadow: 0 4px 6px rgba(0,0,0,0.1); max-width: 1200px; }
h2 { text-align: center; margin-top: 0; }
.grid { display: grid; grid-template-columns: 60px repeat(7, 1fr); gap: 5px; position: relative; border-top: 1px solid #ddd; border-left: 1px solid #ddd; }
.header-cell { text-align: center; font-weight: bold; padding: 10px 0; background: #eee; border-right: 1px solid #ddd; border-bottom: 1px solid #ddd; }
.time-col { display: flex; flex-direction: column; position: relative; height: 720px; border-right: 1px solid #ddd; background: #fafafa; }
.time-label { position: absolute; width: 100%; text-align: center; font-size: 12px; color: #666; transform: translateY(-50%); }
.day-col { position: relative; height: 720px; border-right: 1px solid #ddd; }
.class-block { position: absolute; width: 94%; left: 3%; border-radius: 4px; padding: 5px; font-size: 12px; overflow: hidden; box-sizing: border-box; border-left: 4px solid rgba(0,0,0,0.2); box-shadow: 0 2px 4px rgba(0,0,0,0.1); display: flex; flex-direction: column; justify-content: center; transition: opacity 0.3s ease; }
.class-block strong { font-size: 14px; display: block; margin-bottom: 3px; }
"""

_JS = """
let currentWeek = minWeek;
function renderWeek() {
    document.getElementById('week-display').innerText = weekLabels[currentWeek] || ("Tuần " + currentWeek);
    document.getElementById('btn-prev').disabled = (currentWeek <= minWeek);
    document.getElementById('btn-next').disabled = (currentWeek >= maxWeek);
    document.querySelectorAll('.class-block').forEach(block => {
        const weeks = JSON.parse(block.getAttribute('data-weeks'));
        block.style.display = weeks.includes(currentWeek) ? 'flex' : 'none';
    });
}
function changeWeek(delta) {
    currentWeek = Math.min(maxWeek, Math.max(minWeek, currentWeek + delta));
    renderWeek();
}
window.onload = renderWeek;
"""


def to_html(
    schedules: list[Schedule],
    courses: list[SelectedCourse],
    semester: str = "?",
    week_1_start: date | None = None,
    first_number: int = 1,
) -> str:
    """Self-contained weekly grid, one block per schedule, with Prev/Next week buttons.
    Schedules are titled 'Lựa chọn <first_number>', 'Lựa chọn <first_number + 1>', ..."""
    lookup = _lookup(courses)
    color_of = {c.course.course_id: COLORS[i % len(COLORS)] for i, c in enumerate(courses)}

    all_weeks = [w for c in courses for s in c.sections for iv in s.intervals for w in iv.weeks]
    min_week, max_week = (min(all_weeks), max(all_weeks)) if all_weeks else (1, 1)
    labels = week_labels(min_week, max_week, week_1_start)

    out = [f"""<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<title>HUST - TKB {html.escape(semester)}</title>
<style>{_CSS}</style>
</head>
<body>
<div class="sticky-controls">
    <span class="semester-tag">Kỳ {html.escape(semester)}</span>
    <button class="btn" id="btn-prev" onclick="changeWeek(-1)">&#8592; Trước</button>
    <h2 id="week-display">Loading...</h2>
    <button class="btn" id="btn-next" onclick="changeWeek(1)">Sau &#8594;</button>
</div>"""]

    for i, sched in enumerate(schedules):
        out.append('<div class="schedule-wrapper">')
        out.append(f"<h2>Lựa chọn {first_number + i} (điểm phạt/tuần: {sched.per_week:.0f})</h2>")
        out.append('<div class="grid"><div class="header-cell">Giờ</div>')
        out.extend(f'<div class="header-cell">{DAY_NAMES[d]}</div>' for d in range(2, 9))

        out.append('<div class="time-col">')
        for hour in range(6, 19):
            out.append(f'<div class="time-label" style="top: {hour * 60 - 360}px;">{hour:02d}:00</div>')
        out.append("</div>")

        for d in range(2, 9):
            out.append('<div class="day-col">')
            for cid in sched.class_ids:
                info = lookup[cid]
                for iv in info.intervals:
                    if iv.dotw != d:
                        continue
                    out.append(
                        f'<div class="class-block" style="top: {iv.day_start - 360}px; '
                        f'height: {iv.day_end - iv.day_start}px; '
                        f'background-color: {color_of[info.course_id]};" '
                        f"data-weeks='{json.dumps(list(iv.weeks))}'>"
                        f"<strong>{html.escape(info.course_id)} ({html.escape(str(info.type))})</strong>"
                        f"<span>{mins_to_time(iv.day_start)} - {mins_to_time(iv.day_end)}</span>"
                        f'<span style="font-size: 10px; margin-top: 2px;">'
                        f"{html.escape(iv.room)} | {html.escape(cid)}</span></div>"
                    )
            out.append("</div>")
        out.append("</div></div>")

    out.append(
        f"<script>\nconst weekLabels = {json.dumps(labels, ensure_ascii=False)};\n"
        f"const minWeek = {min_week};\nconst maxWeek = {max_week};\n{_JS}</script>"
    )
    out.append("</body></html>")
    return "\n".join(out)
