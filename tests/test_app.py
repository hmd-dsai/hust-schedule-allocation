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
