"""Changing a schedule by hand: switch a class, remove a course, add it back.

A schedule here is a tuple of class IDs. The solver only returns valid ones,
but edits may break the rules: problems() says what is wrong with the result.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import scoring
from .fmt import format_slot, format_weeks
from .models import (
    BT, LT, MAX_CREDITS, MIN_CREDITS, Constraints, Course, Issue, Preferences, Section, SelectedCourse,
)
from .validation import is_error

MAIN, LAB = "main", "lab"  # the two kinds of choice a course can have


def picks(course: Course) -> list[tuple[Section, ...]]:
    """The independent choices within a course, as the classes to choose from:
    its main class (BT, LT+BT, project...) and its lab. A lecture (LT) is not a
    choice, it comes with the BT attached to it."""
    main = tuple(s for s in course.reg_sections if s.type != LT)
    return [group for group in (main, course.lab_sections) if group]


def kind_of(course: Course, sec: Section) -> str:
    """The choice a class belongs to; a lecture goes with the main class."""
    return LAB if sec in course.lab_sections else MAIN


def with_lecture(course: Course, sec: Section) -> list[Section]:
    if sec.type != BT or not sec.attached_class_id:
        return [sec]
    return [s for s in course.sections if s.type == LT and s.class_id == sec.attached_class_id] + [sec]


def arrange(courses: list[SelectedCourse], class_ids) -> tuple[str, ...]:
    """Class IDs in course order, with at most one class per choice and exactly
    the lectures that belong to them. IDs that aren't in `courses` are dropped."""
    wanted, out = set(class_ids), []
    for crs in courses:
        for group in picks(crs.course):
            sec = next((s for s in group if s.class_id in wanted), None)
            if sec:
                out += [s.class_id for s in with_lecture(crs.course, sec)]
    return tuple(out)


def chosen_sections(course: Course, class_ids) -> list[Section]:
    return [s for s in course.sections if s.class_id in class_ids]


def switch(courses: list[SelectedCourse], class_ids, course_id: str, new_id: str) -> tuple[str, ...]:
    """Takes `new_id` instead of the class chosen for the same choice."""
    course = next(c.course for c in courses if c.course.course_id == course_id)
    group = next(g for g in picks(course) if any(s.class_id == new_id for s in g))
    return arrange(courses, (set(class_ids) - {s.class_id for s in group}) | {new_id})


def remove(courses: list[SelectedCourse], class_ids, course_id: str) -> tuple[str, ...]:
    return arrange([c for c in courses if c.course.course_id != course_id], class_ids)


def add(courses: list[SelectedCourse], class_ids, course_id: str, previous=(),
        constraints: Constraints = Constraints(), prefs: Preferences = Preferences()) -> tuple[str, ...]:
    """Adds a course with the classes it had before (`previous`), or else the
    ones that clash least, then are out of the blocked times, then make the
    nicest timetable."""
    crs = next(c for c in courses if c.course.course_id == course_id)
    allowed = {s.class_id for s in crs.sections}  # keeps to the pinned classes
    before = {s.class_id for s in chosen_sections(crs.course, previous)}
    sections = {s.class_id: s for c in courses for s in c.course.sections}
    course_of = {s.class_id: c.course.course_id for c in courses for s in c.course.sections}
    ids = set(class_ids)
    for group in picks(crs.course):
        options = [s for s in group if s.class_id in before] or [s for s in group if s.class_id in allowed]
        if not options:
            continue

        def cost(sec: Section):
            trial = ids | {s.class_id for s in with_lecture(crs.course, sec)}
            return (len(clashes_with(courses, ids, crs.course, sec)),
                    in_blocked_time(crs.course, sec, constraints),
                    scoring.penalty(trial, sections, prefs, course_of))

        ids |= {s.class_id for s in with_lecture(crs.course, min(options, key=cost))}
    return arrange(courses, ids)


@dataclass(frozen=True)
class Option:
    """A class that could be taken for one choice of a course."""
    section: Section
    lecture: Section | None
    current: bool
    pinned: bool
    clash: tuple[str, ...]  # courses it would clash with
    blocked: bool           # in one of the user's blocked times

    @property
    def fits(self) -> bool:
        return not self.clash and not self.blocked

    @property
    def meetings(self):
        return [(s, iv) for s in (self.lecture, self.section) if s for iv in s.intervals]


def options(courses: list[SelectedCourse], class_ids, course_id: str, kind: str,
            constraints: Constraints, pinned=()) -> list[Option]:
    """Every class for a choice: the current one, then the pinned ones, then the
    ones that fit the rest of the schedule, then the ones that don't."""
    course = next(c.course for c in courses if c.course.course_id == course_id)
    found = []
    for sec in next((g for g in picks(course) if kind_of(course, g[0]) == kind), ()):
        lecture = next(iter(with_lecture(course, sec)[:-1]), None)
        found.append(Option(
            sec, lecture, sec.class_id in class_ids,
            sec.class_id in pinned or (lecture is not None and lecture.class_id in pinned),
            tuple(clashes_with(courses, class_ids, course, sec)),
            in_blocked_time(course, sec, constraints)))
    return sorted(found, key=lambda o: (not o.current, not o.pinned, not o.fits))


