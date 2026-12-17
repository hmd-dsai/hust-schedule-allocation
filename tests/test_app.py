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


def _add(at, cid):
    at.selectbox(key="add").set_value(cid).run()


@pytest.fixture
def picked():
    at = _app()
    for cid in COURSES:
        _add(at, cid)
    return at


def test_loads_latest_semester():
    at = _app()
    assert not at.exception
    assert at.selectbox(key="semester").value == "20261"


def test_solve_shows_schedules(picked):
    picked.slider(key="credits").set_value((1, 20)).run()
    picked.button(key="solve").click().run()
    assert not picked.exception and not picked.error
    assert len(picked.tabs) == 10
    assert picked.code[0].value  # class IDs to copy


def test_infeasible_explains_credit_minimum(picked):
    picked.button(key="solve").click().run()  # 8 credits < default minimum 14
    assert "Tối thiểu 14 tín chỉ" in picked.error[0].value


def test_state_survives_a_shared_link(picked):
    picked.slider(key="credits").set_value((5, 18)).run()
    picked.toggle(key="req::PH1120E").set_value(False).run()
    restored = _app(_token(picked))
    assert restored.session_state.courses == COURSES
    assert restored.slider(key="credits").value == (5, 18)
    assert restored.toggle(key="req::PH1120E").value is False


def test_required_toggle_is_outside_the_expander(picked):
    boxes = [e for e in picked.expander if any(c in e.label for c in COURSES)]
    assert len(boxes) == len(picked.toggle) == len(COURSES)
    assert not any(len(box.toggle) for box in boxes)


def test_search_box_only_adds(picked):
    assert picked.session_state.courses == COURSES  # in the order they were added
    box = picked.selectbox(key="add")
    assert box.value is None
    assert not {o.split(" ")[0] for o in box.options} & set(COURSES)


def test_x_removes_a_course_and_its_settings(picked):
    picked.toggle(key="req::PH1120E").set_value(False).run()
    picked.button(key="rm::PH1120E").click().run()
    assert not picked.exception
    assert picked.session_state.courses == ["SSH1121", "IT2030"]
    _add(picked, "PH1120E")
    assert picked.toggle(key="req::PH1120E").value is True


def test_pin_badge_names_the_class_and_keeps_the_panel_label(picked):
    labels = [e.label for e in picked.expander]
    ids = [o.split(" ")[0] for o in picked.multiselect(key="pin::SSH1121").options]

    def badges():
        return [m.value for m in picked.markdown if "push_pin" in m.value]

    assert badges() == []
    picked.multiselect(key="pin::SSH1121").set_value(ids[:1]).run()
    assert len(badges()) == 1 and ids[0] in badges()[0] and "+" not in badges()[0]
    picked.multiselect(key="pin::SSH1121").set_value(ids[:2]).run()
    assert f"{ids[0]} +1" in badges()[0]
    assert [e.label for e in picked.expander] == labels  # a new label would close the panel


def test_solver_warnings_are_in_vietnamese_with_an_icon(picked):
    picked.slider(key="credits").set_value((1, 20)).run()
    picked.slider(key="diversity_ratio").set_value(0.8).run()
    picked.button(key="solve").click().run()
    (w,) = [w for w in picked.warning if "lịch nào đủ khác" in w.value]
    assert w.icon == ":material/warning:"


def test_bad_link_falls_back_to_defaults():
    at = _app("garbage!!")
    assert not at.exception
    assert at.session_state.courses == []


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
    at.button(key="solve").click().run()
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
