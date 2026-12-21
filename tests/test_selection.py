import pytest

from schedule_alloc.models import Course, CourseRequest, Section, Timetable
from schedule_alloc.selection import SelectionError, requests_from_dict, select


def _sec(cid, type_, attached=None, needs_lab=None):
    if needs_lab is None:
        needs_lab = type_ != "TN"  # 'Cần_TN' is set on the classes that need a lab
    return Section(class_id=cid, type=type_, attached_class_id=attached, intervals=(), needs_lab=needs_lab)


PHYS = Course(
    course_id="PH1120E", name="Physics II", name_en="", credits=3,
    sections=(
        _sec("100", "LT"), _sec("101", "BT", "100"), _sec("102", "BT", "100"),
        _sec("200", "LT"), _sec("201", "BT", "200"),
        _sec("900", "TN"), _sec("901", "TN"),
    ),
)
TT = Timetable(semester="20262", courses={"PH1120E": PHYS})


def _ids(req):
    (course,), _ = select(TT, [req])
    return [s.class_id for s in course.sections]


def test_no_pins_keeps_everything():
    assert _ids(CourseRequest("PH1120E")) == ["100", "101", "102", "200", "201", "900", "901"]


def test_pin_bt_keeps_its_lt_and_all_labs():
    assert _ids(CourseRequest("PH1120E", pinned_class_ids=("101",))) == ["100", "101", "900", "901"]


def test_pin_lt_keeps_its_bts():
    assert _ids(CourseRequest("PH1120E", pinned_class_ids=("200",))) == ["200", "201", "900", "901"]


def test_pin_lab_only_restricts_labs():
    assert _ids(CourseRequest("PH1120E", pinned_class_ids=("901",))) == [
        "100", "101", "102", "200", "201", "901"]


# A lab no class asks for ('Cần_TN' empty), like BF3525 in 20262.
SPARE = Course("BF3525", "x", "", 2, (_sec("1", "LT+BT", needs_lab=False), _sec("2", "TN")))
SPARE_TT = Timetable(semester="20262", courses={"BF3525": SPARE})


def test_lab_no_class_asks_for_is_left_out():
    (course,), _ = select(SPARE_TT, [CourseRequest("BF3525")])
    assert [s.class_id for s in course.sections] == ["1"]


def test_lab_no_class_asks_for_is_kept_when_pinned():
    (course,), _ = select(SPARE_TT, [CourseRequest("BF3525", pinned_class_ids=("2",))])
    assert [s.class_id for s in course.lab_sections] == ["2"]


def test_unknown_pin_is_an_error():
    with pytest.raises(SelectionError):
        select(TT, [CourseRequest("PH1120E", pinned_class_ids=("999",))])


def test_missing_required_course_is_an_error():
    with pytest.raises(SelectionError):
        select(TT, [CourseRequest("XX0000")])


def test_missing_optional_course_is_skipped_with_warning():
    courses, warnings = select(TT, [CourseRequest("XX0000", required=False)])
    assert courses == [] and len(warnings) == 1


def test_old_json_schema_still_loads():
    reqs = requests_from_dict({"courses": [
        {"courseID": " PH1120E ", "courseName": "x", "isRequired": False,
         "kw": ["ignored"], "classIDs": [101], "hasTN": True},
    ]})
    assert reqs == [CourseRequest("PH1120E", required=False, pinned_class_ids=("101",))]


def test_registration_codes_skip_lectures():
    from schedule_alloc.models import Schedule
    from schedule_alloc.render import registration_codes
    (course,), _ = select(TT, [CourseRequest("PH1120E")])
    sched = Schedule(("100", "101", "900"))
    assert registration_codes(sched, [course]) == ["101", "900"]
