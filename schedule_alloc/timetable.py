"""Reading the official HUST timetable export (.xlsx / .csv) into a Timetable.

Being readable isn't enough: rows that would produce wrong schedules are
repaired or left out here, and each such decision is recorded as an Issue.

- file unusable (missing columns, wrong semester, mostly unreadable) -> TimetableError
- cancelled classes, impossible or unreadable times                  -> class left out
- some weeks unreadable ('25-26,39-30')                              -> kept, flagged
- one meeting listed once per room                                   -> merged
- exercise class whose lecture is under another course code          -> lecture added to it
"""
from __future__ import annotations

import logging
import os
import re
import unicodedata
from dataclasses import replace
from typing import BinaryIO

import pandas as pd

from .models import BT, Course, Interval, Issue, Section, Timetable
from .validation import describe

logger = logging.getLogger(__name__)

HEADER_MARKERS = ("Mã_lớp", "Mã_HP")
REQUIRED_COLUMNS = ("Mã_lớp", "Mã_lớp_kèm", "Mã_HP", "Tên_HP", "Khối_lượng",
                    "Thứ", "Thời_gian", "Tuần", "Loại_lớp")
# Without these the file still works, but some checks can't run.
CHECK_COLUMNS = ("Trạng_thái", "Cần_TN")
MAX_WEEK = 60
MAX_BAD_SHARE = 0.05  # more unreadable classes than this: the format must have changed


class TimetableError(ValueError):
    """The file as a whole can't be used."""

    def __init__(self, code: str, detail: str = ""):
        self.issue = Issue(code, detail=detail)
        super().__init__(describe(self.issue))


def _nfc(value) -> str:
    """Same text whichever way the accents are encoded (exports vary)."""
    return unicodedata.normalize("NFC", str(value)).strip()


def _plain(value) -> str:
    """Lowercase without accents: 'Huỷ lớp' and 'Hủy lớp' -> 'huy lop'."""
    text = unicodedata.normalize("NFD", str(value)).lower().replace("đ", "d")
    return "".join(c for c in text if not unicodedata.combining(c)).strip()


def read_raw(source: str | os.PathLike | BinaryIO, filename: str | None = None) -> pd.DataFrame:
    """Loads a CSV or XLSX export and drops the metadata rows above the real
    header (located by scanning for 'Mã_lớp' / 'Mã_HP').

    `source` may be a path or an open binary file (e.g. a web upload); for a
    file object, pass `filename` so the format can be told from its extension.
    """
    name = (filename or str(source)).lower()
    if name.endswith(".xlsx"):
        reader = pd.read_excel
    elif name.endswith(".csv"):
        reader = pd.read_csv
    else:
        raise TimetableError("unsupported_format")

    try:
        df_raw = reader(source, header=None)
    except Exception as e:
        raise TimetableError("unreadable_file", str(e)) from e

    header_idx = None
    for idx, row in df_raw.iterrows():
        row_vals = [_nfc(val) for val in row.values if pd.notna(val)]
        if any(marker in row_vals for marker in HEADER_MARKERS):
            header_idx = idx
            break
    if header_idx is None:
        raise TimetableError("no_header")

    df_raw.columns = df_raw.iloc[header_idx]
    df = df_raw.iloc[header_idx + 1:].reset_index(drop=True)
    df.columns = [_nfc(c) for c in df.columns]
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise TimetableError("missing_columns", ", ".join(missing))
    # Compared against exact literals ('LT', 'BT', 'LT+BT', 'TN') downstream.
    df["Loại_lớp"] = df["Loại_lớp"].map(_nfc, na_action="ignore")
    return df


def parse_time(time_str, dotw, room, class_id=None) -> Interval | None:
    """'1505-1730' + Thứ 3 -> Interval (weeks filled in by the caller)."""
    if pd.isna(time_str) or pd.isna(dotw):
        return None
    try:
        start_str, end_str = str(time_str).split("-")
        day_start = int(start_str[:2]) * 60 + int(start_str[2:])
        day_end = int(end_str[:2]) * 60 + int(end_str[2:])
        if not 0 <= day_start < day_end <= 24 * 60:
            raise ValueError("ends before it starts")
        if not 2 <= int(dotw) <= 8:
            raise ValueError("no such weekday")
        return Interval(
            dotw=int(dotw),
            day_start=day_start,
            day_end=day_end,
            room=str(room) if pd.notna(room) else "N/A",
            weeks=(),
        )
    except Exception as e:
        logger.warning(
            f"Skipping malformed time interval for class '{class_id}': "
            f"time='{time_str}', dotw='{dotw}' ({e})"
        )
        return None


