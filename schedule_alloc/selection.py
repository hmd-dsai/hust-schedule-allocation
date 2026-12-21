"""Turning what the user asked for (CourseRequests) into what the solver gets
(SelectedCourses), plus reading/writing the course-request JSON."""
from __future__ import annotations

import json
import logging

from .models import BT, CourseRequest, Issue, SelectedCourse, Section, Timetable
from .validation import course_issues, describe

logger = logging.getLogger(__name__)


class SelectionError(ValueError):
    """A request that can't be satisfied from this timetable (bad code, bad pin)."""

    def __init__(self, problem: str | Issue):
        self.issue = problem if isinstance(problem, Issue) else None
        super().__init__(describe(problem) if isinstance(problem, Issue) else problem)


def _apply_pins(sections: tuple[Section, ...], pinned: set[str]) -> tuple[Section, ...]:
    """Restricts a group of sections (the main classes, or the labs) to the pinned ones.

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


def _prefer_timed(sections: tuple[Section, ...], pinned: set[str]) -> tuple[Section, ...]:
    """Leaves out classes with no time yet when the group has others that do.
    They cost no penalty and never clash, so the solver would always pick them."""
    timed = tuple(s for s in sections if not s.untimed or s.class_id in pinned)
    return timed if any(not s.untimed for s in sections) else sections


def select(timetable: Timetable, requests: list[CourseRequest]) -> tuple[list[SelectedCourse], list[Issue]]:
    """Returns (selected courses in request order, warnings).

    Raises SelectionError for problems the user must fix: a required course
    that isn't in the timetable, or a pinned class ID that doesn't exist.
    """
    selected: list[SelectedCourse] = []
    warnings: list[Issue] = []

    for req in requests:
        course = timetable.courses.get(req.course_id)
        if course is None or not course.sections:
            issue = Issue("all_excluded" if timetable.excluded(req.course_id) else "not_offered",
                          req.course_id, detail=timetable.semester)
            if req.required:
                raise SelectionError(issue)
            warnings.append(issue)
            continue

        pinned = {str(c) for c in req.pinned_class_ids}
        missing = pinned - {s.class_id for s in course.sections}
        if missing:
            known = missing & timetable.excluded(req.course_id).keys()
            raise SelectionError(Issue("excluded_pin" if known else "bad_pin", req.course_id,
                                       tuple(sorted(known or missing))))

        warnings += course_issues(course)
        reg = _prefer_timed(course.reg_sections, pinned)
        labs = _prefer_timed(course.lab_sections, pinned)
        skipped = len(course.sections) - len(reg) - len(labs)
        if skipped:
            warnings.append(Issue("untimed_skipped", req.course_id, detail=str(skipped)))
        if not course.needs_lab and not pinned & {s.class_id for s in labs}:
            labs = ()  # no class asks for one: a lab only if the user pins it
        candidates = reg + labs

        sections = candidates
        if pinned:
            sections = _apply_pins(reg, pinned) + _apply_pins(labs, pinned)

        selected.append(SelectedCourse(course=course, required=req.required,
                                       sections=sections, candidates=candidates))
        logger.debug(
            f"Course '{req.course_id}': {len(selected[-1].reg_sections)} main sections, "
            f"{len(selected[-1].lab_sections)} lab sections."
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
