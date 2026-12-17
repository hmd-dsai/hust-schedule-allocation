import json
from datetime import date

import pytest

from schedule_alloc import catalog
from schedule_alloc.render import week_labels


def test_fixture_semester_is_listed():
    info = catalog.get_semester("20261")
    assert info.week_1_start == date(2026, 8, 31)
    assert info.timetable_path.endswith("timetable.xlsx")


def test_repo_data_folder_is_valid():
    # Every folder that would be deployed must load (drafts are git-ignored,
    # but checking them too is harmless).
    import os
    catalog.list_semesters(os.path.join(catalog.PROJECT_ROOT, "data"), strict=True)


def test_week_dates_match_hust_calendar_2026_2027():
    # From the 2026-2027 academic calendar (KHUNG KẾ HOẠCH NĂM HỌC):
    # week 22 = first week of 2026.2, weeks 23-24 = Tết, week 25 resumes.
    anchor = date(2026, 8, 31)
    assert catalog.week_start(2, anchor) == date(2026, 9, 7)      # first week of 2026.1
    assert catalog.week_start(22, anchor) == date(2027, 1, 25)
    assert catalog.week_start(25, anchor) == date(2027, 2, 15)
    assert catalog.week_start(41, anchor) == date(2027, 6, 7)


def test_week_labels_cover_actual_range():
    labels = week_labels(22, 41, date(2026, 8, 31))
    assert labels[22] == "Tuần 22 (25/01 - 31/01)"
    assert set(labels) == set(range(22, 42))


def test_week_labels_without_anchor():
    assert week_labels(3, 4, None) == {3: "Tuần 3", 4: "Tuần 4"}


def _write(folder, meta, with_file=True):
    folder.mkdir()
    (folder / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    if with_file:
        (folder / "timetable.csv").write_text("", encoding="utf-8")


def test_newest_semester_first(tmp_path):
    for sem in ("20252", "20261"):
        _write(tmp_path / sem, {"semester": sem, "timetable": "timetable.csv",
                                "week_1_start": "2026-08-31"})
    assert [s.semester for s in catalog.list_semesters(str(tmp_path))] == ["20261", "20252"]


def test_anchor_must_be_monday(tmp_path):
    _write(tmp_path / "x", {"semester": "x", "timetable": "timetable.csv",
                            "week_1_start": "2026-09-01"})
    with pytest.raises(ValueError, match="not a Monday"):
        catalog.list_semesters(str(tmp_path), strict=True)
    assert catalog.list_semesters(str(tmp_path)) == []  # lenient by default


def test_missing_timetable_file(tmp_path):
    _write(tmp_path / "x", {"semester": "x", "timetable": "timetable.csv",
                            "week_1_start": "2026-08-31"}, with_file=False)
    with pytest.raises(FileNotFoundError):
        catalog.list_semesters(str(tmp_path), strict=True)


def test_format_weeks():
    from schedule_alloc.fmt import format_weeks
    assert format_weeks((22, 25, 26, 27, 30)) == "22,25-27,30"
    assert format_weeks(()) == ""


def test_html_escapes_timetable_text():
    from schedule_alloc.models import Course, Interval, Schedule, SelectedCourse, Section
    from schedule_alloc.render import to_html
    evil = "<img src=x onerror=alert(1)>"
    sec = Section(evil, evil, None, (Interval(2, 480, 600, evil, (1,)),))
    course = Course(evil, evil, "", 3, (sec,))
    out = to_html(Schedule((evil,)), [SelectedCourse(course, True, (sec,))], evil)
    assert evil not in out


def test_official_wins_over_draft(tmp_path):
    meta = {"semester": "20262", "timetable": "timetable.csv", "week_1_start": "2026-08-31"}
    _write(tmp_path / "20262-draft", meta)
    assert catalog.list_semesters(str(tmp_path))[0].draft
    assert catalog.list_semesters(str(tmp_path))[0].label == "20262 (không chính thức)"
    _write(tmp_path / "20262", {**meta, "updated": "2026-12-09"})
    (only,) = catalog.list_semesters(str(tmp_path))
    assert only.label == "20262 (cập nhật 09/12/2026)" and not only.draft
