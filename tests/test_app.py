"""Headless smoke tests of app.py through Streamlit's AppTest."""
import base64
import json
import os
import re
import zlib

import pytest
from streamlit.testing.v1 import AppTest

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")
COURSES = ["SSH1121", "PH1120E", "IT2030"]  # 8 credits, from the 20261 fixture


COOKIES = {}  # what the browser sends when the page opens: AppTest can't send cookies itself


@pytest.fixture(autouse=True)
def _cookies(monkeypatch):
    from streamlit.runtime.context import ContextProxy
    COOKIES.clear()
    monkeypatch.setattr(ContextProxy, "cookies", property(lambda self: dict(COOKIES)))


def _app(token=None):
    """Opens the page with this schedule saved in the browser (or none)."""
    COOKIES.clear()
    if token:
        COOKIES["lich"] = token
    return AppTest.from_file(APP, default_timeout=60).run()


def _link(token, saved=None):
    """Opens a shared link, with `saved` in the browser."""
    COOKIES.clear()
    if saved:
        COOKIES["lich"] = saved
    at = AppTest.from_file(APP, default_timeout=60)
    at.query_params["s"] = token
    return at.run()


def _token(at):
    """The schedule saved in the browser after this run."""
    return at.session_state.saved


def _address(at):
    t = at.query_params.get("s")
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


@pytest.fixture
def solved(picked):
    picked.slider(key="credits").set_value((8, 20)).run()
    return picked.button(key="solve").click().run()


def _component(at, name):
    """(proto, data) of a custom component, or None if it isn't on the page."""
    for e in at.main:
        if getattr(e, "type", "") == "bidi_component" and e.proto.component_name == name:
            return e.proto, json.loads(e.proto.json or e.proto.mixed.json)
    return None


def _copy_boxes(at):
    return [json.loads(e.proto.json or e.proto.mixed.json) for e in at.main
            if getattr(e, "type", "") == "bidi_component" and e.proto.component_name == "copy_box"]


def _codes(at):
    box = next((b for b in _copy_boxes(at) if "text" in b), None)
    return box["text"].split(", ") if box else []


def _errors(at):
    return "\n".join(e.value for e in at.error)


def _warnings(at):
    return "\n".join(w.value for w in at.warning)


def _table(at):
    return next(d for d in at.dataframe if "Mã lớp" in d.value).value


def _in_schedule(at):
    table = _table(at)
    return list(dict.fromkeys(table[table["Mã lớp"].notna()]["Mã HP"]))


def _send(at, **event):
    """AppTest can't click inside tables and components, so send what the browser would."""
    states = at._tree.get_widget_states()
    states.widgets.add(**event)
    return at._run(states)


def _click(at, button, cid, kind=None):
    """Press a button of the course table: 'pencil', 'button' (x / +), 'Bắt buộc' or 'Ghim'."""
    table = _table(at)
    rows = table[(table["Mã HP"] == cid) & table[button].notna()]
    if kind:
        rows = rows[rows["Loại"] == kind]
    proto = next(d for d in at.dataframe if "Mã lớp" in d.value).proto
    click = json.dumps({"row": int(rows.index[0]), "label": ""})
    return _send(at, id=proto.button_click_widgets[button], string_trigger_value={"data": click})


def _ticked(at, column, cid, kind=None):
    """Whether a tick of the course table ('Bắt buộc' or 'Ghim') is on."""
    table = _table(at)
    rows = table[(table["Mã HP"] == cid) & table[column].notna()]
    if kind:
        rows = rows[rows["Loại"] == kind]
    return rows[column].iloc[0] != ":material/check_box_outline_blank:"


def _tick(at, column, cid, value, kind=None):
    """Tick or untick a tick of the course table: a button that toggles."""
    if _ticked(at, column, cid, kind) != value:
        _click(at, column, cid, kind)
    assert _ticked(at, column, cid, kind) == value


def _grid_html(at):
    return _component(at, "timetable_grid")[1]["html"]


def _grid_action(at, **action):
    return _send(at, id=f"$$STREAMLIT_INTERNAL_KEY_{_component(at, 'timetable_grid')[0].id}__events",
                 json_trigger_value=json.dumps([{"event": "action", "value": action}]))


