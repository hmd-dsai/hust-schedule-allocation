"""Solver checks against brute force on the official 20261 timetable.

The sample request (with labs) has ~18k feasible schedules, small enough to
enumerate them all and score each with scoring.penalty().
"""
import functools

import pytest
from ortools.sat.python import cp_model

from schedule_alloc import catalog, scoring, selection, solver, timetable
from schedule_alloc.models import (
    BlockedSlot, Constraints, Course, CourseRequest, Interval, Preferences, Section, SelectedCourse,
)

REQUESTS = [CourseRequest("SSH1121"), CourseRequest("PH1120E"), CourseRequest("IT2030")]
CONSTRAINTS = Constraints(min_credits=1, max_credits=20)


@functools.cache
def _courses():
    tt = timetable.load(catalog.get_semester("20261").timetable_path)
    courses, _ = selection.select(tt, REQUESTS)
    return courses


class _All(cp_model.CpSolverSolutionCallback):
    def __init__(self, class_vars):
        super().__init__()
        self.class_vars, self.found = class_vars, []

    def on_solution_callback(self):
        self.found.append(tuple(c for c, v in self.class_vars.items() if self.Value(v)))


@functools.cache
def _all_feasible():
    sm = solver.build_model(_courses(), CONSTRAINTS)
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
], ids=["default", "gap-heavy", "late-heavy"])
def test_schedule_is_the_true_optimum(prefs):
    sm, feasible = _all_feasible()
    assert len(feasible) > 10_000
    best = min(scoring.penalty(ids, sm.sections_by_id, prefs) for ids in feasible)

    result = solver.solve(_courses(), CONSTRAINTS, prefs)
    assert scoring.penalty(result.schedule.class_ids, sm.sections_by_id, prefs) == best


def test_optional_count_comes_first_then_the_penalty():
    """With every course optional, they are all still taken, in the same best way."""
    requests = [CourseRequest(r.course_id, required=False) for r in REQUESTS]
    tt = timetable.load(catalog.get_semester("20261").timetable_path)
    courses, _ = selection.select(tt, requests)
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

