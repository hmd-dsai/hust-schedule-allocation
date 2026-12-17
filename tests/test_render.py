"""The weekly HTML grid: sized to the schedule, readable class tags."""
import re
from html import unescape

from schedule_alloc import editing, render
from schedule_alloc.models import Constraints, Course, Interval, Schedule, Section, SelectedCourse


def _iv(dotw, start, end, weeks=(2, 3)):
    return Interval(dotw=dotw, day_start=start, day_end=end, room="D9-205", weeks=weeks)


def _html(*intervals, name="Giải tích <I>", type="LT+BT"):
    sec = Section(class_id="1001", type=type, attached_class_id=None, intervals=intervals)
    course = Course("AA1000", name, name, 3, (sec,))
    selected = [SelectedCourse(course, True, (sec,))]
    return render.to_html(Schedule(("1001",)), selected)


def _px(html, cls):
    """[(top, height)] or [height] in pixels of the elements with this class."""
    style = re.findall(rf'class="{cls}(?: short)?" style="([^"]*)"', html)
    return [tuple(float(v) for v in re.findall(r"(?:top|height): ([\d.]+)px", s)) for s in style]


def _clock(minutes):
    return (minutes - render.GRID_START) * render.PX_PER_MIN


def test_day_classes_get_the_official_day_with_shaded_breaks():
    html = _html(_iv(2, 8 * 60 + 25, 10 * 60 + 5))
    ((height,),) = _px(html, "time-col")
    assert height == _clock(17 * 60 + 45) < 520  # fits one screen
    assert _px(html, "closed")[:3] == [
        (0, _clock(6 * 60 + 45)),
        (_clock(11 * 60 + 45), 45 * render.PX_PER_MIN),
        (_clock(17 * 60 + 30), 15 * render.PX_PER_MIN),
    ]
    # whole hours only, each with a line across the day columns
    assert re.findall(r'class="time-label"[^>]*>([^<]*)<', html) == [f"{h:02d}:00" for h in range(7, 18)]
    assert _px(html, "hour-line")[:11] == _px(html, "time-label")


def test_evening_class_extends_the_grid_unshaded():
    # in one week only, but the grid keeps the same size all semester
    html = _html(_iv(2, 500, 600, weeks=(2,)), _iv(3, 18 * 60, 20 * 60 + 10, weeks=(9,)))
    ((height,),) = _px(html, "time-col")
    assert height == _clock(20 * 60 + 30)
    assert max(top for top, _ in _px(html, "closed")) == _clock(11 * 60 + 45)
    for top, h in _px(html, "class-block"):
        assert top >= 0 and top + h <= height


def test_sunday_only_shown_when_used():
    assert "Chủ Nhật" not in _html(_iv(7, 500, 600))
    assert "Chủ Nhật" in _html(_iv(8, 500, 600))


def test_tag_puts_the_class_code_first_and_escapes_text():
    html = _html(_iv(2, 500, 600))
    tag = html[html.index('<div class="class-block'):]
    order = [tag.index(x, tag.index(">")) for x in ("1001", "Giải tích &lt;I&gt;", "AA1000", "D9-205")]
    assert order == sorted(order)
    assert "<I>" not in html


def test_lecture_code_is_muted():
    assert 'class="code lecture"' in _html(_iv(2, 500, 600), type="LT")
    assert 'class="code lecture"' not in _html(_iv(2, 500, 600), type="LT+BT")


def test_clashing_classes_are_marked_in_the_weeks_they_clash():
    def course(cid, *intervals):
        sec = Section(class_id=cid, type="LT+BT", attached_class_id=None, intervals=intervals)
        return SelectedCourse(Course(f"C{cid}", "x", "x", 3, (sec,)), True, (sec,))

    courses = [course("1", _iv(2, 500, 600, (2, 3))), course("2", _iv(2, 550, 650, (3, 4)), _iv(4, 500, 600)),
               course("3", _iv(2, 500, 600, (5,)))]
    html = render.to_html(Schedule(("1", "2", "3")), courses)
    tags = re.findall(r'<div class="class-block[^>]*>', html)
    assert [re.findall(r'data-clash="([^"]*)"', unescape(t).replace('"3"', "3")) for t in tags] \
        == [["{3: [0, 2]}"], ["{3: [1, 2]}"], [], []]  # week -> [lane, lanes]


def test_no_scores_or_option_numbers():
    html = _html(_iv(2, 500, 600))
    assert "điểm phạt" not in html and "Lựa chọn" not in html


