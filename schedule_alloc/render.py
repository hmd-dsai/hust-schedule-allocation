"""Turning a schedule into Markdown / HTML text. Returns strings; no file I/O."""
from __future__ import annotations

import html
import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from .catalog import week_start
from .editing import LAB, Clash, Option, chosen_sections, clashes, kind_of, picks, total_credits
from .fmt import format_day, format_weeks, mins_to_time
from .models import LT, Course, Interval, Schedule, Section, SelectedCourse
from .validation import describe, schedule_issues

DAY_NAMES = {2: "Thứ 2", 3: "Thứ 3", 4: "Thứ 4", 5: "Thứ 5", 6: "Thứ 6", 7: "Thứ 7", 8: "Chủ Nhật"}
PX_PER_MIN = 0.75  # the official day is about 500 px, so it fits one screen
# HUST's teaching day, as in the timetable exports: six 45-minute periods each.
MORNING = (6 * 60 + 45, 11 * 60 + 45)
AFTERNOON = (12 * 60 + 30, 17 * 60 + 30)
# The grid shows a little either side of it, shaded.
GRID_START, GRID_END = MORNING[0] - 15, AFTERNOON[1] + 15
COLORS = ["#e2f0cb", "#ffdfba", "#ffb3ba", "#b5ead7", "#c7ceea", "#f1cbff", "#e0feff", "#ffd1d1"]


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
        for s in c.course.sections
    }


def registration_codes(schedule: Schedule, courses: list[SelectedCourse]) -> list[str]:
    """Codes to enter on the registration portal: every selected class except
    plain lectures (LT), which come with the BT they're attached to."""
    lookup = _lookup(courses)
    return [cid for cid in schedule.class_ids if lookup[cid].type != LT]


def to_markdown(schedule: Schedule, courses: list[SelectedCourse], semester: str = "?") -> str:
    lookup = _lookup(courses)
    course_ids = {lookup[cid].course_id for cid in schedule.class_ids}
    lines = [f"# Recommended Schedule - HUST {semester}\n",
             f"**Total Courses:** {len(course_ids)} | "
             f"**Total Credits:** {total_credits(courses, schedule.class_ids)}",
             f"**Registration Codes:** `{', '.join(registration_codes(schedule, courses))}`\n"]
    lines.extend(f"> ⚠️ {describe(i)}\n" for i in schedule_issues(schedule, courses))
    lines.append("| Course ID | Course Name | Class ID | Type | Room | Day | Time | Weeks |")
    lines.append("|---|---|---|---|---|---|---|---|")

    rows = []
    for cid in schedule.class_ids:
        info = lookup[cid]
        for iv in info.intervals:
            rows.append(((iv.dotw, iv.day_start),
                         f"| **{info.course_id}** | {info.course_name} | {cid} | {info.type} | "
                         f"{iv.room} | Thứ {iv.dotw} | {mins_to_time(iv.day_start)} - "
                         f"{mins_to_time(iv.day_end)} | {','.join(map(str, iv.weeks))} |"))
    rows.sort(key=lambda r: r[0])
    lines.extend(r[1] for r in rows)
    return "\n".join(lines) + "\n"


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


_ASSETS = Path(__file__).parent / "assets"
GRID_CSS = (_ASSETS / "grid.css").read_text(encoding="utf-8")
GRID_JS = (_ASSETS / "grid.js").read_text(encoding="utf-8")


def _icon(path: str) -> str:
    return f'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="{path}"/></svg>'


_PENCIL = _icon("M3 17.25V21h3.75L17.81 9.94l-3.75-3.75L3 17.25zM20.71 7.04a1 1 0 0 0 0-1.41l-2.34-2.34a1 1 0 0 0-1.41 0"
                "l-1.83 1.83 3.75 3.75 1.83-1.83z")
_CHEVRON = _icon("M16.59 8.59 12 13.17 7.41 8.59 6 10l6 6 6-6z")
_LEFT = _icon("M15.41 7.41 14 6l-6 6 6 6 1.41-1.41L10.83 12z")
_RIGHT = _icon("M10 6 8.59 7.41 13.17 12l-4.58 4.59L10 18l6-6z")
_CLOSE = _icon("M19 6.41 17.59 5 12 10.59 6.41 5 5 6.41 10.59 12 5 17.59 6.41 19 12 13.41 17.59 19 19 17.59 13.41 12z")
_ERROR = _icon("M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm1 15h-2v-2h2v2zm0-4h-2V7h2v6z")
_WARNING = _icon("M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z")
# The pin is slanted, which reads better than upright. Unpin is the pin with a
# slash, cut out of it by a mask defined once per timetable (_DEFS).
_PIN_PATH = (f'<path transform="rotate(45 12 12)" d="M16 9V4h1a1 1 0 0 0 0-2H7a1 1 0 0 0 0 2h1v5a3 3 0 0 1-3 3v2h5.97v7'
             f'l1 1 1-1v-7H19v-2a3 3 0 0 1-3-3z"/>')
