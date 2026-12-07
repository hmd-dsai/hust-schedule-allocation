"""Published semester timetables: data/<semester>/ folders committed to the repo.

Each folder holds the unmodified HUST export plus a meta.json:

    {
        "semester": "20262",
        "label": "20261 (chính thức, 29/07/2026)",   # optional
        "timetable": "timetable.csv",                       # file in this folder
        "week_1_start": "2026-08-31"   # Monday of week 1 in the timetable's
    }                                  # week numbering (academic-year weeks)

To publish a new semester: add the folder, commit, push.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date, timedelta

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DATA_DIR = os.path.join(PROJECT_ROOT, "data")


@dataclass(frozen=True)
class SemesterInfo:
    semester: str
    label: str
    timetable_path: str
    week_1_start: date


def week_start(week: int, week_1_start: date) -> date:
    """Monday of a given week number."""
    return week_1_start + timedelta(weeks=week - 1)


def read_meta(folder: str) -> SemesterInfo:
    path = os.path.join(folder, "meta.json")
    with open(path, encoding="utf-8") as f:
        meta = json.load(f)
    for key in ("semester", "timetable", "week_1_start"):
        if key not in meta:
            raise ValueError(f"{path} is missing '{key}'.")
    anchor = date.fromisoformat(meta["week_1_start"])
    if anchor.weekday() != 0:
        raise ValueError(f"{path}: week_1_start {anchor} is not a Monday.")
    timetable_path = os.path.join(folder, meta["timetable"])
    if not os.path.exists(timetable_path):
        raise FileNotFoundError(f"{path} points to missing file '{meta['timetable']}'.")
    return SemesterInfo(
        semester=str(meta["semester"]),
        label=meta.get("label") or str(meta["semester"]),
        timetable_path=timetable_path,
        week_1_start=anchor,
    )


def list_semesters(data_dir: str = DEFAULT_DATA_DIR) -> list[SemesterInfo]:
    """Every published semester, newest first (HUST codes sort chronologically)."""
    if not os.path.isdir(data_dir):
        return []
    found = [
        read_meta(os.path.join(data_dir, name))
        for name in os.listdir(data_dir)
        if os.path.isfile(os.path.join(data_dir, name, "meta.json"))
    ]
    return sorted(found, key=lambda s: s.semester, reverse=True)


def get_semester(semester: str, data_dir: str = DEFAULT_DATA_DIR) -> SemesterInfo:
    for info in list_semesters(data_dir):
        if info.semester == semester:
            return info
    raise ValueError(f"Semester '{semester}' is not published in {data_dir}.")