def split_weeks(week_str) -> tuple[tuple[int, ...], tuple[str, ...]]:
    """'2-4,7,39-30' -> ((2, 3, 4, 7), ('39-30',)): the weeks, and the parts
    that make no sense. Those aren't guessed at; the class is flagged instead.

    Tolerates typos seen in real exports: trailing commas ('4,7,11,')
    and dots as separators ('11.13' = weeks 11 and 13).
    """
    if pd.isna(week_str):
        return (), ()
    if isinstance(week_str, (int, float)):  # a single week stored as a number (7.0)
        week_str = int(week_str)
    weeks: set[int] = set()
    bad = []
    for part in str(week_str).replace(".", ",").split(","):
        part = part.strip()
        if not part:
            continue
        match = re.fullmatch(r"(\d+)(?:\s*-\s*(\d+))?", part)
        start = int(match[1]) if match else 0
        end = int(match[2] or start) if match else 0
        if 1 <= start <= end <= MAX_WEEK:
            weeks.update(range(start, end + 1))
        else:
            bad.append(part)
    return tuple(sorted(weeks)), tuple(bad)


def parse_weeks(week_str) -> tuple[int, ...]:
    """'2-9,11-18' -> (2, 3, ..., 9, 11, ..., 18). Empty if missing/unreadable."""
    return split_weeks(week_str)[0]


def _resolve_semester(df: pd.DataFrame) -> str:
    if "Kỳ" in df.columns:
        found = sorted({_id_str(v) for v in df["Kỳ"].dropna()})
        if len(found) > 1:
            raise TimetableError("mixed_semesters", ", ".join(found))
        if found:
            return found[0]
    logger.warning("Could not resolve semester from the 'Kỳ' column; using '?'.")
    return "?"


def _id_str(value) -> str | None:
    """Class IDs arrive as floats from Excel (176700.0) - normalise to '176700'."""
    if pd.isna(value):
        return None
    try:
        return str(int(value))
    except (TypeError, ValueError):
        return str(value).strip()


def _merge_rooms(intervals: list[Interval]) -> list[Interval]:
    """A meeting held in two rooms is listed once per room. Left alone, the
    class would clash with itself and never be schedulable, so rows for the
    same slot and week become one meeting in 'room A / room B'.

    Same slot in *different* weeks (a mid-semester room change) is untouched.
    """
    by_slot: dict[tuple, list[Interval]] = {}
    for iv in intervals:
        by_slot.setdefault((iv.dotw, iv.day_start, iv.day_end), []).append(iv)

    out: list[Interval] = []
    for rows in by_slot.values():
        if sum(len(r.weeks) for r in rows) == len({w for r in rows for w in r.weeks}):
            continue  # no shared week
        rooms_by_week: dict[int, list[str]] = {}
        for r in rows:
            for w in r.weeks:
                rooms = rooms_by_week.setdefault(w, [])
                if r.room not in rooms:
                    rooms.append(r.room)
        weeks_by_rooms: dict[tuple[str, ...], list[int]] = {}
        for w in sorted(rooms_by_week):
            weeks_by_rooms.setdefault(tuple(rooms_by_week[w]), []).append(w)
        out += [replace(rows[0], room=" / ".join(rooms), weeks=tuple(weeks))
                for rooms, weeks in weeks_by_rooms.items()]
        for r in rows:
            intervals = [iv for iv in intervals if iv is not r]
    return intervals + out


def _overlaps_itself(intervals: list[Interval]) -> bool:
    return any(
        a.dotw == b.dotw and a.day_start < b.day_end and b.day_start < a.day_end
        and set(a.weeks) & set(b.weeks)
        for i, a in enumerate(intervals) for b in intervals[i + 1:]
    )


def _read_meeting(row: dict, class_id: str) -> Interval | None:
    """The row's meeting, or None if it has no time yet. Raises ValueError if
    the time or weeks are there but make no sense."""
    time_str, dotw = row["Thời_gian"], row["Thứ"]
    if pd.isna(time_str) and pd.isna(dotw):
        return None
    start, _, end = str(time_str).partition("-")
    if start and start == end:  # '0645-0645': a placeholder
        return None
    interval = parse_time(time_str, dotw, row.get("Phòng"), class_id=class_id)
    weeks = parse_weeks(row["Tuần"])
    if interval is None or not weeks:
        raise ValueError(f"Thứ {dotw}, {time_str}, tuần {row['Tuần']}")
    return replace(interval, weeks=weeks)


