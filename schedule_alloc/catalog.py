"""Published semester timetables: data/<semester>/ folders committed to the repo.

Each folder holds the unmodified HUST export plus a meta.json:

    {
        "semester": "20261",
        "updated": "2026-07-29",       # date of HUST's file, shown in the name
        "timetable": "timetable.xlsx",                # file in this folder
        "week_1_start": "2026-08-31"   # Monday of week 1 in the timetable's
    }                                  # week numbering (academic-year weeks)

To publish a new semester: add the folder, commit, push. To update it during
registration season, replace the file (and `updated`), commit, push.

Folders named *-draft are git-ignored: put unofficial timetables there to use
them locally without ever publishing them. The folder name is free; the
semester code comes from meta.json.

The data folder defaults to data/ in the repo; SCHEDULE_ALLOC_DATA_DIR
overrides it (the tests point it at tests/fixtures/).
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import date, timedelta

logger = logging.getLogger(__name__)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def data_dir() -> str:
    return os.environ.get("SCHEDULE_ALLOC_DATA_DIR") or os.path.join(PROJECT_ROOT, "data")


@dataclass(frozen=True)
class SemesterInfo:
    semester: str
    label: str
    timetable_path: str
    week_1_start: date
    draft: bool = False  # from a *-draft folder (local only)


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
    semester = str(meta["semester"])
    draft = os.path.basename(os.path.normpath(folder)).endswith("-draft")
    anchor = date.fromisoformat(meta["week_1_start"])
    if anchor.weekday() != 0:
        raise ValueError(f"{path}: week_1_start {anchor} is not a Monday.")
    timetable_path = os.path.join(folder, meta["timetable"])
    if not os.path.exists(timetable_path):
        raise FileNotFoundError(f"{path} points to missing file '{meta['timetable']}'.")
    label = semester
    if draft:
        label += " (không chính thức)"
    elif meta.get("updated"):
        label += f" (cập nhật {date.fromisoformat(meta['updated']):%d/%m/%Y})"
    return SemesterInfo(
        semester=semester,
        label=label,
        timetable_path=timetable_path,
        week_1_start=anchor,
        draft=draft,
    )


def list_semesters(folder: str | None = None, strict: bool = False) -> list[SemesterInfo]:
    """Every published semester, newest first (HUST codes sort chronologically).
    A broken folder is skipped with a warning (strict=True raises instead), so
    one bad meta.json can't take the whole app down."""
    folder = folder or data_dir()
    if not os.path.isdir(folder):
        return []
    found = []
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if not os.path.isfile(os.path.join(path, "meta.json")):
            continue
        try:
            found.append(read_meta(path))
        except (ValueError, OSError) as e:
            if strict:
                raise
            logger.warning(f"Skipping {path}: {e}")
    # One entry per semester: once the official file is published, it wins
    # over a local draft of the same semester.
    best: dict[str, SemesterInfo] = {}
    for info in found:
        if info.semester not in best or best[info.semester].draft and not info.draft:
            best[info.semester] = info
    return sorted(best.values(), key=lambda s: s.semester, reverse=True)


def get_semester(semester: str, folder: str | None = None) -> SemesterInfo:
    for info in list_semesters(folder):
        if info.semester == semester:
            return info
    raise ValueError(f"Semester '{semester}' is not published in {folder or data_dir()}.")