# --- the editable grid ------------------------------------------------------------

def _grid(course_sections, chosen, choosing=None, pinned=(), **kwargs):
    courses = [SelectedCourse(Course(cid, f"Môn {cid}", "", 3, secs), True, secs) for cid, secs in course_sections.items()]
    if choosing:
        choosing = render.Choosing(*choosing, editing.options(courses, chosen, *choosing, Constraints(), pinned))
    return render.grid(Schedule(chosen), courses, editable=True, choosing=choosing, **kwargs).html


def _sec(cid, *intervals, type="LT+BT", attached=None, note=""):
    return Section(cid, type, attached, intervals, note)


def _slots(html):
    return [unescape(t) for t in re.findall(r'<button class="slot.*?</button>', html, re.S)]


def test_pencil_only_where_there_is_another_class():
    html = _grid({"AA": (_sec("1", _iv(2, 500, 600)), _sec("2", _iv(3, 500, 600))), "BB": (_sec("3", _iv(4, 500, 600)),)},
                 ("1", "3"))
    assert re.findall(r'data-act="edit" data-course="(\w+)"', html) == ["AA"]
    assert re.findall(r'data-act="remove" data-course="(\w+)"', html) == ["AA", "BB"]
    assert "<button data-act" not in _html(_iv(2, 500, 600))  # the CLI's file is read-only


def test_placeholders_for_every_other_time():
    html = _grid({"AA": (_sec("1", _iv(2, 500, 600)), _sec("2", _iv(3, 500, 600)), _sec("3", _iv(4, 500, 600)),
                         _sec("4", _iv(4, 500, 600), note="<b>")),
                  "BB": (_sec("5", _iv(3, 550, 650)),)},
                 ("1", "5"), choosing=("AA", "main"), pinned={"4"})
    clash, shared = _slots(html)
    assert 'class="slot clash"' in clash and "trùng BB" in clash and 'data-act="switch"' in clash
    assert 'class="slot"' in shared and "2 lớp" in shared and "data-act" not in shared  # opens the menu
    menu = html[html.index('<div class="menu"'):]
    assert re.findall(r'data-id="(\d)"', menu) == ["4", "3"]  # pinned first
    assert menu.count("Đã ghim") == 1 and "&lt;b&gt;" in menu
    assert "Đổi lớp <b>AA</b>" in html


def test_placeholder_of_an_exercise_class_includes_its_lecture():
    secs = (_sec("L1", _iv(2, 500, 600, (2, 4)), type="LT"), _sec("E1", _iv(2, 500, 600, (3, 5)), type="BT", attached="L1"),
            _sec("L2", _iv(3, 500, 600, (2, 4)), type="LT"), _sec("E2", _iv(3, 500, 600, (3, 5)), type="BT", attached="L2"),
            _sec("E3", _iv(5, 500, 600), type="BT", attached="L1"))
    mon, tue, thu = _slots(_grid({"AA": secs}, ("L1", "E1"), choosing=("AA", "main")))
    assert "slot here" in mon and "+1 lớp" in mon  # E3 has the same lecture as now
    assert "<b>E2</b> LT+BT" in tue and "tuần 2-5" in tue
    assert "<b>E3</b> BT" in thu


def test_grid_grows_to_fit_the_placeholders():
    secs = (_sec("1", _iv(2, 500, 600)), _sec("2", _iv(8, 18 * 60, 20 * 60)))
    html = _grid({"AA": secs}, ("1",), choosing=("AA", "main"))
    assert "Chủ Nhật" in html and "19:00" in html


def test_overlapping_placeholders_sit_side_by_side():
    assert render._lanes([(0, 10), (5, 15), (10, 20), (30, 40)]) == {
        (0, 10): (0, 2), (5, 15): (1, 2), (10, 20): (0, 2), (30, 40): (0, 1)}


def test_errors_and_warnings_are_counted():
    secs = {"AA": (_sec("1", _iv(2, 500, 600)),)}
    html = _grid(secs, ("1",), errors=["Lỗi <1>"], warnings=["w1", "w2"])
    counts = re.findall(r'<span class="(is-\w+)"><svg.*?</svg>(\d+)</span>', html)
    assert counts == [("is-error", "1"), ("is-warning", "2")]
    assert "Lỗi &lt;1&gt;" in html
    assert 'class="status"' not in _grid(secs, ("1",))
