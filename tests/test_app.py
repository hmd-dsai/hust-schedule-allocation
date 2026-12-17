"""Headless smoke tests of app.py through Streamlit's AppTest."""
import os

import pytest
from streamlit.testing.v1 import AppTest

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")
COURSES = ["SSH1121", "PH1120E", "IT2030"]  # 8 credits, from the 20261 fixture


def _app(token=None):
    at = AppTest.from_file(APP, default_timeout=60)
    if token:
        at.query_params["s"] = token
    return at.run()


def _token(at):
    t = at.query_params["s"]
    return t[0] if isinstance(t, list) else t


@pytest.fixture
def picked():
    at = _app()
    at.multiselect(key="courses").set_value(COURSES).run()
    return at


def test_loads_latest_semester():
    at = _app()
    assert not at.exception
    assert at.selectbox(key="semester").value == "20261"


def test_solve_shows_schedules(picked):
    picked.slider(key="credits").set_value((1, 20)).run()
    picked.button[0].click().run()
    assert not picked.exception and not picked.error
    assert len(picked.tabs) == 10
    assert picked.code[0].value  # class IDs to copy


def test_infeasible_explains_credit_minimum(picked):
    picked.button[0].click().run()  # 8 credits < default minimum 14
    assert "Tối thiểu 14 tín chỉ" in picked.error[0].value


def test_state_survives_a_shared_link(picked):
    picked.slider(key="credits").set_value((5, 18)).run()
    picked.toggle(key="req::PH1120E").set_value(False).run()
    restored = _app(_token(picked))
    assert restored.multiselect(key="courses").value == COURSES
    assert restored.slider(key="credits").value == (5, 18)
    assert restored.toggle(key="req::PH1120E").value is False


def test_bad_link_falls_back_to_defaults():
    at = _app("garbage!!")
    assert not at.exception
    assert at.multiselect(key="courses").value == []


def test_pin_missing_after_timetable_update_warns():
    from schedule_alloc.webstate import CoursePick, UIState, encode
    token = encode(UIState(semester="20261", courses=[CoursePick("SSH1121", pinned=["999999"])]))
    at = _app(token)
    assert not at.exception
    assert any("999999" in w.value for w in at.warning)
    assert at.multiselect(key="pin::SSH1121").value == []


def test_closed_class_is_usable_with_a_warning():
    from schedule_alloc import catalog, timetable
    from schedule_alloc.webstate import CoursePick, UIState, encode
    tt = timetable.load(catalog.get_semester("20261").timetable_path)
    course, sec = next((c, s) for c in tt.courses.values() for s in c.sections
                       if s.closed and s.intervals)
    at = _app(encode(UIState(semester="20261", min_credits=0,
                             courses=[CoursePick(course.course_id, pinned=[sec.class_id])])))
    at.button[0].click().run()
    assert not at.exception and sec.class_id in at.code[0].value
    assert any("đã kết thúc đăng ký" in w.value for w in at.warning)


def test_broken_published_file_shows_an_error(tmp_path, monkeypatch):
    folder = tmp_path / "20261"
    folder.mkdir()
    (folder / "meta.json").write_text(
        '{"semester": "20261", "timetable": "t.csv", "week_1_start": "2026-08-31"}', encoding="utf-8")
    (folder / "t.csv").write_text("Mã_lớp,Mã_HP\n1,AA1000\n", encoding="utf-8")
    monkeypatch.setenv("SCHEDULE_ALLOC_DATA_DIR", str(tmp_path))
    at = _app()
    assert not at.exception
    assert "thiếu cột" in at.error[0].value
