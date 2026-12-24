"""Editing a schedule by hand, on a tiny synthetic timetable."""
from schedule_alloc import editing
from schedule_alloc.models import BlockedSlot, Constraints, Course, Interval, Section, SelectedCourse
from schedule_alloc.validation import is_error

H = 60
ANY = Constraints(min_credits=0, max_credits=99)


def _sec(cid, dotw, start, end, type="LT+BT", attached=None, weeks=(1, 2, 3)):
    return Section(cid, type, attached, (Interval(dotw, start * H, end * H, "R", weeks),))


def _course(cid, *sections, required=True, allowed=None, credits=5):
    course = Course(cid, f"Môn {cid}", cid, credits, sections)
    return SelectedCourse(course, required, tuple(s for s in sections if allowed is None or s.class_id in allowed))


# Two lectures, each with its exercise class, plus two labs.
A = _course("A", _sec("L1", 2, 7, 9, "LT"), _sec("E1", 3, 7, 9, "BT", "L1"),
            _sec("L2", 4, 7, 9, "LT"), _sec("E2", 5, 7, 9, "BT", "L2"),
            _sec("T1", 6, 7, 9, "TN"), _sec("T2", 6, 13, 15, "TN"))
B = _course("B", _sec("B1", 4, 8, 10), _sec("B2", 4, 13, 15), _sec("B3", 2, 13, 15), required=False)
COURSES = [A, B]
START = ("L1", "E1", "T1", "B1")


def test_switching_brings_the_right_lecture_and_keeps_the_lab():
    assert editing.switch(COURSES, START, "A", "E2") == ("L2", "E2", "T1", "B1")
    assert editing.switch(COURSES, START, "A", "T2") == ("L1", "E1", "T2", "B1")


def test_hours_per_week_averages_over_the_weeks_with_class():
    half = _course("H", _sec("H1", 2, 7, 10, weeks=(4, 5)))  # 3 h, in weeks 4-5 only
    assert editing.hours_per_week([A, half], ("L1", "E1", "T1")) == 6  # 3 classes x 2 h, weeks 1-3
    assert editing.hours_per_week([A, half], ("L1", "E1", "T1", "H1")) == (3 * 2 * 3 + 3 * 2) / 5
    assert editing.hours_per_week([A], ()) == 0


def test_lectures_are_not_a_choice():
    assert [[s.class_id for s in g] for g in editing.picks(A.course)] == [["E1", "E2"], ["T1", "T2"]]


def test_arrange_restores_lectures_and_drops_unknown_ids():
    assert editing.arrange(COURSES, ["B1", "T1", "E1", "gone"]) == START
    assert editing.arrange(COURSES, ["E1", "E2"]) == ("L1", "E1")  # one class per choice


def test_remove_then_add_gives_the_same_classes_back():
    without = editing.remove(COURSES, START, "A")
    assert without == ("B1",)
    assert editing.add(COURSES, without, "A", previous=START) == START


def test_add_avoids_clashes():
    assert editing.add(COURSES, ("B1",), "A")[:2] == ("L1", "E1")  # L2 clashes with B1
    assert "B1" not in editing.add(COURSES, ("L2", "E2", "T1"), "B")


def test_add_avoids_blocked_times_but_clashes_first():
    monday = Constraints(blocked=(BlockedSlot(2, 7 * H, 9 * H),))  # L1's time
    assert editing.add(COURSES, (), "A", constraints=monday)[:2] == ("L2", "E2")
    # L2 clashes with B1: a clash can't be registered, a blocked time can.
    assert editing.add(COURSES, ("B1",), "A", constraints=monday)[:2] == ("L1", "E1")


def test_add_keeps_to_pinned_classes():
    pinned = _course("B", *B.course.sections, allowed={"B1"})
    assert editing.add([A, pinned], ("L2", "E2", "T1"), "B") == ("L2", "E2", "T1", "B1")


def test_clashes_need_a_shared_week():
    odd = _course("X", _sec("X1", 2, 8, 10, weeks=(1, 3, 5)))
    even = _course("Y", _sec("Y1", 2, 9, 11, weeks=(2, 4)))
    late = _course("Z", _sec("Z1", 2, 9, 11, weeks=(4, 5)))
    after = _course("W", _sec("W1", 2, 10, 12, weeks=(1, 3, 5)))
    assert editing.clashes([odd, even, after], ("X1", "Y1")) == []
    assert editing.clashes([odd, after], ("X1", "W1")) == []  # back to back
    (c,) = editing.clashes([odd, late], ("X1", "Z1"))
    assert (c.course_ids, c.dotw, c.start, c.end, c.weeks) == (("X", "Z"), 2, 9 * H, 10 * H, (5,))


