"""Timetable checks: what gets rejected, repaired, left out or flagged."""
import io
import os
import subprocess

import pytest

from schedule_alloc import catalog, check, selection, solver, timetable
from schedule_alloc.models import Constraints, CourseRequest
from schedule_alloc.timetable import TimetableError
from schedule_alloc.validation import _TEXT, compare, course_issues, describe, schedule_issues

COLUMNS = ["Kỳ", "Mã_lớp", "Mã_lớp_kèm", "Mã_HP", "Tên_HP", "Khối_lượng", "Thứ",
           "Thời_gian", "Tuần", "Phòng", "Loại_lớp", "Trạng_thái", "Cần_TN"]


def row(cid, course="AA1000", type_="LT+BT", day="2", when="0825-1005", weeks="1-5", room="D3-101",
        attached=None, status="Đăng ký", lab="", semester="20261", credits="3(3-0-0-6)"):
    return [semester, cid, attached or cid, course, f"Môn {course}", credits, day, when, weeks,
            room, type_, status, lab]


def load(*rows, columns=COLUMNS, **kw):
    lines = [",".join(columns)]
    for r in rows:
        cells = dict(zip(COLUMNS, r))
        lines.append(",".join(f'"{cells[c]}"' for c in columns))
    return timetable.load(io.BytesIO("\n".join(lines).encode()), "t.csv", **kw)


def ids(tt, course="AA1000"):
    return [s.class_id for s in tt.courses[course].sections]


def solve(tt, *requests, lo=0, hi=40):
    courses, warnings = selection.select(tt, list(requests))
    result = solver.solve(courses, Constraints(lo, hi))
    return courses, warnings, result


# --- whole file ----------------------------------------------------------------

@pytest.mark.parametrize("column", timetable.REQUIRED_COLUMNS)
def test_missing_column_is_rejected_by_name(column):
    with pytest.raises(TimetableError) as e:
        load(row("1"), columns=[c for c in COLUMNS if c != column])
    assert e.value.issue.code == "missing_columns" and e.value.issue.detail == column


def test_wrong_or_mixed_semester_is_rejected():
    with pytest.raises(TimetableError) as e:
        load(row("1"), expect_semester="20262")
    assert e.value.issue.code == "wrong_semester"
    with pytest.raises(TimetableError) as e:
        load(row("1"), row("2", semester="20262"))
    assert e.value.issue.code == "mixed_semesters"


def test_mostly_unreadable_or_empty_file_is_rejected():
    with pytest.raises(TimetableError) as e:
        load(row("1"), row("2", when="8h25"), row("3", when="8h25"))
    assert e.value.issue.code == "too_many_bad"
    with pytest.raises(TimetableError) as e:
        load()
    assert e.value.issue.code == "empty"


def test_missing_status_column_is_reported_not_fatal():
    tt = load(row("1"), columns=[c for c in COLUMNS if c != "Trạng_thái"])
    assert [(i.code, i.detail) for i in tt.issues] == [("no_check_column", "Trạng_thái")]


# --- rows repaired or left out -----------------------------------------------------

@pytest.mark.parametrize("status", ["Huỷ lớp", "Hủy lớp"])
def test_cancelled_class_is_left_out(status):
    tt = load(row("1", status=status), row("2"))
    assert ids(tt) == ["2"] and tt.excluded("AA1000") == {"1": "cancelled"}
    with pytest.raises(selection.SelectionError) as e:
        selection.select(tt, [CourseRequest("AA1000", pinned_class_ids=("1",))])
    assert e.value.issue.code == "excluded_pin"


@pytest.mark.parametrize("bad", [
    {"when": "1315-1145"}, {"when": "8h25"}, {"when": "2500-2600"}, {"day": "9"}, {"weeks": ""}, {"weeks": "x"},
])
def test_class_with_impossible_time_is_left_out(bad):
    good = [row(str(n)) for n in range(100, 130)]
    tt = load(row("1", **bad), *good)
    assert tt.excluded("AA1000") == {"1": "bad_time"}