def _class_radios(at):
    """The Đổi lớp dialog's: not the Tùy chọn panel's."""
    return [r for r in at.radio if not (r.key or "").startswith("pref_")]


def _class_radio(at):
    return _class_radios(at)[0]


def _switch(at, cid, class_id):
    _click(at, "pencil", cid)
    return _class_radio(at).set_value(class_id).run()


def _choices(at, cid):
    """The classes offered by the pencil: [(class ID, label)], the current one first."""
    _click(at, "pencil", cid)
    return [(re.search(r"\b\d{6}\b", o).group(), o) for o in _class_radio(at).options]


def test_solve_shows_one_valid_schedule(solved):
    assert not solved.exception and not solved.error and not solved.warning
    assert not solved.tabs and len(_codes(solved)) == 4
    assert _in_schedule(solved) == COURSES


def test_no_penalty_settings_or_scores(solved):
    assert [h.value for h in solved.sidebar.header] == ["Kỳ học", "Tín chỉ", "Giờ bận", "Tùy chọn xếp lịch"]
    assert [m.label for m in solved.metric] == ["Tín chỉ", "Số môn", "Số ngày lên trường", "Giờ học / tuần"]
    assert solved.metric[1].value == str(len(COURSES))
    assert re.fullmatch(r"\d+(,\d)?", solved.metric[3].value)


def test_credit_range_is_what_hust_allows(picked):
    from schedule_alloc.webstate import UIState, encode
    slider = picked.slider(key="credits")
    assert (slider.min, slider.max) == (8, 24)
    old_link = _app(encode(UIState(semester="20261", min_credits=1, max_credits=35)))
    assert old_link.slider(key="credits").value == (8, 24)


def test_optional_courses_are_in_the_schedule_and_unmarked(picked):
    for cid in COURSES[1:]:
        _tick(picked, "Bắt buộc", cid, False)
    picked.slider(key="credits").set_value((8, 20)).run()
    picked.button(key="solve").click().run()
    assert _in_schedule(picked) == COURSES
    table = _table(picked)
    assert set(table[table["Bắt buộc"] == ":material/emergency:"]["Mã HP"]) == {"SSH1121"}


def test_table_buttons(solved):
    table = _table(solved).set_index(["Mã HP", "Loại"])
    assert table.loc[("PH1120E", "LT"), ["pencil", "button"]].isna().all()  # comes with its BT
    assert table.loc[("PH1120E", "BT"), ["pencil", "button"]].notna().all()
    assert table.loc[("PH1120E", "TN"), "pencil"] and table.loc[[("PH1120E", "TN")], "button"].isna().all()


def test_table_columns_and_credits(solved):
    table = _table(solved)
    assert list(table.columns)[:4] == ["pencil", "button", "Bắt buộc", "Ghim"]
    assert list(table.columns)[4:] == ["Mã HP", "Tên HP", "TC", "Mã lớp", "Loại", "Thứ", "Giờ", "Phòng",
                                       "Tuần", "Ghi chú"]
    assert list(table[table["Mã HP"] == "PH1120E"]["TC"]) == ["3", "-", "-"]  # LT, BT, TN


def test_one_row_per_meeting(solved):
    from schedule_alloc.fmt import weekly_meetings
    from schedule_alloc import catalog, timetable
    course = timetable.load(catalog.get_semester("20261").timetable_path).courses["IT2030"]
    sec = next(s for s in course.sections if len(weekly_meetings(s.intervals)) > 1)
    _switch(solved, "IT2030", sec.class_id)
    rows = _table(solved)[lambda t: t["Mã HP"] == "IT2030"]
    assert len(rows) == len(weekly_meetings(sec.intervals))
    assert list(rows["Mã lớp"]) == [sec.class_id] + ["-"] * (len(rows) - 1)
    assert rows["pencil"].iloc[1:].isna().all() and rows["button"].iloc[1:].isna().all()
    assert rows["Thứ"].notna().all() and rows["Giờ"].notna().all()


def test_switching_a_class(solved):
    choices = _choices(solved, "IT2030")
    old, new = choices[0][0], choices[1][0]
    assert old in _codes(solved)
    _switch(solved, "IT2030", new)
    assert not solved.exception and not solved.error and not solved.warning
    assert new in _codes(solved) and old not in _codes(solved)
    assert not _class_radios(solved)  # the dialog closed


