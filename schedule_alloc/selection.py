"""Turning what the user asked for (CourseRequests) into what the solver gets
(SelectedCourses), plus reading/writing the course-request JSON."""
from __future__ import annotations

import json
import logging

from .models import BT, CourseRequest, SelectedCourse, Section, TN, Timetable

logger = logging.getLogger(__name__)


class SelectionError(ValueError):
    """A request that can't be satisfied from this timetable (bad code, bad pin)."""


def _apply_pins(sections: tuple[Section, ...], pinned: set[str]) -> tuple[Section, ...]:
    """Restricts a group of sections (all LT/BT, or all TN) to the pinned ones.

    A group with no pins in it is left whole, so pinning a friend's lecture
    still lets the solver choose any lab. Pinning a BT keeps the LT it's
    attached to (without it the lecture would never show up); pinning an LT
    keeps every BT attached to it.
    """
    if not pinned & {s.class_id for s in sections}:
        return sections
    keep = set(pinned)
    for s in sections:
        if s.class_id in pinned and s.attached_class_id:
            keep.add(s.attached_class_id)
        if s.type == BT and s.attached_class_id in pinned:
            keep.add(s.class_id)
    return tuple(s for s in sections if s.class_id in keep)


def select(timetable: Timetable, requests: list[CourseRequest]) -> tuple[list[SelectedCourse], list[str]]:
    """Returns (selected courses in request order, warnings).

    Raises SelectionError for problems the user must fix: a required course
    that isn't in the timetable, or a pinned class ID that doesn't exist.
    """
    selected: list[SelectedCourse] = []
    warnings: list[str] = []

    for req in requests:
        course = timetable.courses.get(req.course_id)
        if course is None or not course.sections:
            msg = (f"Course '{req.course_id}' has no classes in the {timetable.semester} "
                   "timetable (typo, or not offered this semester).")
            if req.required:
                raise SelectionError(msg)
            warnings.append(msg + " It was skipped.")
            continue

        pinned = {str(c) for c in req.pinned_class_ids}
        missing = pinned - {s.class_id for s in course.sections}
        if missing:
            raise SelectionError(
                f"Class ID(s) {sorted(missing)} not found in course '{req.course_id}'."
            )

        sections = course.sections
        if pinned:
            reg = _apply_pins(tuple(s for s in sections if s.type != TN), pinned)
            tn = _apply_pins(tuple(s for s in sections if s.type == TN), pinned)
            sections = reg + tn

        selected.append(SelectedCourse(course=course, required=req.required, sections=sections))
        logger.debug(
            f"Course '{req.course_id}': {len(selected[-1].reg_sections)} LT/BT sections, "
            f"{len(selected[-1].tn_sections)} TN sections."
        )

    return selected, warnings


# --- course-request JSON -----------------------------------------------------
# Schema (backwards compatible with the old input/course/*.json files):
#   {"semester": "20262", "courses": [
#       {"courseID": "MI1131E", "isRequired": true, "classIDs": ["176738"]}, ...]}
# Old fields 'kw', 'courseName', 'separateLTBT', 'hasTN' are accepted and ignored.

def requests_from_dict(data: dict) -> list[CourseRequest]:
    if "courses" not in data:
        raise SelectionError("Course request JSON is missing the top-level 'courses' key.")
    requests = []
    for c in data["courses"]:
        if c.get("kw"):
            logger.warning(
                f"'kw' filter on course '{c['courseID']}' is ignored: Ghi_chú doesn't "
                "restrict registration, so every section is considered."
            )
        requests.append(CourseRequest(
            course_id=str(c["courseID"]).strip(),
            required=bool(c.get("isRequired", True)),
            pinned_class_ids=tuple(str(x) for x in c.get("classIDs", [])),
        ))
    return requests


def requests_to_dict(requests: list[CourseRequest], semester: str | None = None) -> dict:
    data: dict = {}
    if semester:
        data["semester"] = semester
    data["courses"] = [
        {"courseID": r.course_id, "isRequired": r.required, "classIDs": list(r.pinned_class_ids)}
        for r in requests
    ]
    return data


def load_requests(path: str) -> list[CourseRequest]:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        raise FileNotFoundError(f"Course request file not found: '{path}'")
    except json.JSONDecodeError as e:
        raise SelectionError(f"Course request file '{path}' is not valid JSON: {e}") from e
    return requests_from_dict(data)
