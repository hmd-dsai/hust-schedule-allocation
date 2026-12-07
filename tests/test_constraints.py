"""Blocked time slots and conflict explanation, on a tiny synthetic timetable."""
from schedule_alloc import solver
from schedule_alloc.models import (
    BlockedSlot, Conflict, Constraints, Course, Interval, Preferences, SelectedCourse,
    Section, SolverSettings,
)

H = 60


def _course(cid, *slots, credits=3):
    """One LT+BT section per slot; slot = (dotw, start_hour, end_hour)."""
    sections = tuple(
        Section(f"{cid}-{i}", "LT+BT", None,
                (Interval(d, s * H, e * H, "R", (1, 2, 3)),))
        for i, (d, s, e) in enumerate(slots)
    )
    return Course(cid, cid, cid, credits, sections)


A = _course("A", (2, 8, 10), (4, 8, 10))   # Mon or Wed morning
B = _course("B", (2, 9, 11))               # Mon only, overlaps A's Monday
C = _course("C", (3, 13, 15))              # Tue afternoon only


def _sel(course, required=True, pins=None):
    secs = course.sections if pins is None else tuple(s for s in course.sections if s.class_id in pins)
    return SelectedCourse(course, required, secs)


def _solve(courses, **cons):
    return solver.solve(courses, Constraints(**{"min_credits": 0, "max_credits": 99, **cons}),
                        Preferences(), SolverSettings(target_count=5))


def test_feasible_has_no_conflicts():
    r = _solve([_sel(A), _sel(B)])
    assert r.schedules and r.conflicts == []
    assert {"A-1", "B-0"} <= set(r.schedules[0].class_ids)  # A must move to Wednesday


def test_blocked_slot_removes_overlapping_sections():
    r = _solve([_sel(A)], blocked=(BlockedSlot(4, 9 * H, 9 * H + 30),))
    assert [s.class_ids for s in r.schedules] == [("A-0",)]


def test_blocked_slot_touching_edges_is_not_overlap():
    r = _solve([_sel(C)], blocked=(BlockedSlot(3, 15 * H, 17 * H),))
    assert r.schedules


def test_two_required_courses_clash():
    pinned_a = _sel(A, pins={"A-0"})
    r = _solve([pinned_a, _sel(B)])
    assert r.schedules == []
    assert set(r.conflicts) == {
        Conflict("pinned", "A"), Conflict("required", "A"), Conflict("required", "B"),
    }


def test_blocked_slot_vs_required_course():
    slot = BlockedSlot(3, 12 * H, 18 * H)
    r = _solve([_sel(A), _sel(C)], blocked=(slot,))
    assert set(r.conflicts) == {Conflict("required", "C"), Conflict("blocked", slot=slot)}


def test_credit_minimum_unreachable():
    r = _solve([_sel(A, required=False)], min_credits=10)
    assert r.conflicts == [Conflict("min_credits")]


def test_credit_maximum_vs_required():
    r = _solve([_sel(A), _sel(C)], max_credits=5)
    assert set(r.conflicts) == {
        Conflict("required", "A"), Conflict("required", "C"), Conflict("max_credits"),
    }