def test_lab_has_its_own_pencil(solved):
    _click(solved, "pencil", "PH1120E", "TN")
    assert all(" · TN · " in o for o in _class_radio(solved).options)


def test_clashing_classes_come_last_and_are_an_error_when_picked(solved):
    choices = _choices(solved, "SSH1121")
    marked = ["trùng" in label for _, label in choices]
    assert any(marked) and marked == sorted(marked)
    good, bad = choices[0][0], choices[-1][0]
    _switch(solved, "SSH1121", bad)
    assert "Trùng giờ: SSH1121 / " in _errors(solved)
    assert bad in _codes(solved) and 'class="is-error"' in _grid_html(solved)
    _switch(solved, "SSH1121", good)
    assert not solved.error and 'class="status"' not in _grid_html(solved)


def test_adding_a_course_fits_it_in_at_once():
    at = _app()
    _add(at, "SSH1121")
    assert _in_schedule(at) == ["SSH1121"] and len(_codes(at)) == 1
    assert not at.error and not at.warning  # too few credits only counts once solved


def test_pin_keeps_a_class_when_solving_and_follows_a_switch(solved):
    current, other = (c for c, _ in _choices(solved, "SSH1121")[:2])
    _tick(solved, "Ghim", "SSH1121", True, kind="BT")
    assert solved.session_state["pin::SSH1121"] == [current]
    assert set(re.findall(r'class="class-block[^"]* pinned".*?<b>(\d+)</b>', _grid_html(solved), re.S)) == {current}
    _switch(solved, "SSH1121", other)
    assert solved.session_state["pin::SSH1121"] == [other]
    solved.button(key="solve").click().run()
    assert other in _codes(solved)
    choices = _choices(solved, "SSH1121")
    assert choices[0][0] == other and "Đã ghim" in choices[0][1] and "Đã ghim" not in choices[1][1]


def test_pin_from_the_timetable(solved):
    table = _table(solved)
    class_id = table[(table["Mã HP"] == "SSH1121") & (table["Loại"] == "BT")]["Mã lớp"].iloc[0]
    _grid_action(solved, act="pin", course="SSH1121", id=class_id)
    assert solved.session_state["pin::SSH1121"] == [class_id] and _ticked(solved, "Ghim", "SSH1121", "BT")
    assert f'data-id="{class_id}" title="Bỏ ghim"' in _grid_html(solved)
    _grid_action(solved, act="pin", course="SSH1121", id=class_id)
    assert solved.session_state["pin::SSH1121"] == []


def test_pins_are_on_registered_classes_only(solved):
    table = _table(solved)
    assert set(table[table["Ghim"].notna()]["Loại"]) == {"BT", "TN", "LT+BT"}


def test_x_removes_the_course(solved):
    _click(solved, "button", "IT2030")
    assert solved.session_state.courses == ["SSH1121", "PH1120E"]
    assert _in_schedule(solved) == ["SSH1121", "PH1120E"]
    assert "Không đủ tín chỉ tối thiểu để đăng ký: 5/8" in _errors(solved)
    assert "IT2030" not in _warnings(solved)


def test_optional_course_left_out_has_a_plus(picked):
    _add(picked, "MI1131E")
    for cid in ("IT2030", "MI1131E"):
        _tick(picked, "Bắt buộc", cid, False)
    picked.slider(key="credits").set_value((8, 8)).run()
    picked.button(key="solve").click().run()
    table = _table(picked)
    out = table[table["Mã lớp"].isna()]
    assert len(out) == 1 and out["pencil"].iloc[0] == ":material/add:"
    left_out = out["Mã HP"].iloc[0]
    _click(picked, "pencil", left_out)
    assert left_out in _in_schedule(picked)
    assert "Nhiều hơn số tín chỉ đã chọn: 11/8" in _warnings(picked)


def test_removing_everything(solved):
    for cid in COURSES:
        _click(solved, "button", cid)
    assert not solved.exception and not _codes(solved)
    assert solved.session_state.courses == [] and not [d for d in solved.dataframe if "Mã lớp" in d.value]