def test_only_cancelled_classes_says_so():
    tt = load(row("1", status="Huỷ lớp"), row("2", course="BB1000"))
    with pytest.raises(selection.SelectionError) as e:
        selection.select(tt, [CourseRequest("AA1000")])
    assert e.value.issue.code == "all_excluded"


def test_meeting_in_two_rooms_is_merged_and_schedulable():
    tt = load(row("1", room="A", weeks="1-3"), row("1", room="B", weeks="2-4"))
    (sec,) = tt.courses["AA1000"].sections
    assert {(iv.room, iv.weeks) for iv in sec.intervals} == {("A", (1,)), ("A / B", (2, 3)), ("B", (4,))}
    assert solve(tt, CourseRequest("AA1000"))[2].schedule


def test_room_change_mid_semester_is_untouched():
    tt = load(row("1", room="A", weeks="1-3"), row("1", room="B", weeks="4-6"))
    assert [iv.room for iv in tt.courses["AA1000"].sections[0].intervals] == ["A", "B"]
    assert tt.issues == ()


def test_lecture_under_another_course_is_checked_for_clashes():
    tt = load(
        row("10", course="AA1000", type_="LT", day="2"),
        row("11", course="AA1000", type_="BT", day="3", attached="10"),
        row("21", course="BB1000", type_="BT", day="4", attached="10"),
        row("31", course="CC1000", day="2"),  # same time as the shared lecture
    )
    assert {iv.dotw for iv in tt.courses["BB1000"].sections[0].intervals} == {2, 4}
    assert not solve(tt, CourseRequest("BB1000"), CourseRequest("CC1000"))[2].schedule


# --- flagged --------------------------------------------------------------------------

def test_flags_on_a_chosen_schedule():
    tt = load(
        row("1", course="AA1000", status="Kết thúc ĐK"),
        row("2", course="BB1000", type_="BT", day="3", attached="999"),
        row("3", course="CC1000", day="", when="", weeks=""),
        row("4", course="DD1000", day="5", weeks="1-2,39-30,5"),
    )
    courses, _, result = solve(tt, *(CourseRequest(c) for c in tt.courses))
    found = {(i.code, i.course_id) for i in schedule_issues(result.schedule, courses)}
    assert found == {("closed", "AA1000"), ("missing_lecture", "BB1000"),
                     ("untimed", "CC1000"), ("unclear_weeks", "DD1000")}
    assert tt.courses["DD1000"].sections[0].intervals[0].weeks == (1, 2, 5)


@pytest.mark.parametrize("type_", ["ĐA", "ĐATN", "TT", "TTTN", "KLTN"])
def test_no_time_is_normal_for_projects_and_internships(type_):
    tt = load(row("1", type_=type_, day="", when="", weeks=""))
    courses, _, result = solve(tt, CourseRequest("AA1000"))
    assert result.schedule.class_ids == ("1",)
    assert schedule_issues(result.schedule, courses) == []


@pytest.mark.parametrize("type_", ["TN", "TH"])
def test_labs_and_workshops_without_a_time_are_flagged(type_):
    tt = load(row("1", type_=type_, day="", when="", weeks=""))
    courses, _, result = solve(tt, CourseRequest("AA1000"))
    assert [i.code for i in schedule_issues(result.schedule, courses)] == ["untimed"]


def test_missing_lab_is_flagged():
    tt = load(row("1", lab="TN"), row("2", course="BB1000", lab="TN"),
              row("3", course="BB1000", type_="TN", day="4"))
    assert [i.code for i in course_issues(tt.courses["AA1000"])] == ["missing_lab"]
    assert course_issues(tt.courses["BB1000"]) == []


def test_untimed_class_is_only_used_when_pinned_or_alone():
    tt = load(row("1", day="", when="", weeks=""), row("2", when="0645-0815"))
    _, warnings, result = solve(tt, CourseRequest("AA1000"))
    assert result.schedule.class_ids == ("2",)
    assert [w.code for w in warnings] == ["untimed_skipped"]
    _, _, result = solve(tt, CourseRequest("AA1000", pinned_class_ids=("1",)))
    assert result.schedule.class_ids == ("1",)


