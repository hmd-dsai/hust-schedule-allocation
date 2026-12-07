"""Reading the official HUST timetable export (.xlsx / .csv) into a Timetable."""
from __future__ import annotations

import logging
import os
import re
from typing import BinaryIO

import pandas as pd

from .models import Course, Interval, Section, Timetable

logger = logging.getLogger(__name__)

HEADER_MARKERS = ("Mã_lớp", "Mã_HP")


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
        raise ValueError("Unsupported file format. Please provide a .csv or .xlsx file.")

    try:
        df_raw = reader(source, header=None)
    except Exception as e:
        raise ValueError(f"Failed to read timetable file '{filename or source}': {e}") from e

    header_idx = None
    for idx, row in df_raw.iterrows():
        row_vals = [str(val).strip() for val in row.values if pd.notna(val)]
        if any(marker in row_vals for marker in HEADER_MARKERS):
            header_idx = idx
            break
    if header_idx is None:
        raise ValueError(
            "Could not find the header row containing 'Mã_lớp' or 'Mã_HP'. "
            "Please check the file."
        )

    df_raw.columns = df_raw.iloc[header_idx]
    df = df_raw.iloc[header_idx + 1:].reset_index(drop=True)
    df.columns = df.columns.astype(str).str.strip()
    # Compared against exact literals ('LT', 'BT', 'LT+BT', 'TN') downstream.
    df["Loại_lớp"] = df["Loại_lớp"].str.strip()
    return df


def parse_time(time_str, dotw, room, class_id=None) -> Interval | None:
    """'1505-1730' + Thứ 3 -> Interval (weeks filled in by the caller)."""
    if pd.isna(time_str) or pd.isna(dotw):
        return None
    try:
        start_str, end_str = str(time_str).split("-")
        day_start = int(start_str[:2]) * 60 + int(start_str[2:])
        day_end = int(end_str[:2]) * 60 + int(end_str[2:])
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


def parse_weeks(week_str, class_id=None) -> tuple[int, ...]:
    """'2-9,11-18' -> (2, 3, ..., 9, 11, ..., 18). Empty on missing/malformed.

    Tolerates typos seen in real exports: trailing commas ('4,7,11,')
    and dots as separators ('11.13' = weeks 11 and 13).
    """
    if pd.isna(week_str):
        return ()
    if isinstance(week_str, (int, float)):  # a single week stored as a number (7.0)
        return (int(week_str),)
    try:
        weeks = set()
        for part in str(week_str).replace(".", ",").split(","):
            part = part.strip()
            if not part:
                continue
            if "-" in part:
                start, end = part.split("-")
                weeks.update(range(int(start), int(end) + 1))
            else:
                weeks.add(int(part))
        return tuple(sorted(weeks))
    except (ValueError, IndexError) as e:
        logger.warning(
            f"Skipping malformed 'Tuần' (weeks) value for class '{class_id}': "
            f"'{week_str}' ({e}). Class will have an empty weeks list."
        )
        return ()


def _resolve_semester(df: pd.DataFrame) -> str:
    if "Kỳ" in df.columns:
        non_null = df["Kỳ"].dropna()
        if not non_null.empty:
            raw = non_null.iloc[0]
            try:
                return str(int(raw))
            except (TypeError, ValueError):
                return str(raw).strip()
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


def _group_sections(rows: list[dict]) -> tuple[Section, ...]:
    """Groups a course's rows into sections, in first-appearance order. Each row
    is one weekly meeting with its own week range."""
    sections: dict[str, dict] = {}
    for row in rows:
        class_id = _id_str(row["Mã_lớp"])
        if not class_id:
            continue
        if class_id not in sections:
            raw_type = row["Loại_lớp"]
            sections[class_id] = {
                "type": raw_type if isinstance(raw_type, str) else None,
                "attached": _id_str(row["Mã_lớp_kèm"]),
                "note": str(row["Ghi_chú"]).strip() if pd.notna(row.get("Ghi_chú")) else "",
                "intervals": [],
            }
        interval = parse_time(row["Thời_gian"], row["Thứ"], row["Phòng"], class_id=class_id)
        if interval:
            weeks = parse_weeks(row["Tuần"], class_id=class_id)
            sections[class_id]["intervals"].append(
                Interval(interval.dotw, interval.day_start, interval.day_end, interval.room, weeks)
            )
    return tuple(
        Section(class_id=cid, type=s["type"], attached_class_id=s["attached"],
                intervals=tuple(s["intervals"]), note=s["note"])
        for cid, s in sections.items()
    )


def parse(df: pd.DataFrame) -> Timetable:
    """Turns a cleaned DataFrame (from read_raw) into a Timetable of every course."""
    rows_by_course: dict[str, list[dict]] = {}
    for row in df.to_dict("records"):
        course_id = row.get("Mã_HP")
        if pd.isna(course_id):
            continue
        rows_by_course.setdefault(str(course_id).strip(), []).append(row)

    courses = {}
    for course_id, rows in rows_by_course.items():
        first = rows[0]
        match = re.search(r"^(\d+)", str(first.get("Khối_lượng")))
        name_en = first.get("Tên_HP_Tiếng_Anh")
        courses[course_id] = Course(
            course_id=course_id,
            name=str(first["Tên_HP"]),
            name_en=str(name_en) if pd.notna(name_en) else "",
            credits=int(match.group(1)) if match else 0,
            sections=_group_sections(rows),
        )

    return Timetable(semester=_resolve_semester(df), courses=courses)


def load(source: str | os.PathLike | BinaryIO, filename: str | None = None) -> Timetable:
    return parse(read_raw(source, filename))