def test_credits_outside_the_chosen_range_are_only_a_warning(picked):
    _add(picked, "MI1131E")  # 11 credits in total
    picked.slider(key="credits").set_value((10, 20)).run()
    picked.button(key="solve").click().run()
    _click(picked, "button", "IT2030")
    assert not picked.error and "Ít hơn số tín chỉ đã chọn: 8/10" in _warnings(picked)


def test_editing_on_the_timetable(solved):
    assert 'class="slot' not in _grid_html(solved)
    _grid_action(solved, act="edit", course="IT2030", kind="main")
    html = _grid_html(solved)
    assert 'class="slot' in html and "Đổi lớp <b>IT2030</b>" in html
    _grid_action(solved, act="cancel")
    assert 'class="slot' not in _grid_html(solved)

    _grid_action(solved, act="edit", course="IT2030", kind="main")
    new = next(i for i in re.findall(r'data-id="(\d+)"', html) if i not in _codes(solved))
    _grid_action(solved, act="switch", course="IT2030", kind="main", id=new)
    assert not solved.exception
    assert new in _codes(solved) and 'class="slot' not in _grid_html(solved)

    _grid_action(solved, act="remove", course="IT2030")
    assert _in_schedule(solved) == ["SSH1121", "PH1120E"]


def test_edited_schedule_survives_a_shared_link(solved):
    bad = _choices(solved, "SSH1121")[-1][0]
    _switch(solved, "SSH1121", bad)
    _click(solved, "button", "PH1120E")
    restored = _app(_token(solved))
    assert not restored.exception
    assert _codes(restored) == _codes(solved)
    assert _in_schedule(restored) == ["SSH1121", "IT2030"]


def test_changing_settings_keeps_the_schedule(solved):
    before = _codes(solved)
    solved.slider(key="credits").set_value((9, 20)).run()
    assert _codes(solved) == before and "Ít hơn số tín chỉ đã chọn: 8/9" in _warnings(solved)
    assert _codes(_app(_token(solved))) == before


def test_class_missing_from_a_shared_schedule_warns():
    from schedule_alloc.webstate import CoursePick, UIState, encode
    at = _app(encode(UIState(semester="20261", courses=[CoursePick("SSH1121")], chosen=["999999"])))
    assert not at.exception
    assert "999999" in _warnings(at) and "Thiếu môn bắt buộc: SSH1121" in _warnings(at)


def test_link_from_before_the_preferences_were_removed_opens():
    old = {"semester": "20261", "courses": [{"course_id": "IT2030", "required": True, "pinned": []}],
           "early_level": 3, "target_count": 5, "custom_weights": None, "v": 1}
    at = _app(base64.urlsafe_b64encode(zlib.compress(json.dumps(old).encode())).decode().rstrip("="))
    assert not at.exception and at.session_state.courses == ["IT2030"]


def _has_footer(at):
    return any("mailto:" in getattr(e.proto, "url", "") for e in at.main if hasattr(e, "proto"))


def test_footer_is_on_every_page(picked):
    assert _has_footer(_app()) and _has_footer(picked)
    _block(picked, *[(f"Thứ {d}", "00:00:00.000", "23:55:00.000") for d in range(2, 8)])
    picked.button(key="solve").click().run()  # no schedule
    assert picked.error and _has_footer(picked)
    _block(picked)  # no blocked times again
    picked.button(key="solve").click().run()
    assert _codes(picked) and _has_footer(picked)


def test_too_few_credits_still_arranges_the_classes(picked):
    days = _days(picked)
    _block(picked, *[(f"Thứ {d[1]}", "00:00:00.000", "23:55:00.000") for d in sorted(days)[:1]])
    picked.button(key="solve").click().run()  # 8 credits < default minimum 14
    assert not picked.exception and not picked.error
    assert "Ít hơn số tín chỉ đã chọn: 8/14" in _warnings(picked)
    assert "giờ bận" not in _warnings(picked)
    assert set(_in_schedule(picked)) == set(COURSES)


def test_infeasible_explains_why(picked):
    _block(picked, *[(f"Thứ {d}", "00:00:00.000", "23:55:00.000") for d in range(2, 8)])
    picked.button(key="solve").click().run()
    assert "Không có lịch nào thỏa mãn" in _errors(picked)
    assert "Giờ bận" in _errors(picked)


