"""Check a timetable before publishing it.

    python -m schedule_alloc.check                     # everything in data/
    python -m schedule_alloc.check 20261               # one semester
    python -m schedule_alloc.check new.xlsx --against old.xlsx

Prints whether the file is usable, what was repaired or left out, and what
changed. A semester in data/ is compared with its last committed version, so
the routine is: replace the file, run this, commit. Exits with 1 if any file
can't be used.
"""
from __future__ import annotations

import argparse
import io
import json
import logging
import os
import subprocess
import sys
from collections import defaultdict

from . import catalog, timetable
from .models import Timetable
from .validation import compare, course_issues, describe

EXAMPLES = 5
_HEADINGS = {
    "cancelled": "cancelled classes, left out",
    "bad_time": "classes with impossible or unreadable times, left out",
    "merged_rooms": "classes listing one meeting in several rooms, merged",
    "foreign_lecture": "exercise classes sharing another course's lecture, lecture added",
    "missing_lecture": "exercise classes whose lecture isn't in the file",
}
_CHANGES = {
    "added": "added", "removed": "removed", "cancelled": "newly cancelled", "moved": "moved to another time",
    "closed": "registration closed", "reopened": "registration reopened", "room": "changed room only",
}


def _some(items: list[str]) -> str:
    more = f", ... (+{len(items) - EXAMPLES})" if len(items) > EXAMPLES else ""
    return ", ".join(items[:EXAMPLES]) + more


def _report(tt: Timetable) -> None:
    sections = [s for c in tt.courses.values() for s in c.sections]
    print(f"  OK: semester {tt.semester}, {len(tt.courses)} courses, {len(sections)} classes")

    by_code: dict[str, list[str]] = defaultdict(list)
    for i in tt.issues:
        if i.code in _HEADINGS:
            by_code[i.code] += [f"{i.course_id}/{cid}" for cid in i.class_ids]
        else:
            print(f"  ! {describe(i)}")
    for code, heading in _HEADINGS.items():
        if by_code[code]:
            print(f"  - {len(by_code[code])} {heading}: {_some(by_code[code])}")

    unclear = [f"{c.course_id}/{s.class_id} ({s.unclear_weeks})"
               for c in tt.courses.values() for s in c.sections if s.unclear_weeks]
    if unclear:
        print(f"  - {len(unclear)} classes with impossible weeks, those weeks ignored: {_some(unclear)}")
    closed = sum(s.closed for s in sections)
    untimed = sum(s.untimed for s in sections)
    no_lab = [c.course_id for c in tt.courses.values() if course_issues(c)]
    if closed:
        print(f"  - {closed} classes with registration closed (shown with a warning)")
    if untimed:
        print(f"  - {untimed} classes with no time yet (used only if there's no alternative)")
    if no_lab:
        print(f"  - {len(no_lab)} courses need a lab but have no lab classes: {_some(no_lab)}")


def _report_changes(old: Timetable, new: Timetable, what: str) -> None:
    changes = compare(old, new)
    if not any(changes.values()):
        print(f"  No class changes since {what}.")
        return
    print(f"  Changes since {what}:")
    for kind, label in _CHANGES.items():
        if changes[kind]:
            print(f"    {len(changes[kind])} {label}: {_some([f'{c}/{i}' for c, i in changes[kind]])}")


def _git_show(folder: str, name: str) -> bytes | None:
    done = subprocess.run(["git", "show", f"HEAD:./{name}"], cwd=folder, capture_output=True)
    return done.stdout if done.returncode == 0 else None


def _last_committed(folder: str) -> Timetable | None:
    """The semester's timetable as of the last commit (its file may have had
    another name or format then)."""
    try:
        meta = _git_show(folder, "meta.json")
        name = json.loads(meta)["timetable"] if meta else None
        data = _git_show(folder, name) if name else None
        return timetable.load(io.BytesIO(data), name) if data else None
    except (OSError, ValueError, KeyError):
        return None


def check(path: str, semester: str | None = None, against: str | None = None) -> bool:
    try:
        tt = timetable.load(path, expect_semester=semester)
    except (timetable.TimetableError, OSError) as e:
        print(f"  UNUSABLE: {e}")
        return False
    _report(tt)
    if against:
        _report_changes(timetable.load(against), tt, against)
    elif semester:
        old = _last_committed(os.path.dirname(path))
        if old:
            _report_changes(old, tt, "the last commit")
    return True


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m schedule_alloc.check",
                                description="Check a timetable before publishing it")
    p.add_argument("target", nargs="?", help="semester code or a .xlsx/.csv file (default: all of data/)")
    p.add_argument("--against", help="compare with this older file instead of the last commit")
    args = p.parse_args(argv)
    logging.disable(logging.WARNING)  # the report covers what the parser logs

    try:
        if args.target and os.path.isfile(args.target):
            print(args.target)
            return 0 if check(args.target, against=args.against) else 1
        infos = [catalog.get_semester(args.target)] if args.target else catalog.list_semesters(strict=True)
        ok = True
        for info in infos:
            print(f"{info.label}")
            ok &= check(info.timetable_path, info.semester, args.against)
        return 0 if ok else 1
    except (ValueError, OSError) as e:
        print(f"UNUSABLE: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
