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
PX_PER_MIN = 0.75  # the official day is about 500 px, so it fits one screen
# HUST's teaching day, as in the timetable exports: six 45-minute periods each.
MORNING = (6 * 60 + 45, 11 * 60 + 45)
AFTERNOON = (12 * 60 + 30, 17 * 60 + 30)
# The grid shows a little either side of it, shaded.
GRID_START, GRID_END = MORNING[0] - 15, AFTERNOON[1] + 15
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
body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; background: #f4f4f9; color: #333; margin: 0; }
.sticky-controls { position: sticky; top: 0; background: white; padding: 8px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); display: flex; justify-content: center; align-items: center; gap: 20px; z-index: 1000; }
.semester-tag { font-weight: bold; color: #0056b3; font-size: 1.1rem; padding-right: 20px; border-right: 1px solid #ddd; }
.btn { padding: 6px 14px; border: none; border-radius: 4px; background: #0056b3; color: white; font-weight: bold; cursor: pointer; transition: background 0.2s; }
.btn:hover { background: #003d82; }
.btn:disabled { background: #ccc; cursor: not-allowed; }
#week-display { margin: 0; font-size: 1.1rem; min-width: 250px; text-align: center; }
.schedule-wrapper { background: white; margin: 12px auto; padding: 12px; border-radius: 8px; box-shadow: 0 4px 6px rgba(0,0,0,0.1); max-width: 1200px; overflow-x: auto; }
h2 { text-align: center; margin: 0 0 10px; font-size: 1.2rem; }
.grid { display: grid; gap: 0 5px; position: relative; border-top: 1px solid #ddd; border-left: 1px solid #ddd; }
.header-cell { text-align: center; font-weight: bold; padding: 6px 0; background: #eee; border-right: 1px solid #ddd; border-bottom: 1px solid #ddd; }
.time-col { display: flex; flex-direction: column; position: relative; border-right: 1px solid #ddd; background: #fafafa; }
.time-label { position: absolute; width: 100%; text-align: center; font-size: 12px; color: #666; transform: translateY(-50%); }
.day-col { position: relative; min-width: 0; border-right: 1px solid #ddd; }
.hour-line { position: absolute; left: 0; right: 0; border-top: 1px solid #e3e3e8; }
.closed { position: absolute; left: 0; right: 0; background: repeating-linear-gradient(45deg, #dcdce2 0 3px, #f1f1f5 3px 8px); }
.class-block { position: absolute; width: 97%; left: 1.5%; border-radius: 4px; padding: 2px 3px 0 4px; font-size: 12px; line-height: 1.2; overflow: hidden; box-sizing: border-box; border-left: 4px solid rgba(0,0,0,0.2); box-shadow: 0 2px 4px rgba(0,0,0,0.1); display: flex; flex-flow: column wrap; align-content: flex-start; column-gap: 10px; }
.class-block > * { width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }  /* lines that don't fit wrap into a hidden second column, so none is cut in half */
.class-block .code { font-size: 13px; }
.class-block .code.lecture b { font-weight: normal; opacity: 0.6; }
.class-block .name { white-space: normal; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.class-block.short .name { -webkit-line-clamp: 1; }
.class-block .detail { font-size: 11px; line-height: 1.1; letter-spacing: -0.03em; }
@media (max-width: 700px) {
  .grid { min-width: 980px; }
  .sticky-controls { gap: 8px; }
  .semester-tag { display: none; }
  .btn { white-space: nowrap; }
  #week-display { min-width: 0; flex: 1; font-size: 0.95rem; }
}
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


def _day_end(schedule: Schedule, lookup: dict[str, _Row]) -> int:
    """Last minute on the grid: just past the official day, or the half hour
    after the latest evening class in any week (so the size never changes)."""
    last = max((iv.day_end for cid in schedule.class_ids for iv in lookup[cid].intervals), default=0)
    return GRID_END if last <= AFTERNOON[1] else -(-last // 30) * 30


def _closed_times(end: int) -> list[tuple[int, int]]:
    """Parts of the grid with no teaching, drawn shaded. The evening has no
    official hours (classes start at 17:30, 17:45 or 18:00), so a grid that
    reaches into it is left unshaded there."""
    closed = [(GRID_START, MORNING[0]), (MORNING[1], AFTERNOON[0])]
    if end == GRID_END:
        closed.append((AFTERNOON[1], GRID_END))
    return closed


def _tag(class_id: str, info: _Row, iv: Interval, grid_start: int, color: str) -> str:
    """One class on the grid, most useful line for registration first: short
    classes only have room for the top lines. A lecture's code is muted, since
    it's the attached BT's code that gets registered (see registration_codes)."""
    e = html.escape
    times = f"{mins_to_time(iv.day_start)}-{mins_to_time(iv.day_end)}"
    kind = info.type or ""
    short = " short" if iv.day_end - iv.day_start <= 60 else ""
    lecture = " lecture" if info.type == LT else ""
    tooltip = f"{class_id} {kind}\n{info.course_name}\n{info.course_id} · {times}\n{iv.room}"
    return (
        f'<div class="class-block{short}" style="top: {(iv.day_start - grid_start) * PX_PER_MIN:g}px; '
        f'height: {(iv.day_end - iv.day_start) * PX_PER_MIN:g}px; background-color: {color};" '
        f"data-weeks='{json.dumps(list(iv.weeks))}' title=\"{e(tooltip)}\">"
        f'<span class="code{lecture}"><b>{e(class_id)}</b> {e(kind)}</span>'
        f'<span class="name">{e(info.course_name)}</span>'
        f'<span class="detail">{e(info.course_id)} · {times}</span>'
        f'<span class="detail">{e(iv.room)}</span></div>'
    )


def to_html(
    schedules: list[Schedule],
    courses: list[SelectedCourse],
    semester: str = "?",
    week_1_start: date | None = None,
    titles: bool = True,
) -> str:
    """Self-contained weekly grid, one block per schedule, with Prev/Next week buttons.
    With `titles`, schedules are headed 'Lựa chọn 1', 'Lựa chọn 2', ..."""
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
    <h2 id="week-display">Đang tải...</h2>
    <button class="btn" id="btn-next" onclick="changeWeek(1)">Sau &#8594;</button>
</div>"""]

    for i, sched in enumerate(schedules):
        out.append('<div class="schedule-wrapper">')
        if titles:
            out.append(f"<h2>Lựa chọn {i + 1} (điểm phạt/tuần: {sched.per_week:.0f})</h2>")
        start, end = GRID_START, _day_end(sched, lookup)
        # HUST hardly ever teaches on Sundays: show that column only if it's used.
        sunday = any(iv.dotw == 8 for cid in sched.class_ids for iv in lookup[cid].intervals)
        days = range(2, 9 if sunday else 8)
        out.append(f'<div class="grid" style="grid-template-columns: 60px repeat({len(days)}, 1fr);">'
                   '<div class="header-cell">Giờ</div>')
        out.extend(f'<div class="header-cell">{DAY_NAMES[d]}</div>' for d in days)

        out.append(f'<div class="time-col" style="height: {(end - start) * PX_PER_MIN:g}px;">')
        hours = [(h * 60 - start) * PX_PER_MIN for h in range(start // 60 + 1, -(-end // 60))]
        for h, top in enumerate(hours, start // 60 + 1):
            out.append(f'<div class="time-label" style="top: {top:g}px;">{h:02d}:00</div>')
        out.append("</div>")

        for d in days:
            out.append('<div class="day-col">')
            for a, b in _closed_times(end):  # first, so a class running through the break covers it
                out.append(f'<div class="closed" style="top: {(a - start) * PX_PER_MIN:g}px; '
                           f'height: {(b - a) * PX_PER_MIN:g}px;"></div>')
            out.extend(f'<div class="hour-line" style="top: {top:g}px;"></div>' for top in hours)
            for cid in sched.class_ids:
                info = lookup[cid]
                for iv in info.intervals:
                    if iv.dotw != d:
                        continue
                    out.append(_tag(cid, info, iv, start, color_of[info.course_id]))
            out.append("</div>")
        out.append("</div></div>")

    out.append(
        f"<script>\nconst weekLabels = {json.dumps(labels, ensure_ascii=False)};\n"
        f"const minWeek = {min_week};\nconst maxWeek = {max_week};\n{_JS}</script>"
    )
    out.append("</body></html>")
    return "\n".join(out)