def test_state_survives_a_shared_link(picked):
    picked.slider(key="credits").set_value((9, 18)).run()
    _tick(picked, "Bắt buộc", "PH1120E", False)
    restored = _app(_token(picked))
    assert restored.session_state.courses == COURSES
    assert restored.slider(key="credits").value == (9, 18)
    assert restored.session_state["req::PH1120E"] is False
    assert _codes(restored) == _codes(picked)


def test_no_course_panels(picked):
    assert not picked.main.expander and not picked.toggle and not picked.main.multiselect


def test_search_box_only_adds(picked):
    assert picked.session_state.courses == COURSES  # in the order they were added
    box = picked.selectbox(key="add")
    assert box.value is None
    assert not {o.split(" ")[0] for o in box.options} & set(COURSES)


def test_x_removes_a_course_and_its_settings(picked):
    _tick(picked, "Bắt buộc", "PH1120E", False)
    _click(picked, "button", "PH1120E")
    assert not picked.exception
    assert picked.session_state.courses == ["SSH1121", "IT2030"]
    _add(picked, "PH1120E")
    assert picked.session_state["req::PH1120E"] is True


def test_bad_link_opens_the_saved_schedule(picked):
    at = _link("garbage!!", saved=_token(picked))
    assert not at.exception and not at.session_state.viewing
    assert at.session_state.courses == COURSES and _address(at) is None


def test_bad_saved_schedule_falls_back_to_defaults():
    at = _app("garbage!!")
    assert not at.exception
    assert at.session_state.courses == []


def test_pin_missing_after_timetable_update_warns():
    from schedule_alloc.webstate import CoursePick, UIState, encode
    token = encode(UIState(semester="20261", courses=[CoursePick("SSH1121", pinned=["999999"])]))
    at = _app(token)
    assert not at.exception
    assert any("999999" in w.value for w in at.warning)
    assert at.session_state["pin::SSH1121"] == []


def test_closed_class_is_usable_with_a_warning():
    from schedule_alloc import catalog, timetable
    from schedule_alloc.webstate import CoursePick, UIState, encode
    tt = timetable.load(catalog.get_semester("20261").timetable_path)
    course, sec = next((c, s) for c in tt.courses.values() for s in c.sections
                       if s.closed and s.intervals)
    at = _app(encode(UIState(semester="20261", chosen=[sec.class_id], courses=[CoursePick(course.course_id)])))
    assert not at.exception and sec.class_id in _codes(at)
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


def test_shortcuts_are_only_in_their_dialog(picked):
    picked.button(key="shortcuts").click().run()
    text = "\n".join(m.value for m in picked.markdown)
    assert "Hoàn tác" in text and "`Ctrl` `Z`" in text


def _tour(at):
    return _component(at, "page_keys")[1]


def test_guide_button_starts_the_tour():
    at = _app()
    assert _tour(at)["tour"] == 0  # the browser starts it on a first visit by itself
    at.button(key="guide").click().run()
    assert _tour(at)["tour"] == 1
    assert [s["target"] for s in _tour(at)["steps"]][:3] == ["sidebar", ".st-key-prefs", ".st-key-add"]


def _keys(node):
    """The keys of all widgets and containers on the page."""
    keys = {getattr(node, "key", None)}
    block = getattr(getattr(node, "proto", None), "id", "") or ""
    keys.add(block.rpartition("-")[2])  # a keyed container's id ends with its key
    for child in getattr(node, "children", {}).values():
        keys |= _keys(child)
    return keys - {None, ""}


def test_tour_targets_exist(solved):
    """The tour finds its targets by st-key- classes: renaming a key would break a step."""
    steps = _tour(solved)["steps"]
    targets = {m for s in steps for m in re.findall(r"\.st-key-([\w-]+)", s["target"])}
    assert targets <= _keys(solved._tree), targets - _keys(solved._tree)
    assert "wait" not in next(s for s in steps if s["target"] == ".st-key-solve")  # solved: no forced re-solve
    assert "wait" in next(s for s in _tour(_app())["steps"] if s["target"] == ".st-key-solve")