# --- what is wrong with a schedule ---------------------------------------------

@dataclass(frozen=True)
class Clash:
    """Two classes meeting at the same time on a weekday, in these weeks."""
    class_ids: tuple[str, str]
    course_ids: tuple[str, str]
    dotw: int
    start: int
    end: int
    weeks: tuple[int, ...]


def _overlaps(a: Section, b: Section):
    """(dotw, start, end) -> weeks, for every time the two classes share.
    Classes using one slot in different weeks don't overlap."""
    found: dict[tuple[int, int, int], set[int]] = {}
    for x in a.intervals:
        for y in b.intervals:
            if x.dotw == y.dotw and x.day_start < y.day_end and y.day_start < x.day_end:
                weeks = set(x.weeks) & set(y.weeks)
                if weeks:
                    slot = (x.dotw, max(x.day_start, y.day_start), min(x.day_end, y.day_end))
                    found.setdefault(slot, set()).update(weeks)
    return found


def clashes(courses: list[SelectedCourse], class_ids) -> list[Clash]:
    chosen = [(c.course.course_id, s) for c in courses for s in chosen_sections(c.course, class_ids)]
    return [
        Clash((a.class_id, b.class_id), (ca, cb), *slot, tuple(sorted(weeks)))
        for i, (ca, a) in enumerate(chosen) for cb, b in chosen[i + 1:]
        for slot, weeks in _overlaps(a, b).items()
    ]


def clashes_with(courses: list[SelectedCourse], class_ids, course: Course, sec: Section) -> list[str]:
    """Courses that `sec` would clash with if it were switched to."""
    group = next(g for g in picks(course) if sec in g)
    # What the switch would replace: this choice, and the lecture that goes with it.
    replaced = {s.class_id for s in group}
    if kind_of(course, group[0]) == MAIN:
        replaced |= {s.class_id for s in course.sections if s.type == LT}
    new = with_lecture(course, sec)
    return [c.course.course_id for c in courses
            if any(_overlaps(n, s) for s in chosen_sections(c.course, class_ids)
                   if s.class_id not in replaced for n in new)]


def in_blocked_time(course: Course, sec: Section, constraints: Constraints) -> bool:
    return any(slot.overlaps(iv) for s in with_lecture(course, sec)
               for iv in s.intervals for slot in constraints.blocked)


def total_credits(courses: list[SelectedCourse], class_ids) -> int:
    return sum(c.course.credits for c in courses if chosen_sections(c.course, class_ids))


def hours_per_week(courses: list[SelectedCourse], class_ids) -> float:
    """Hours of class in an average week, counting only the weeks with any:
    the term has breaks, and some classes only run part of it."""
    meetings = [iv for c in courses for s in chosen_sections(c.course, class_ids) for iv in s.intervals]
    weeks = {w for iv in meetings for w in iv.weeks}
    minutes = sum((iv.day_end - iv.day_start) * len(iv.weeks) for iv in meetings)
    return minutes / 60 / len(weeks) if weeks else 0.0


def problems(courses: list[SelectedCourse], class_ids, constraints: Constraints) -> list[Issue]:
    """Every rule the schedule breaks; empty for a schedule from the solver."""
    issues = [Issue("missing_required", c.course.course_id, detail=c.course.name) for c in courses
              if c.required and not chosen_sections(c.course, class_ids)]

    # One message per pair of courses. A lecture and its BT often share a slot on
    # alternating weeks, so weeks are merged by slot too.
    pairs: dict[tuple[str, str], dict[tuple[int, int, int], set[int]]] = {}
    for c in clashes(courses, class_ids):
        pairs.setdefault(c.course_ids, {}).setdefault((c.dotw, c.start, c.end), set()).update(c.weeks)
    for (a, b), slots in pairs.items():
        times = "; ".join(f"{format_slot(*slot)}, tuần {format_weeks(w)}" for slot, w in sorted(slots.items()))
        issues.append(Issue("clash", detail=f"{a} / {b} ({times})"))

    for c in courses:
        for slot in constraints.blocked:
            hit = tuple(s.class_id for s in chosen_sections(c.course, class_ids)
                        if any(slot.overlaps(iv) for iv in s.intervals))
            if hit:
                issues.append(Issue("in_blocked", c.course.course_id, hit,
                                    format_slot(slot.dotw, slot.start, slot.end)))

    credits = total_credits(courses, class_ids)
    for wrong, code, limit in (
        (credits < MIN_CREDITS, "too_few_credits", MIN_CREDITS),
        (credits > MAX_CREDITS, "too_many_credits", MAX_CREDITS),
        (credits < constraints.min_credits, "credits_low", constraints.min_credits),
        (credits > constraints.max_credits, "credits_high", constraints.max_credits),
    ):
        if wrong:
            issues.append(Issue(code, detail=f"{credits}/{limit}"))
            break  # the hard limits say it all
    return sorted(issues, key=lambda i: not is_error(i))