def _group_sections(course_id: str, rows: list[dict]) -> tuple[tuple[Section, ...], list[Issue]]:
    """Groups a course's rows into sections, in first-appearance order. Each row
    is one weekly meeting with its own week range."""
    rows_by_class: dict[str, list[dict]] = {}
    for row in rows:
        class_id = _id_str(row["Mã_lớp"])
        if class_id:
            rows_by_class.setdefault(class_id, []).append(row)

    sections, issues, cancelled, merged = [], [], [], []
    for class_id, class_rows in rows_by_class.items():
        first = class_rows[0]
        statuses = [_plain(r.get("Trạng_thái")) for r in class_rows]
        if any(s.startswith("huy") for s in statuses):
            cancelled.append(class_id)
            continue

        try:
            meetings = [_read_meeting(r, class_id) for r in class_rows]
            listed = [m for m in meetings if m]
            intervals = _merge_rooms(listed)
            if _overlaps_itself(intervals):
                raise ValueError("overlapping meetings")
        except ValueError as e:
            issues.append(Issue("bad_time", course_id, (class_id,), str(e)))
            continue
        if intervals != listed:
            merged.append(class_id)

        sections.append(Section(
            class_id=class_id,
            type=first["Loại_lớp"] if isinstance(first["Loại_lớp"], str) else None,
            attached_class_id=_id_str(first["Mã_lớp_kèm"]),
            intervals=tuple(intervals),
            note=str(first["Ghi_chú"]).strip() if pd.notna(first.get("Ghi_chú")) else "",
            closed=any(s.startswith("ket thuc") for s in statuses),
            untimed=len(listed) < len(class_rows),
            unclear_weeks=", ".join(dict.fromkeys(
                part for r in class_rows for part in split_weeks(r["Tuần"])[1])),
            needs_lab=any(pd.notna(r.get("Cần_TN")) for r in class_rows),
        ))
    if cancelled:
        issues.append(Issue("cancelled", course_id, tuple(cancelled)))
    if merged:
        issues.append(Issue("merged_rooms", course_id, tuple(merged)))
    return tuple(sections), issues


def _attach_lectures(courses: dict[str, Course], issues: list[Issue]) -> None:
    """An exercise class (BT) can belong to a lecture listed under another
    course code (shared lectures). The solver only looks inside the course, so
    add that lecture's meetings to the BT itself: they are then shown and
    checked for clashes. If the lecture isn't anywhere, flag the BT."""
    home = {s.class_id: (c.course_id, s) for c in courses.values() for s in c.sections}
    for course in list(courses.values()):
        own = {s.class_id for s in course.sections}
        sections = list(course.sections)
        borrowed, lost = [], []
        for n, sec in enumerate(sections):
            lt_id = sec.attached_class_id
            if sec.type != BT or lt_id is None or lt_id in own:
                continue
            if lt_id not in home:
                sections[n] = replace(sec, lecture_missing=True)
                lost.append(sec.class_id)
                continue
            lecture = home[lt_id][1]
            sections[n] = replace(sec, intervals=sec.intervals + lecture.intervals,
                                  untimed=sec.untimed or lecture.untimed,
                                  unclear_weeks=sec.unclear_weeks or lecture.unclear_weeks)
            borrowed.append(sec.class_id)
        if borrowed or lost:
            courses[course.course_id] = replace(course, sections=tuple(sections))
        if borrowed:
            issues.append(Issue("foreign_lecture", course.course_id, tuple(borrowed)))
        if lost:
            issues.append(Issue("missing_lecture", course.course_id, tuple(lost)))


def parse(df: pd.DataFrame) -> Timetable:
    """Turns a cleaned DataFrame (from read_raw) into a Timetable of every course."""
    semester = _resolve_semester(df)
    issues = [Issue("no_check_column", detail=c) for c in CHECK_COLUMNS if c not in df.columns]

    rows_by_course: dict[str, list[dict]] = {}
    for row in df.to_dict("records"):
        course_id = row.get("Mã_HP")
        if pd.isna(course_id):
            continue
        rows_by_course.setdefault(str(course_id).strip(), []).append(row)

    courses: dict[str, Course] = {}
    for course_id, rows in rows_by_course.items():
        first = rows[0]
        match = re.search(r"^(\d+)", str(first.get("Khối_lượng")))
        name_en = first.get("Tên_HP_Tiếng_Anh")
        sections, course_issues = _group_sections(course_id, rows)
        issues += course_issues
        courses[course_id] = Course(
            course_id=course_id,
            name=str(first["Tên_HP"]),
            name_en=str(name_en) if pd.notna(name_en) else "",
            credits=int(match.group(1)) if match else 0,
            sections=sections,
        )
    _attach_lectures(courses, issues)

    n_classes = sum(len(c.sections) for c in courses.values())
    n_bad = sum(i.code == "bad_time" for i in issues)
    if n_classes + n_bad == 0:
        raise TimetableError("empty")
    if n_bad > MAX_BAD_SHARE * (n_classes + n_bad):
        raise TimetableError("too_many_bad", f"{n_bad}/{n_classes + n_bad}")

    return Timetable(semester=semester, courses=courses, issues=tuple(issues))


def load(source: str | os.PathLike | BinaryIO, filename: str | None = None,
         expect_semester: str | None = None) -> Timetable:
    """Reads and checks a timetable. Raises TimetableError if it can't be used,
    including when it isn't for `expect_semester`."""
    tt = parse(read_raw(source, filename))
    if expect_semester and tt.semester not in (expect_semester, "?"):
        raise TimetableError("wrong_semester", f"{tt.semester} != {expect_semester}")
    return tt