def test_undo_and_redo(solved):
    codes = _codes(solved)
    _tick(solved, "Ghim", "SSH1121", True, kind="BT")
    _click(solved, "button", "IT2030")
    assert solved.session_state.courses == ["SSH1121", "PH1120E"]
    solved.button(key="undo").click().run()
    assert solved.session_state.courses == COURSES and _codes(solved) == codes
    assert solved.session_state["pin::SSH1121"]  # the pin stays: it was an earlier change
    solved.button(key="undo").click().run()
    assert solved.session_state["pin::SSH1121"] == []
    solved.button(key="redo").click().run()
    solved.button(key="redo").click().run()
    assert solved.session_state.courses == ["SSH1121", "PH1120E"] and solved.session_state["pin::SSH1121"]
    assert solved.button(key="redo").disabled


def test_solving_can_be_undone():
    at = _app()
    assert at.button(key="undo").disabled and at.button(key="redo").disabled
    for cid in COURSES:
        _add(at, cid)
    _tick(at, "Bắt buộc", "IT2030", False)
    before = _codes(at)
    at.slider(key="credits").set_value((8, 20)).run()
    at.button(key="solve").click().run()
    assert not at.button(key="undo").disabled  # in the same run as the solve
    at.button(key="undo").click().run()
    assert _codes(at) == before and not at.session_state.solved
    at.button(key="undo").click().run()  # the tick
    assert at.session_state["req::IT2030"]


def _block(at, *rows):
    """Add rows to Giờ bận as the browser sends them: times as text."""
    editor = next(d for d in at.sidebar.dataframe if re.search(r"-blocked_editor_\d+$", d.proto.id))
    edits = {"edited_rows": {}, "deleted_rows": [],
             "added_rows": [{"Ngày": day, "Từ": start, "Đến": end} for day, start, end in rows]}
    return _send(at, id=editor.proto.id, string_value=json.dumps(edits))


def _blocked(at):
    from schedule_alloc.webstate import decode
    return decode(_token(at)).blocked


def _days(at):
    table = _table(at)
    return set(table["Thứ"].dropna())


def test_blocked_time_added_to_an_empty_table(solved):
    _block(solved, ("Thứ 2", "02:48:00.000", "11:48:00.000"))
    assert not solved.exception
    assert _blocked(solved) == [(2, 168, 708)]


def test_blocked_time_survives_a_shared_link(solved):
    _block(solved, ("Thứ 3", "13:00:00.000", "17:30:00.000"))
    restored = _app(_token(solved))
    assert not restored.exception
    assert _blocked(restored) == [(3, 780, 1050)]
    _block(restored, ("Thứ 4", "07:00:00.000", "09:00:00.000"))  # the table didn't start empty
    assert not restored.exception
    assert _blocked(restored) == [(3, 780, 1050), (4, 420, 540)]


def test_blocked_time_ending_before_it_starts_is_skipped(solved):
    _block(solved, ("Thứ 2", "11:00:00.000", "09:00:00.000"))
    assert not solved.exception
    assert "Bỏ qua giờ bận Thứ 2 11:00-09:00" in _warnings(solved)
    assert _blocked(solved) == []


def test_unfinished_blocked_row_is_ignored(solved):
    _block(solved, ("Thứ 2", "08:00:00.000", None), (None, None, None))
    assert not solved.exception
    assert _blocked(solved) == []


def test_adding_a_course_avoids_blocked_times():
    at = _app()
    _add(at, "IT2030")
    days = _days(at)  # {"T2", ...}
    _click(at, "button", "IT2030")
    _block(at, *[(f"Thứ {d[1]}", "00:00:00.000", "23:55:00.000") for d in days])
    _add(at, "IT2030")
    assert not at.exception
    assert _days(at) and not _days(at) & days


def test_solver_avoids_a_blocked_day(solved):
    day = sorted(_days(solved))[0]  # "T2"
    _block(solved, (f"Thứ {day[1]}", "00:00:00.000", "23:55:00.000"))
    solved.button(key="solve").click().run()
    assert not solved.exception
    assert day not in _days(solved)


