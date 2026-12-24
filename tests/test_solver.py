"""Solver checks against brute force on the official 20261 timetable.

The sample request (with labs) has ~18k feasible schedules, small enough to
enumerate them all and score each with scoring.penalty().
"""
import functools

import pytest
from ortools.sat.python import cp_model

from schedule_alloc import catalog, scoring, selection, solver, timetable
from schedule_alloc.models import (
    AFTERNOON, MORNING, SAME, BlockedSlot, Constraints, Course, CourseRequest, Interval, Preferences, Section,
    SelectedCourse,
)

REQUESTS = [CourseRequest("SSH1121"), CourseRequest("PH1120E"), CourseRequest("IT2030")]
CONSTRAINTS = Constraints(min_credits=1, max_credits=20)


@functools.cache
def _timetable():
    return timetable.load(catalog.get_semester("20261").timetable_path)


@functools.cache
def _courses(requests=tuple(REQUESTS)):
    courses, _ = selection.select(_timetable(), list(requests))
    return courses


class _All(cp_model.CpSolverSolutionCallback):
    def __init__(self, class_vars):
        super().__init__()
        self.class_vars, self.found = class_vars, []

    def on_solution_callback(self):
        self.found.append(tuple(c for c, v in self.class_vars.items() if self.Value(v)))


@functools.cache
def _all_feasible(requests=tuple(REQUESTS)):
    sm = solver.build_model(_courses(requests), CONSTRAINTS)
    s = cp_model.CpSolver()
    s.parameters.enumerate_all_solutions = True
    cb = _All(sm.class_vars)
    s.Solve(sm.model, cb)
    return sm, cb.found


@pytest.mark.parametrize("prefs", [
    Preferences(),
    # gap weight > day weight: a model that could switch on an empty day to
    # "close" a gap would undercut the true penalty here.
    Preferences(unique_day_weight=10, gap_day_weight=500),
    Preferences(early_morning_weight=0, late_afternoon_weight=1000),
    Preferences(lunch_weight=0, idle_weight=0, pe_weight=0),  # before the Tùy chọn panel
    # One of the panel's rules each, much heavier than the rest.
    Preferences(unique_day_weight=0, gap_day_weight=0, full_day_weight=400, busiest_day_weight=3),
    Preferences(session=MORNING, session_weight=10),
    Preferences(session=AFTERNOON, session_weight=10),
    Preferences(session=SAME, session_weight=10),
    Preferences(lunch_weight=2000),
    Preferences(idle_weight=1200),
    Preferences(long_session_weight=20),
    Preferences(free_days=(2, 3), free_day_weight=1000),
    # Everything at once.
    Preferences(full_day_weight=200, busiest_day_weight=1, session=SAME, long_session_weight=2,
                free_days=(4,), early_morning_threshold=560, late_afternoon_threshold=1005),
], ids=["default", "gap-heavy", "late-heavy", "old", "spread", "morning", "afternoon", "same", "lunch",
        "idle", "long", "free-days", "all"])
def test_schedule_is_the_true_optimum(prefs):
    sm, feasible = _all_feasible()
    assert len(feasible) > 10_000
    best = min(scoring.penalty(ids, sm.sections_by_id, prefs) for ids in feasible)

    result = solver.solve(_courses(), CONSTRAINTS, prefs)
    assert scoring.penalty(result.schedule.class_ids, sm.sections_by_id, prefs) == best


@pytest.mark.parametrize("pe_weight", [0, 150, 5000])
def test_pe_classes_true_optimum(pe_weight):
    requests = (CourseRequest("PE2261"), CourseRequest("PE2502"), CourseRequest("SSH1121"))
    prefs = Preferences(pe_weight=pe_weight)
    sm, feasible = _all_feasible(requests)
    assert len(feasible) > 20
    def score(ids):
        return scoring.penalty(ids, sm.sections_by_id, prefs, sm.course_of)
    result = solver.solve(_courses(requests), CONSTRAINTS, prefs)
    assert score(result.schedule.class_ids) == min(score(ids) for ids in feasible)
    if pe_weight == 5000:  # both PE classes in one session of one day
        pe = [iv for cid in result.schedule.class_ids if sm.course_of[cid].startswith("PE")
              for iv in sm.sections_by_id[cid].intervals]
        assert len({(iv.dotw, iv.day_start < 720) for iv in pe}) == 1


def test_neighbourhood_search_leaves_no_pair_to_better():
    """From the worst schedule, the search ends where no change of two courses'
    classes is nicer (with 3 courses: every schedule sharing a course's classes)."""
    sm, feasible = _all_feasible()
    prefs = Preferences()

    def score(ids):
        return scoring.penalty(ids, sm.sections_by_id, prefs, sm.course_of)

    def by_course(ids):
        return {(sm.course_of[c], c) for c in ids}

    start = max(feasible, key=score)
    chosen, done = solver._improve(sm, prefs, set(start), score(start), 0, None)
    assert done and score(chosen) < score(start)
    mine = by_course(chosen)
    courses = {c for c, _ in mine}
    near = [ids for ids in feasible
            if any({x for x in by_course(ids) if x[0] == c} == {x for x in mine if x[0] == c} for c in courses)]
    assert min(map(score, near)) == score(chosen)


def test_optional_count_comes_first_then_the_penalty():
    """With every course optional, they are all still taken, in the same best way."""
    requests = [CourseRequest(r.course_id, required=False) for r in REQUESTS]
    courses, _ = selection.select(_timetable(), requests)
    sm, _ = _all_feasible()
    optional = solver.solve(courses, CONSTRAINTS).schedule
    required = solver.solve(_courses(), CONSTRAINTS).schedule
    assert scoring.penalty(optional.class_ids, sm.sections_by_id, Preferences()) \
        == scoring.penalty(required.class_ids, sm.sections_by_id, Preferences())


def _one_class_course(cid, dotw, credits, required=True):
    sec = Section(f"{cid}1", "LT+BT", None, (Interval(dotw, 420, 540, "R", (1, 2)),))
    return SelectedCourse(Course(cid, cid, cid, credits, (sec,)), required, (sec,))


def test_soft_credits_arranges_the_classes_when_only_credits_fail():
    A = _one_class_course("A", 2, 3)
    B = _one_class_course("B", 3, 3)
    # Too few credits.
    assert solver.solve([A], Constraints(min_credits=14, max_credits=20)).schedule is None
    assert solver.solve([A], Constraints(min_credits=14, max_credits=20), soft_credits=True).schedule.class_ids \
        == ("A1",)
    # Too few, with an optional course that still fits under the maximum.
    opt = _one_class_course("B", 3, 3, required=False)
    assert solver.solve([A, opt], Constraints(min_credits=14, max_credits=20),
                        soft_credits=True).schedule.class_ids == ("A1", "B1")
    # Too many: the required courses stay, optional ones stay out.
    C = _one_class_course("C", 4, 3, required=False)
    assert solver.solve([A, B, C], Constraints(min_credits=0, max_credits=5),
                        soft_credits=True).schedule.class_ids == ("A1", "B1")
    # Something else fails too: no schedule, and the conflicts name it, not the credits.
    blocked = Constraints(min_credits=14, max_credits=20, blocked=(BlockedSlot(2, 0, 1435),))
    result = solver.solve([A], blocked, soft_credits=True)
    assert result.schedule is None
    assert {c.kind for c in result.conflicts} == {"required", "blocked"}