def test_clashes_with_looks_at_the_lecture_too():
    secs = {s.class_id: s for s in A.course.sections}
    assert editing.clashes_with(COURSES, START, A.course, secs["E2"]) == ["B"]  # through L2
    assert editing.clashes_with(COURSES, START, A.course, secs["E1"]) == []
    assert editing.in_blocked_time(A.course, secs["E2"], Constraints(blocked=(BlockedSlot(4, 7 * H, 8 * H),)))


def test_clash_between_a_class_and_its_own_lab():
    own = _course("S", _sec("S1", 2, 7, 9), _sec("S2", 3, 7, 9), _sec("ST", 3, 8, 10, "TN"))
    s2 = own.course.sections[1]
    assert editing.clashes_with([own], ("S1", "ST"), own.course, s2) == ["S"]
    assert editing.problems([own], ("S2", "ST"), ANY)[0].code == "clash"


def _codes(ids, constraints=ANY):
    return [(i.code, i.course_id) for i in editing.problems(COURSES, ids, constraints)]


def test_problems():
    assert _codes(START) == []
    assert _codes(("L2", "E2", "T1", "B1")) == [("clash", None)]
    assert _codes(("B1",)) == [("too_few_credits", None), ("missing_required", "A")]
    assert ("missing_required", "B") not in _codes(("L1", "E1", "T1"))  # B is optional
    assert _codes(START, Constraints(0, 99, (BlockedSlot(3, 8 * H, 10 * H),))) == [("in_blocked", "A")]
    assert _codes(START, Constraints(12, 99)) == [("credits_low", None)]
    assert _codes(START, Constraints(0, 9)) == [("credits_high", None)]


def test_one_message_per_pair_of_courses():
    x = _course("X", Section("X1", "LT+BT", None, (*_sec("", 2, 7, 9).intervals, *_sec("", 3, 7, 9).intervals)))
    y = _course("Y", Section("Y1", "LT+BT", None, (*_sec("", 2, 8, 9).intervals, *_sec("", 3, 8, 9).intervals)))
    (issue,) = editing.problems([x, y], ("X1", "Y1"), ANY)
    assert issue.detail == "X / Y (T2 08:00-09:00, tuần 1-3; T3 08:00-09:00, tuần 1-3)"


def test_alternating_lecture_and_exercise_are_one_clash():
    x = _course("X", _sec("X0", 2, 7, 9, "LT", weeks=(2, 4)), _sec("X1", 2, 7, 9, "BT", "X0", weeks=(3, 5)))
    y = _course("Y", _sec("Y1", 2, 8, 10, weeks=(1, 2, 3, 4, 5)))
    (issue,) = editing.problems([x, y], ("X0", "X1", "Y1"), ANY)
    assert issue.detail == "X / Y (T2 08:00-09:00, tuần 2-5)"


def test_errors_are_what_makes_registering_impossible():
    def errors(credits, ids=START):
        a, b = (SelectedCourse(Course(c.course.course_id, "", "", credits, c.course.sections), c.required, c.sections)
                for c in COURSES)
        return {i.code for i in editing.problems([a, b], ids, Constraints(10, 20)) if is_error(i)}

    assert errors(3) == {"too_few_credits"}      # 6 credits: HUST's minimum is 8
    assert errors(13) == {"too_many_credits"}    # 26: the maximum is 24
    assert errors(4) == errors(12) == set()      # 8 and 24: only outside the user's own range
    assert errors(5, ("L2", "E2", "T1", "B1")) == {"clash"}


def test_options_are_current_then_pinned_then_fitting_then_the_rest():
    blocked = Constraints(0, 99, (BlockedSlot(2, 14 * H, 16 * H),))
    found = editing.options(COURSES, ("L2", "E2", "T1", "B2"), "B", "main", blocked, pinned={"B3"})
    assert [o.section.class_id for o in found] == ["B2", "B3", "B1"]
    assert [(o.current, o.pinned, o.clash, o.blocked) for o in found] == [
        (True, False, (), False), (False, True, (), True), (False, False, ("A",), False)]


def test_pinning_a_lecture_marks_its_exercise_classes():
    found = editing.options(COURSES, START, "A", "main", ANY, pinned={"L2"})
    assert {o.section.class_id: o.pinned for o in found} == {"E1": False, "E2": True}