def test_scheduling_choices_and_their_defaults(picked):
    assert not picked.expander  # the sidebar folds away by itself
    values = {k: picked.session_state[k] for k in ("pref_days", "pref_session", "pref_early", "pref_late",
                                                   "pref_lunch", "pref_idle", "pref_long", "pref_pe", "pref_free")}
    assert values == {"pref_days": "few", "pref_session": "any", "pref_early": 505, "pref_late": 950,
                      "pref_lunch": True, "pref_idle": True, "pref_long": False, "pref_pe": True, "pref_free": []}
    assert picked.radio(key="pref_session").options == [
        "Sao cũng được", "Buổi sáng", "Buổi chiều", "Cùng một buổi mỗi ngày"]
    assert picked.selectbox(key="pref_early").options == ["Sao cũng được", "07:30", "08:25", "09:20", "10:15"]
    assert picked.selectbox(key="pref_late").options == ["Sao cũng được", "14:55", "15:50", "16:45", "17:30"]


def _morning_minutes(at):
    from schedule_alloc import catalog, timetable
    tt = timetable.load(catalog.get_semester("20261").timetable_path)
    sections = {s.class_id: s for c in tt.courses.values() for s in c.sections}
    ids = at.session_state.chosen
    return sum((iv.day_end - iv.day_start) * len(iv.weeks)
               for cid in ids for iv in sections[cid].intervals if iv.day_start < 720)


def test_session_choice_moves_the_schedule(picked):
    picked.slider(key="credits").set_value((8, 20)).run()
    minutes = {}
    for session in ("morning", "afternoon"):
        picked.radio(key="pref_session").set_value(session).run()
        picked.button(key="solve").click().run()
        assert not picked.exception and not _errors(picked)
        minutes[session] = _morning_minutes(picked)
    assert minutes["afternoon"] < minutes["morning"]


def test_choices_survive_a_shared_link(picked):
    picked.radio(key="pref_days").set_value("spread").run()
    picked.selectbox(key="pref_early").set_value(None).run()
    picked.checkbox(key="pref_lunch").uncheck().run()
    picked.multiselect(key="pref_free").set_value([7]).run()
    restored = _app(_token(picked))
    assert not restored.exception
    assert (restored.session_state.pref_days, restored.session_state.pref_early,
            restored.session_state.pref_lunch, restored.session_state.pref_free) == ("spread", None, False, [7])
    assert restored.session_state.pref_session == "any"  # untouched: the default


# --- the saved schedule and shared links ---------------------------------------------

def _mine():
    """Another schedule, saved in the browser."""
    at = _app()
    _add(at, "IT2030")
    return _token(at)


def test_the_schedule_is_saved_and_reopens(solved):
    assert _address(solved) is None  # your own: the plain address
    assert _tour(solved)["save"] == _token(solved) and _tour(solved)["cookie"] == "lich"
    restored = _app(_token(solved))
    assert not restored.exception and not restored.session_state.viewing
    assert _codes(restored) == _codes(solved) and restored.session_state.courses == COURSES
    assert restored.button(key="undo").disabled  # the history isn't saved


def test_a_shared_link_is_read_only(solved):
    link, mine = _token(solved), _mine()
    at = _link(link, saved=mine)
    assert not at.exception and at.session_state.viewing
    assert _codes(at) == _codes(solved) and _address(at) == link
    assert _token(at) == mine and _tour(at)["save"] is None  # yours stays saved
    assert at.selectbox(key="add").disabled and at.button(key="solve").disabled
    assert at.slider(key="credits").disabled and at.selectbox(key="semester").disabled
    assert all(r.disabled for r in at.radio) and all(c.disabled for c in at.checkbox)
    assert at.button(key="undo").disabled and at.button(key="redo").disabled
    table = _table(at)
    assert "pencil" not in table and "button" not in table
    assert set(table["Bắt buộc"].dropna()) == {True}
    assert 'act="edit"' not in _grid_html(at) and 'act="remove"' not in _grid_html(at)
    assert not [b for b in at.button if b.key == "start_over"]
    assert {"link": f"?s={link}"} in _copy_boxes(at)  # Chia sẻ works here too
    assert all("wait" not in s for s in _tour(at)["steps"])


