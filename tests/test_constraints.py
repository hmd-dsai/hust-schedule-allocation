"""Blocked time slots and conflict explanation, on a tiny synthetic timetable."""
from schedule_alloc import solver
from schedule_alloc.models import (
    BlockedSlot, Conflict, Constraints, Course, Interval, SelectedCourse, Section,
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
    return solver.solve(courses, Constraints(**{"min_credits": 0, "max_credits": 99, **cons}))


def test_feasible_has_no_conflicts():
    r = _solve([_sel(A), _sel(B)])
    assert r.schedule and r.conflicts == []
    assert {"A-1", "B-0"} <= set(r.schedule.class_ids)  # A must move to Wednesday


def test_blocked_slot_removes_overlapping_sections():
    r = _solve([_sel(A)], blocked=(BlockedSlot(4, 9 * H, 9 * H + 30),))
    assert r.schedule.class_ids == ("A-0",)


def test_blocked_slot_touching_edges_is_not_overlap():
    r = _solve([_sel(C)], blocked=(BlockedSlot(3, 15 * H, 17 * H),))
    assert r.schedule


def test_two_required_courses_clash():
    pinned_a = _sel(A, pins={"A-0"})
    r = _solve([pinned_a, _sel(B)])
    assert r.schedule is None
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


# --- optional courses: as many as fit --------------------------------------------

def test_optional_courses_are_added_when_they_fit():
    r = _solve([_sel(A), _sel(B, required=False), _sel(C, required=False)])
    assert set(r.schedule.class_ids) == {"A-1", "B-0", "C-0"}  # A moves to make room for B


def test_optional_course_that_clashes_is_left_out():
    r = _solve([_sel(A, pins={"A-0"}), _sel(B, required=False), _sel(C, required=False)])
    assert set(r.schedule.class_ids) == {"A-0", "C-0"}


def test_optional_courses_stop_at_the_credit_maximum():
    big = _course("D", (5, 8, 10), credits=6)
    r = _solve([_sel(A), _sel(big, required=False), _sel(B, required=False), _sel(C, required=False)],
               max_credits=9)
    assert set(r.schedule.class_ids) == {"A-1", "B-0", "C-0"}  # two small ones rather than D


def test_optional_course_in_a_blocked_time_is_left_out():
    r = _solve([_sel(A), _sel(C, required=False)], blocked=(BlockedSlot(3, 12 * H, 18 * H),))
    assert len(r.schedule.class_ids) == 1 and r.conflicts == []


def test_optional_course_comes_with_its_lab():
    lab = Section("L-TN", "TN", None, (Interval(2, 9 * H, 11 * H, "R", (1,)),))
    main = Section("L-0", "LT+BT", None, (Interval(6, 8 * H, 10 * H, "R", (1,)),))
    course = Course("L", "L", "L", 3, (main, lab))
    assert set(_solve([_sel(course, required=False)]).schedule.class_ids) == {"L-0", "L-TN"}
    # the lab clashes with B, so the course is left out as a whole
    assert _solve([_sel(B), _sel(course, required=False)]).schedule.class_ids == ("B-0",)