def test_untimed_classes_are_not_blamed_on_pins():
    tt = load(row("1", day="", when="", weeks=""), row("2"), row("3", course="BB1000"))
    result = solve(tt, CourseRequest("AA1000"), CourseRequest("BB1000"))[2]
    assert {(c.kind, c.course_id) for c in result.conflicts} == {("required", "AA1000"), ("required", "BB1000")}


# --- course kinds -----------------------------------------------------------------------

@pytest.mark.parametrize("type_", ["ĐA", "TT", "TH", "TN"])
def test_single_kind_courses_schedule_one_class_with_credits(type_):
    tt = load(row("1", type_=type_), row("2", type_=type_, day="3"))
    _, _, result = solve(tt, CourseRequest("AA1000"), lo=3, hi=3)
    assert len(result.schedule.class_ids) == 1


def test_optional_course_brings_its_lab():
    tt = load(row("1", lab="TN"), row("2", type_="TN", day="4"))
    _, _, result = solve(tt, CourseRequest("AA1000", required=False), lo=3)
    assert set(result.schedule.class_ids) == {"1", "2"}


def test_lab_is_required_only_when_cần_tn_is_set():
    tt = load(row("1"), row("2", type_="TN", day="4"))
    assert solve(tt, CourseRequest("AA1000"))[2].schedule.class_ids == ("1",)
    tt = load(row("1", lab="TN"), row("2", type_="TN", day="4"))
    assert set(solve(tt, CourseRequest("AA1000"))[2].schedule.class_ids) == {"1", "2"}


def test_without_lectures_a_lab_is_one_of_the_classes():
    # MS4312: a lab group, or a project arranged with the lecturer
    tt = load(row("1", type_="TN"), row("2", type_="ĐA", day="3"))
    course = tt.courses["AA1000"]
    assert course.lab_sections == () and len(course.reg_sections) == 2
    _, _, result = solve(tt, CourseRequest("AA1000"), lo=3, hi=3)
    assert len(result.schedule.class_ids) == 1


# --- comparing versions, check command -----------------------------------------------------

def test_compare():
    old = load(*(row(str(n)) for n in range(1, 7)))
    new = load(row("1"), row("2", day="5"), row("3", status="Huỷ lớp"), row("4", status="Kết thúc ĐK"),
               row("5", room="E1"), row("7"))
    changes = {k: [cid for _, cid in v] for k, v in compare(old, new).items() if v}
    assert changes == {"added": ["7"], "removed": ["6"], "cancelled": ["3"], "moved": ["2"],
                       "closed": ["4"], "room": ["5"]}


def _csv(path, *rows):
    path.write_text("\n".join([",".join(COLUMNS)] + [",".join(f'"{c}"' for c in r) for r in rows]),
                    encoding="utf-8")


def test_check_compares_with_last_commit(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "20261"
    folder.mkdir()
    (folder / "meta.json").write_text(
        '{"semester": "20261", "timetable": "t.csv", "week_1_start": "2026-08-31"}', encoding="utf-8")
    _csv(folder / "t.csv", row("1"), row("2"))
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    for cmd in (["init", "-q"], ["add", "."], ["commit", "-qm", "x"]):
        subprocess.run(git + cmd, cwd=tmp_path, check=True, capture_output=True)
    monkeypatch.setenv("SCHEDULE_ALLOC_DATA_DIR", str(tmp_path))

    _csv(folder / "t.csv", row("1", day="6"), row("2"))
    assert check.main(["20261"]) == 0
    assert "1 moved to another time: AA1000/1" in capsys.readouterr().out

    _csv(folder / "t.csv", row("1", semester="20262"))
    assert check.main(["20261"]) == 1
    assert "UNUSABLE" in capsys.readouterr().out


def test_every_published_timetable_is_usable():
    for info in catalog.list_semesters(os.path.join(catalog.PROJECT_ROOT, "data"), strict=True):
        if not info.draft:
            timetable.load(info.timetable_path, expect_semester=info.semester)
            assert "cập nhật" in info.label, "meta.json needs an 'updated' date"


def test_every_message_renders_in_both_languages():
    from schedule_alloc.models import Issue
    for code in _TEXT:
        for lang in ("vi", "en"):
            assert "{" not in describe(Issue(code, "AA1000", ("1",), "x"), lang)