def test_using_a_shared_schedule_makes_it_yours(solved):
    link = _token(solved)
    at = _link(link, saved=_mine())
    at.button(key="use_shared").click().run()
    assert at.session_state.viewing  # asked first: yours would be replaced
    assert "Lịch đang lưu của bạn sẽ được thay bằng lịch này." in "\n".join(m.value for m in at.markdown)
    at.button(key="confirm_shared").click().run()
    assert not at.session_state.viewing and _address(at) is None
    assert _tour(at)["save"] == _token(at) and decode_courses(_token(at)) == COURSES
    assert at.button(key="undo").disabled
    _click(at, "button", "IT2030")  # editing works again
    assert at.session_state.courses == ["SSH1121", "PH1120E"] and not at.button(key="undo").disabled


def test_using_a_shared_schedule_can_be_cancelled(solved):
    mine = _mine()
    at = _link(_token(solved), saved=mine)
    at.button(key="use_shared").click().run()
    at.button(key="cancel_shared").click().run()
    assert not at.exception and at.session_state.viewing and _token(at) == mine
    assert not [b for b in at.button if b.key == "confirm_shared"]  # the dialog is closed


def test_nothing_saved_uses_a_shared_schedule_at_once(solved):
    at = _link(_token(solved))
    at.button(key="use_shared").click().run()
    assert not at.session_state.viewing and at.session_state.courses == COURSES


def test_back_to_your_own_schedule(solved):
    mine = _mine()
    at = _link(_token(solved), saved=mine)
    at.button(key="back_to_mine").click().run()
    assert not at.exception and not at.session_state.viewing and _address(at) is None
    assert at.session_state.courses == ["IT2030"] and _token(at) == mine
    assert at.button(key="undo").disabled and at.button(key="redo").disabled
    assert not at.slider(key="credits").disabled


def test_every_link_opens_read_only(solved):
    t = _token(solved)
    at = _link(t, saved=t)  # even one of your own schedule
    assert at.session_state.viewing
    assert {"use_shared", "back_to_mine"} <= {b.key for b in at.button}
    first = _link(t)  # nothing saved in this browser yet
    assert first.session_state.viewing and "back_to_mine" not in {b.key for b in first.button}


def test_start_over_can_be_undone(solved):
    codes = _codes(solved)
    solved.button(key="start_over").click().run()
    assert solved.session_state.courses == [] and decode_courses(_token(solved)) == []
    assert solved.session_state.credits == (8, 20)  # the settings stay
    solved.button(key="undo").click().run()
    assert solved.session_state.courses == COURSES and _codes(solved) == codes


def test_an_undo_is_saved(solved):
    _click(solved, "button", "IT2030")
    assert decode_courses(_token(solved)) == ["SSH1121", "PH1120E"]
    solved.button(key="undo").click().run()
    assert decode_courses(_token(solved)) == COURSES


def test_a_saved_file_opens_read_only(solved):
    from schedule_alloc.webstate import decode, to_json
    assert not solved.get("download_button")[0].proto.disabled
    file = to_json(decode(_token(solved))).encode()
    at = _app(_mine())
    at.button(key="open").click().run()
    at.file_uploader(key="open_file").upload("lich-hoc-20261.json", file, "application/json").run()
    assert not at.exception and at.session_state.viewing
    assert at.session_state.courses == COURSES and _codes(at) == _codes(solved)
    assert _address(at) == at.session_state.link


def test_a_bad_file_is_refused(picked):
    picked.button(key="open").click().run()
    picked.file_uploader(key="open_file").upload("x.json", b"not json", "application/json").run()
    assert "Không đọc được file này." in _errors(picked)
    assert not picked.session_state.viewing and picked.session_state.courses == COURSES


def decode_courses(token):
    from schedule_alloc.webstate import decode
    return [c.course_id for c in decode(token).courses]


def test_share_is_a_button_by_the_title():
    at = _app()
    assert not [b for b in _copy_boxes(at) if "link" in b]  # nothing to share yet
    _add(at, "IT2030")  # fitted in at once: a schedule
    title_row = next(b for b in at.main.children.values()
                     if any(getattr(c, "type", "") == "title" for c in getattr(b, "children", {}).values()))
    assert any("-share" in (getattr(c.proto, "id", "") or "") for c in title_row.children.values())
    assert {"link": f"?s={_token(at)}"} in _copy_boxes(at)