_SLASH = "M3.5 3.5 20.5 20.5"
_PIN = f'<svg viewBox="0 0 24 24" aria-hidden="true">{_PIN_PATH}</svg>'
_UNPIN = (f'<svg viewBox="0 0 24 24" aria-hidden="true"><g mask="url(#unpin-gap)">{_PIN_PATH}</g>'
          f'<path d="{_SLASH}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>')
_DEFS = ('<svg style="position: absolute; width: 0; height: 0;" aria-hidden="true"><mask id="unpin-gap" '
         'maskUnits="userSpaceOnUse" x="0" y="0" width="24" height="24"><rect width="24" height="24" fill="white"/>'
         f'<path d="{_SLASH}" stroke="black" stroke-width="5"/></mask></svg>')


def _day_end(intervals) -> int:
    """Last minute on the grid: just past the official day, or the half hour
    after the latest evening class in any week (so the size never changes)."""
    last = max((iv.day_end for iv in intervals), default=0)
    return GRID_END if last <= AFTERNOON[1] else -(-last // 30) * 30


def _closed_times(end: int) -> list[tuple[int, int]]:
    """Parts of the grid with no teaching, drawn shaded. The evening has no
    official hours (classes start at 17:30, 17:45 or 18:00), so a grid that
    reaches into it is left unshaded there."""
    closed = [(GRID_START, MORNING[0]), (MORNING[1], AFTERNOON[0])]
    if end == GRID_END:
        closed.append((AFTERNOON[1], GRID_END))
    return closed


def _clash_lanes(class_id: str, iv: Interval, found: list[Clash]) -> dict[int, tuple[int, int]]:
    """Week -> (lane, number of lanes), for the weeks this meeting clashes: it is
    drawn beside the ones it clashes with instead of on top of them."""
    lanes = {}
    for week in iv.weeks:
        today = [c for c in found if c.dotw == iv.dotw and week in c.weeks]
        if not any(class_id in c.class_ids and c.start < iv.day_end and iv.day_start < c.end for c in today):
            continue
        # Classes linked through another one share the width too.
        linked, size = {class_id}, 0
        while len(linked) > size:
            size = len(linked)
            linked |= {i for c in today if linked & set(c.class_ids) for i in c.class_ids}
        lanes[week] = (sorted(linked).index(class_id), size)
    return lanes


def _box(start: int, end: int, grid_start: int) -> str:
    return f"top: {(start - grid_start) * PX_PER_MIN:g}px; height: {(end - start) * PX_PER_MIN:g}px;"


def _data(**values) -> str:
    """data-* attributes; anything that isn't text is written as JSON."""
    return "".join(f' data-{k}="{html.escape(v if isinstance(v, str) else json.dumps(v))}"'
                   for k, v in values.items())


def _tag(class_id: str, info: _Row, iv: Interval, grid_start: int, color: str, found: list[Clash],
         tools: str = "", current: bool = False, lane: tuple[int, int] | None = None, pinned: bool = False) -> str:
    """One class on the grid, most useful line for registration first: short
    classes only have room for the top lines. With `lane`, it's the Cả kỳ view's tag: always shown, with its weeks. A
    pinned class has a pin in its corner."""
    e = html.escape
    times = f"{mins_to_time(iv.day_start)}-{mins_to_time(iv.day_end)}"
    kind = info.type or ""
    short = " short" if iv.day_end - iv.day_start <= 60 else ""
    lanes = _clash_lanes(class_id, iv, found)
    weeks = f"tuần {format_weeks(iv.weeks)}"
    tooltip = f"{class_id} {kind}\n{info.course_name}\n{info.course_id} · {times}\n{iv.room}"
    if lane:
        view, tooltip = f' all{" clash" if lanes else ""}', f"{tooltip}\n{weeks}"
        style, data = f" --lane: {lane[0]}; --lanes: {lane[1]};", ""
    else:
        view, style = "", ""
        data = _data(weeks=list(iv.weeks), **({"clash": lanes} if lanes else {}))
    return (
        f'<div class="class-block{short}{view}{" current" if current else ""}{" pinned" if pinned else ""}" '
        f'style="{_box(iv.day_start, iv.day_end, grid_start)} background-color: {color};{style}"'
        f'{data}{" tabindex=0" if tools else ""} title="{e(tooltip)}"><div class="lines">'
        f'<span class="code"><b>{e(class_id)}</b> {e(kind)}</span>'
        + (f'<span class="detail weeks">{weeks.replace(",", ",<wbr>")}</span>' if lane else "") +
        f'<span class="name">{e(info.course_name)}</span>'
        f'<span class="detail">{e(info.course_id)} · {times}</span>'
        f'<span class="detail">{e(iv.room)}</span></div>'
        + (f'<span class="pin-mark">{_PIN}</span>' if pinned else "") + f'{tools}</div>'
    )


def _tools(course: Course, sec: Section, pinned: bool) -> str:
    """The pin, the pencil (if there is another class to switch to) and the X
    of a class. Every class has the pencil and X, since in a week it may be the
    course's only one shown; a lecture's act on its BT. Only a class that is
    chosen (not a lecture) can be pinned, as in the course table."""
    kind = kind_of(course, sec)
    pin = pencil = ""
    if any(sec in g for g in picks(course)):
        what = "Bỏ ghim" if pinned else "Ghim"
        pin = (f'<button{_data(act="pin", course=course.course_id, id=sec.class_id)} '
               f'title="{what}" aria-label="{what}">{_UNPIN if pinned else _PIN}</button>')
    if any(len(g) > 1 for g in picks(course) if kind_of(course, g[0]) == kind):
        pencil = (f'<button{_data(act="edit", course=course.course_id, kind=kind)} '
                  f'title="Đổi lớp" aria-label="Đổi lớp">{_PENCIL}</button>')
    return (f'<div class="tools">{pin}{pencil}<button{_data(act="remove", course=course.course_id)} '
            f'title="Bỏ môn" aria-label="Bỏ môn">{_CLOSE}</button></div>')


@dataclass(frozen=True)
class Choosing:
    """The choice being changed on the grid: every class that could be taken."""
    course_id: str
    kind: str
    options: list[Option]


def _why_not(option: Option) -> str:
    reasons = [*option.clash, *(["giờ bận"] if option.blocked else [])]
    return f"trùng {', '.join(reasons)}" if reasons else ""


@dataclass
class _Entry:
    """What one option has at one time: its own meeting, its lecture's, or both
    (on alternating weeks)."""
    option: Option
    types: list[str]
    rooms: list[str]
    weeks: set[int]


def _slots(choosing: Choosing) -> dict[int, dict[tuple[int, int], list[_Entry]]]:
    """weekday -> (start, end) -> the other classes meeting then."""
    days: dict[int, dict[tuple[int, int], dict[str, _Entry]]] = {}
    for option in choosing.options:
        if option.current:
            continue
        for sec, iv in option.meetings:
            slot = days.setdefault(iv.dotw, {}).setdefault((iv.day_start, iv.day_end), {})
            entry = slot.setdefault(option.section.class_id, _Entry(option, [], [], set()))
            entry.weeks.update(iv.weeks)
            for items, value in ((entry.types, sec.type or ""), (entry.rooms, iv.room)):
                if value and value not in items:
                    items.append(value)
    return {d: {t: list(entries.values()) for t, entries in slots.items()} for d, slots in days.items()}


def _lane_list(times: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Places overlapping times side by side: (lane, number of lanes) for each
    time, in order. Equal times keep their order, left to right."""
    placed, group, end = [(0, 1)] * len(times), [], -1
    def close():
        n = 1 + max((lane for _, lane in group), default=0)
        for i, lane in group:
            placed[i] = (lane, n)
    for i in sorted(range(len(times)), key=lambda i: times[i]):
        start, stop = times[i]
        if start >= end:
            close()
            group = []
        busy = {lane for j, lane in group if times[j][1] > start}
        group.append((i, next(k for k in range(len(group) + 1) if k not in busy)))
        end = max(end, stop)
    close()
    return placed


def _lanes(times: list[tuple[int, int]]) -> dict[tuple[int, int], tuple[int, int]]:
    """time -> (lane, number of lanes), for different times."""
    return dict(zip(times, _lane_list(times)))


def _whole_term(chosen: list[tuple[Course, Section]], day: int) -> list[tuple[Course, Section, Interval]]:
    """The day's classes for the Cả kỳ view: each class once per time, with all
    its weeks (and rooms), in time order, earliest weeks first."""
    merged: dict[tuple[str, int, int], tuple[Course, Section, list[Interval]]] = {}
    for course, sec in chosen:
        for iv in sec.intervals:
            if iv.dotw == day:
                merged.setdefault((sec.class_id, iv.day_start, iv.day_end), (course, sec, []))[2].append(iv)
    out = []
    for (_, start, end), (course, sec, ivs) in merged.items():
        rooms = list(dict.fromkeys(iv.room for iv in ivs if iv.room))
        weeks = tuple(sorted({w for iv in ivs for w in iv.weeks}))
        out.append((course, sec, Interval(day, start, end, " / ".join(rooms), weeks)))
    return sorted(out, key=lambda x: (x[2].day_start, x[2].day_end, x[2].weeks))


def _placeholders(choosing: Choosing, day: int, slots: dict, grid_start: int, grid_end: int, color: str) -> list[str]:
    """Empty tags where the course could be instead. Classes at the same time
    share one; clicking it lists them."""
    e = html.escape
    now = {(iv.day_start, iv.day_end) for o in choosing.options if o.current
           for _, iv in o.meetings if iv.dotw == day}
    out = []
    for (start, end), (lane, lanes) in _lanes(list(slots)).items():
        entries = slots[start, end]
        here = (start, end) in now  # the current class is here too: don't cover it
        reasons = {_why_not(x.option) for x in entries}
        clash = "" not in reasons
        box = f"{_box(start, end, grid_start)} --lane: {lane}; --lanes: {lanes}; --color: {color};"
        ids = [x.option.section.class_id for x in entries]
        switch = {"act": "switch", "course": choosing.course_id, "kind": choosing.kind}

        if here:
            lines = [f"<b>+{len(ids)} lớp</b>"]
        else:
            weeks = {format_weeks(x.weeks) for x in entries}
            lines = [f"<b>{e(ids[0])}</b> {e('+'.join(entries[0].types))}" if len(ids) == 1 else f"<b>{len(ids)} lớp</b>"]
            lines += [f'<span class="no">{e(reasons.pop())}</span>'] if clash and len(reasons) == 1 else []
            lines += [f"{mins_to_time(start)}-{mins_to_time(end)}"]
            lines += [f"tuần {weeks.pop()}"] if len(weeks) == 1 else []
        single = len(ids) == 1
        out.append(
            f'<button class="slot{" clash" if clash and not here else ""}{" here" if here else ""}" style="{box}"'
            f'{_data(ids=ids, **({**switch, "id": ids[0]} if single else {}))}>'
            f'<div class="lines">{"".join(f"<span>{x}</span>" for x in lines)}</div></button>')
        if single:
            continue

        # Opens towards the middle of the grid, so it isn't cut off at the edges.
        low = start + end > grid_start + grid_end
        down = f"bottom: {(grid_end - start) * PX_PER_MIN:g}px" if low else f"top: {(end - grid_start) * PX_PER_MIN:g}px"
        side = "right: 1.5%" if day >= 5 else "left: 1.5%"
        items = []
        for x in entries:
            option = x.option
            pin = f'<span class="pin">{_PIN}Đã ghim</span> ' if option.pinned else ""
            why = _why_not(option)
            parts = [" / ".join(x.rooms), f"tuần {format_weeks(x.weeks)}", option.section.note]
            items.append(f'<button{_data(**switch, id=option.section.class_id)}>{pin}'
                         f"<b>{e(option.section.class_id)}</b> {e(option.section.type or '')} · "
                         f"{e(' · '.join(p for p in parts if p))}"
                         + (f' · <span class="no">{e(why)}</span>' if why else "") + "</button>")
        out.append(f'<div class="menu" style="{down}; {side};" hidden>{"".join(items)}</div>')
    return out


def _picker(min_week: int, max_week: int, week_1_start: date | None, busy: set[tuple[int, int]]) -> str:
    """The calendar the week label opens, a month at a time: a row per week, to
    jump to it, and a dot on the days with classes. Months are shown whole, the
    weeks outside the term greyed out. A week across two months has a row in
    each, with the other month's days greyed. Without dates it is one page of
    the term's weeks."""
    lo, hi, first, last = min_week, max_week, None, None
    if week_1_start:
        first = week_start(min_week, week_1_start).replace(day=1)
        end = week_start(max_week, week_1_start) + timedelta(days=6)
        last = (end.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        lo, hi = ((d - week_1_start).days // 7 + 1 for d in (first, last))
    pages: dict[tuple[int, int] | None, list[str]] = {}
    for w in range(lo, hi + 1):
        dates = [week_start(w, week_1_start) + timedelta(days=i) for i in range(7)] if week_1_start else [None] * 7
        months = dict.fromkeys((day.year, day.month) if day else None for day in dates if not day or first <= day <= last)
        for part in months:
            cells = []
            for d, day in zip(range(2, 9), dates):
                other = " other" if day and (day.year, day.month) != part else ""
                dot = " busy" if (w, d) in busy else ""
                when = f' data-date="{day.isoformat()}"' if day else ""
                cells.append(f'<span class="day{other}{dot}"{when}><span>{day.day if day else ""}</span></span>')
            row = f'<span class="num">{w if w > 0 else ""}</span>{"".join(cells)}'
            pages.setdefault(part, []).append(
                f'<button class="picker-row" data-week="{w}">{row}</button>' if min_week <= w <= max_week
                else f'<div class="picker-row off">{row}</div>')
    head = "".join(f"<span>{format_day(d)}</span>" for d in range(2, 9))
    arrows = ""
    if len(pages) > 1:
        arrows = (f'<div class="picker-top"><button class="picker-prev" aria-label="Tháng trước">{_LEFT}</button>'
                  f'<span class="picker-title"></span>'
                  f'<button class="picker-next" aria-label="Tháng sau">{_RIGHT}</button></div>')
    return (f'<div class="picker" hidden>{arrows}<div class="picker-row picker-head"><span>Tuần</span>{head}</div>'
            + "".join(f'<div class="picker-page"{_data(title=f"Tháng {m[1]}/{m[0]}") if m else ""}>{"".join(rows)}</div>'
                      for m, rows in pages.items())
            + "</div>")


@dataclass(frozen=True)
class Grid:
    """The timetable's HTML and the weeks it can show, for setupTimetable()."""
    html: str
    weeks: dict


def grid(
    schedule: Schedule,
    courses: list[SelectedCourse],
    week_1_start: date | None = None,
    errors: list[str] = (),
    warnings: list[str] = (),
    editable: bool = False,
    choosing: Choosing | None = None,
    semester: str = "",
    pinned: set[str] | frozenset[str] = frozenset(),
) -> Grid:
    """Weekly timetable with Prev/Next week buttons, or every week at once (Cả
    kỳ). All text from the timetable file is escaped. With `editable`, classes get a pencil and an X; with
    `choosing`, the alternatives for one choice are shown as empty tags. The
    `pinned` class IDs get a pin."""
    e = html.escape
    lookup = _lookup(courses)
    color_of = {c.course.course_id: COLORS[i % len(COLORS)] for i, c in enumerate(courses)}
    chosen = [(c.course, s) for c in courses for s in chosen_sections(c.course, schedule.class_ids)]
    found = clashes(courses, schedule.class_ids)
    slots = _slots(choosing) if choosing else {}

    all_weeks = [w for c in courses for s in c.course.sections for iv in s.intervals for w in iv.weeks]
    min_week, max_week = (min(all_weeks), max(all_weeks)) if all_weeks else (1, 1)

    busy = {(w, iv.dotw) for _, s in chosen for iv in s.intervals for w in iv.weeks}

    status = ""
    if errors or warnings:
        counts = "".join(f'<span class="is-{name}">{icon}{len(items)}</span>' for name, icon, items in
                         (("error", _ERROR, errors), ("warning", _WARNING, warnings)) if items)
        status = (f'<button class="status" title="Lỗi và cảnh báo">{counts}</button><div class="issues" hidden>'
                  + "".join(f'<div class="issue is-{name}">{icon}<span>{e(text)}</span></div>'
                            for name, icon, items in (("error", _ERROR, errors), ("warning", _WARNING, warnings))
                            for text in items) + "</div>")
    editing = ""
    if choosing:
        what = "lớp thí nghiệm" if choosing.kind == LAB else "lớp"
        editing = (f'<div class="editing-bar"><span>Đổi {what} <b>{e(choosing.course_id)}</b></span>'
                   f'<button{_data(act="cancel")}>Hủy</button></div>')
    out = [f'''<div class="timetable{" choosing" if choosing else ""}">{_DEFS}
<div class="bar">
<div class="view" role="group"><button class="view-all">Cả kỳ</button><button class="view-week">Theo tuần</button></div>
{f'<span class="term">Kỳ {e(semester)}</span>' if semester else ""}
<div class="nav"><button class="btn prev" title="Tuần trước" aria-label="Tuần trước">&#8592;</button>
<button class="week" aria-haspopup="true"><span class="week-label"></span>{_CHEVRON}</button>
<button class="btn next" title="Tuần sau" aria-label="Tuần sau">&#8594;</button>
{_picker(min_week, max_week, week_1_start, busy)}</div>
<div class="side">{status}</div>{editing}</div>
<div class="schedule-wrapper">''']

    intervals = [iv for _, s in chosen for iv in s.intervals]
    intervals += [iv for o in (choosing.options if choosing else ()) for _, iv in o.meetings]
    start, end = GRID_START, _day_end(intervals)
    # HUST hardly ever teaches on Sundays: show that column only if it's used.
    days = range(2, 9 if any(iv.dotw == 8 for iv in intervals) else 8)
    out.append(f'<div class="grid" style="grid-template-columns: 60px repeat({len(days)}, 1fr);">'
               '<div class="header-cell">Giờ</div>')
    out.extend(f'<div class="header-cell">{DAY_NAMES[d]}<span class="date" data-day="{d - 2}"></span></div>'
               for d in days)

    out.append(f'<div class="time-col" style="height: {(end - start) * PX_PER_MIN:g}px;">')
    hours = [(h * 60 - start) * PX_PER_MIN for h in range(start // 60 + 1, -(-end // 60))]
    for h, top in enumerate(hours, start // 60 + 1):
        out.append(f'<div class="time-label" style="top: {top:g}px;">{h:02d}:00</div>')
    out.append("</div>")

    for d in days:
        out.append('<div class="day-col">')
        for a, b in _closed_times(end):  # first, so a class running through the break covers it
            out.append(f'<div class="closed" style="{_box(a, b, start)}"></div>')
        out.extend(f'<div class="hour-line" style="top: {top:g}px;"></div>' for top in hours)
        def tag(course, sec, iv, lane=None):
            cid = course.course_id
            current = choosing is not None and (cid, kind_of(course, sec)) == (choosing.course_id, choosing.kind)
            return _tag(sec.class_id, lookup[sec.class_id], iv, start, color_of[cid], found,
                        _tools(course, sec, sec.class_id in pinned) if editable else "", current, lane,
                        sec.class_id in pinned)
        out.extend(tag(course, sec, iv) for course, sec in chosen for iv in sec.intervals if iv.dotw == d)
        term = _whole_term(chosen, d)
        out.extend(tag(*x, lane) for x, lane in zip(term, _lane_list([(iv.day_start, iv.day_end) for *_, iv in term])))
        if d in slots:
            out.extend(_placeholders(choosing, d, slots[d], start, end, color_of[choosing.course_id]))
        out.append("</div>")
    out.append("</div></div></div>")
    dates = {w: [f"{week_start(w, week_1_start) + timedelta(days=i):%d/%m}" for i in range(7)]
             for w in range(min_week, max_week + 1)} if week_1_start else {}
    return Grid("\n".join(out), {
        "min": min_week, "max": max_week, "labels": week_labels(min_week, max_week, week_1_start), "dates": dates})


def to_html(
    schedule: Schedule,
    courses: list[SelectedCourse],
    semester: str = "?",
    week_1_start: date | None = None,
    pinned: set[str] | frozenset[str] = frozenset(),
) -> str:
    """The timetable as a self-contained, read-only web page."""
    g = grid(schedule, courses, week_1_start, semester=semester, pinned=pinned)
    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<title>HUST - TKB {html.escape(semester)}</title>
<style>body {{ margin: 0; background: #f4f4f9; }}
{GRID_CSS}</style>
</head>
<body>
{g.html}
<script>
{GRID_JS}
setupTimetable(document, {json.dumps(g.weeks, ensure_ascii=False)}, {{}}, null);
</script>
</body></html>"""
