"""Solver checks against brute force on the official 20261 timetable.

The sample request (with labs) has ~18k feasible schedules, small enough to
enumerate them all and score each with scoring.penalty().
"""
import functools
import itertools

import pytest
from ortools.sat.python import cp_model

from schedule_alloc import catalog, scoring, selection, solver, timetable
from schedule_alloc.models import Constraints, CourseRequest, Preferences, SolverSettings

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
def test_first_schedule_is_the_true_optimum(prefs):
    sm, feasible = _all_feasible()
    assert len(feasible) > 10_000
    best = min(scoring.penalty(ids, sm.sections_by_id, prefs) for ids in feasible)

    result = solver.solve(_courses(), CONSTRAINTS, prefs, SolverSettings(target_count=1))
    assert result.schedules[0].penalty == best


def test_schedules_are_diverse_and_sorted():
    settings = SolverSettings(target_count=10, diversity_ratio=0.3)
    result = solver.solve(_courses(), CONSTRAINTS, Preferences(), settings)
    scheds = result.schedules
    assert len(scheds) == 10
    assert [s.penalty for s in scheds] == sorted(s.penalty for s in scheds)

    sm = solver.build_model(_courses(), CONSTRAINTS)
    threshold = solver.diversity_threshold(sm, settings.diversity_ratio)

    def patterns(sched):
        chosen = set(sched.class_ids)
        return {(i, p) for i, g in enumerate(sm.groups)
                for p, ids in g.patterns.items() if chosen.intersection(ids)}

    for a, b in itertools.combinations(scheds, 2):
        pa, pb = patterns(a), patterns(b)
        assert pa != pb, "two schedules with identical time slots"
        dist = sum(sm.groups[i].weight for i, _ in pa ^ pb)
        assert dist >= threshold


def test_fixed_course_list_returns_one_schedule():
    # Every group has a single time pattern -> nothing can differ.
    tt = timetable.load(catalog.get_semester("20261").timetable_path)
    only = next(c for c in tt.courses.values()
                if [s.type for s in c.sections] == ["LT+BT"] and c.sections[0].intervals)
    courses, _ = selection.select(tt, [CourseRequest(only.course_id)])
    result = solver.solve(courses, Constraints(0, 20), Preferences(), SolverSettings())
    assert len(result.schedules) == 1
