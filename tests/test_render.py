"""The weekly HTML grid: sized to the schedule, readable class tags."""
import re
from datetime import date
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



def test_clashing_classes_are_marked_in_the_weeks_they_clash():
    def course(cid, *intervals):
        sec = Section(class_id=cid, type="LT+BT", attached_class_id=None, intervals=intervals)
        return SelectedCourse(Course(f"C{cid}", "x", "x", 3, (sec,)), True, (sec,))

    courses = [course("1", _iv(2, 500, 600, (2, 3))), course("2", _iv(2, 550, 650, (3, 4)), _iv(4, 500, 600)),
               course("3", _iv(2, 500, 600, (5,)))]
    html = render.to_html(Schedule(("1", "2", "3")), courses)
    tags = re.findall(r'<div class="class-block[^>]*data-weeks[^>]*>', html)  # the weekly view's
    assert [re.findall(r'data-clash="([^"]*)"', unescape(t).replace('"3"', "3")) for t in tags] \
        == [["{3: [0, 2]}"], ["{3: [1, 2]}"], [], []]  # week -> [lane, lanes]


def _whole_term_tags(html):
    return [unescape(t) for t in re.findall(r'<div class="class-block[^"]* all.*?</div></div>', html, re.S)]


def test_whole_term_shows_each_class_once_with_its_weeks():
    # the same class in two rooms on different weeks: one tag, both rooms
    html = _html(_iv(2, 500, 600, (2, 3)), Interval(2, 500, 600, "D3-101", (5, 6, 7)))
    (tag,) = _whole_term_tags(html)
    assert "tuần 2-3,5-7" in tag and "D9-205 / D3-101" in tag
    assert "data-weeks" not in tag and "--lane: 0; --lanes: 1;" in tag
    assert 'class="view-week"' in html and 'class="view-all"' in html


def test_whole_term_puts_classes_of_different_weeks_side_by_side():
    def course(cid, *intervals, type="LT+BT"):
        sec = Section(class_id=cid, type=type, attached_class_id=None, intervals=intervals)
        return SelectedCourse(Course(f"C{cid}", "x", "x", 3, (sec,)), True, (sec,))

    # 1 and 2 alternate weeks; 3 meets in week 3 too, so it clashes with 2 only
    courses = [course("2", _iv(2, 500, 600, (3, 5))), course("1", _iv(2, 500, 600, (2, 4))),
               course("3", _iv(2, 550, 650, (3,))), course("4", _iv(2, 700, 800))]
    tags = _whole_term_tags(render.to_html(Schedule(("1", "2", "3", "4")), courses))
    assert [(re.search(r"<b>(\d)</b>", t)[1], re.search(r"--lane: (\d); --lanes: (\d)", t).groups(), " clash" in t)
            for t in tags] == [("1", ("0", "3"), False), ("2", ("1", "3"), True), ("3", ("2", "3"), True),
                               ("4", ("0", "1"), False)]  # earliest weeks on the left


def test_no_scores_or_option_numbers():
    html = _html(_iv(2, 500, 600))
    assert "điểm phạt" not in html and "Lựa chọn" not in html


# --- the editable grid ------------------------------------------------------------

def _grid(course_sections, chosen, choosing=None, pinned=(), **kwargs):
    courses = [SelectedCourse(Course(cid, f"Môn {cid}", "", 3, secs), True, secs) for cid, secs in course_sections.items()]
    if choosing:
        choosing = render.Choosing(*choosing, editing.options(courses, chosen, *choosing, Constraints(), pinned))
    return render.grid(Schedule(chosen), courses, editable=True, choosing=choosing, pinned=set(pinned), **kwargs).html


def _sec(cid, *intervals, type="LT+BT", attached=None, note=""):
    return Section(cid, type, attached, intervals, note)


def _slots(html):
    return [unescape(t) for t in re.findall(r'<button class="slot.*?</button>', html, re.S)]


def test_pencil_only_where_there_is_another_class():
    html = _grid({"AA": (_sec("1", _iv(2, 500, 600)), _sec("2", _iv(3, 500, 600))), "BB": (_sec("3", _iv(4, 500, 600)),)},
                 ("1", "3"))
    # each class is drawn twice: in the weekly view and in Cả kỳ
    assert re.findall(r'data-act="edit" data-course="(\w+)"', html) == ["AA"] * 2
    assert re.findall(r'data-act="remove" data-course="(\w+)"', html) == ["AA", "AA", "BB", "BB"]
    assert "<button data-act" not in _html(_iv(2, 500, 600))  # the CLI's file is read-only


def test_pinned_classes_have_a_pin():
    html = _grid({"AA": (_sec("1", _iv(2, 500, 600)),), "BB": (_sec("2", _iv(3, 500, 600)),)}, ("1", "2"), pinned={"2"})
    pinned = re.findall(r'<div class="class-block[^"]* pinned".*?<b>(\d)</b>', html, re.S)
    assert pinned == ["2", "2"] and html.count('class="pin-mark"') == 2  # in both views
    buttons = re.findall(r'data-act="pin" data-course="(\w+)" data-id="(\d)" title="([^"]+)"', html)
    assert buttons == [("AA", "1", "Ghim")] * 2 + [("BB", "2", "Bỏ ghim")] * 2
    assert html.count('mask="url(#unpin-gap)"') == 2 and html.count('<mask id="unpin-gap"') == 1


def test_a_lecture_has_the_pencil_and_x_but_no_pin():
    secs = (_sec("L1", _iv(2, 500, 600), type="LT"), _sec("E1", _iv(3, 500, 600), type="BT", attached="L1"),
            _sec("E2", _iv(4, 500, 600), type="BT", attached="L1"))
    html = _grid({"AA": secs}, ("L1", "E1"))
    monday = html.split('<div class="day-col">')[1]  # the lecture's day
    assert "<b>L1</b>" in monday and set(re.findall(r'data-act="(\w+)"', monday)) == {"edit", "remove"}
    assert set(re.findall(r'data-act="(\w+)"', html.split('<div class="day-col">')[2])) == {"pin", "edit", "remove"}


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


def _calendar(html):
    """{month: [(week, [(date, day, has a dot, in another month)])]} of the week calendar's
    pages; greyed weeks outside the term have week None."""
    picker = html[html.index('<div class="picker"'):]
    pages = [(re.match(r'(?: data-title="([^"]*)")?>', p)[1], p) for p in picker.split('<div class="picker-page"')[1:]]
    return {title: [(week or None, [(d, text, bool(dot), bool(other)) for other, dot, d, text in re.findall(
        r'<span class="day( other)?( busy)?" data-date="([\d-]+)"><span>([^<]*)</span>', row)])
        for week, row in re.findall(r'<(?:button|div) class="picker-row(?: off)?"(?: data-week="(\d+)")?>(.*?)</(?:button|div)>',
                                    page.split("</div></div>")[0] + "</div>")]
        for title, page in pages}


def test_week_calendar_has_a_row_per_week_and_marks_days_with_classes():
    secs = {"AA": (_sec("1", _iv(2, 500, 600, (2, 4)), _iv(5, 500, 600, (3,))),)}
    html = _grid(secs, ("1",), week_1_start=date(2026, 8, 31))  # Monday of week 1
    (title, rows), = _calendar(html).items()
    # the whole month: weeks 1 and 5 are outside the term, greyed
    assert title == "Tháng 9/2026" and [w for w, _ in rows] == [None, "2", "3", "4", None]
    assert rows[1][1][:2] == [("2026-09-07", "7", True, False), ("2026-09-08", "8", False, False)]
    assert [day for _, days in rows for day, _, dot, _ in days if dot] == ["2026-09-07", "2026-09-17", "2026-09-21"]
    # other months' days fill the first and last week, greyed
    assert [(text, other) for _, text, _, other in rows[0][1][:2]] == [("31", True), ("1", False)]
    assert [text for _, text, _, other in rows[-1][1] if other] == ["1", "2", "3", "4"]
    assert 'class="picker-top"' not in html  # one month: no arrows


def test_week_calendar_shows_a_month_at_a_time():
    secs = {"AA": (_sec("1", _iv(2, 500, 600, (2, 4))),)}
    html = _grid(secs, ("1",), week_1_start=date(2026, 9, 7))
    cal = _calendar(html)
    assert list(cal) == ["Tháng 9/2026", "Tháng 10/2026"]
    assert 'class="picker-prev"' in html and 'class="picker-next"' in html
    # week 4 is 28/9 - 4/10: a row in each month, either goes to it, the dot on 28/9 in both
    sep, oct = cal["Tháng 9/2026"], cal["Tháng 10/2026"]
    assert [w for w, _ in sep] == [None, None, "2", "3", "4"] and [w for w, _ in oct] == ["4", None, None, None, None]
    assert [(t, dot, other) for _, t, dot, other in sep[-1][1]] == [
        ("28", True, False), ("29", False, False), ("30", False, False),
        ("1", False, True), ("2", False, True), ("3", False, True), ("4", False, True)]
    assert [(t, dot, other) for _, t, dot, other in oct[0][1]][:4] == [
        ("28", True, True), ("29", False, True), ("30", False, True), ("1", False, False)]
    # 1-6/9 is before week 1: no week number. Week 1 is before the term, October goes on to week 8
    off = re.findall(r'<div class="picker-row off"><span class="num">(\d*)</span>', html)
    assert off == ["", "1", "5", "6", "7", "8"]


def test_term_label_and_whole_term_first():
    secs = {"AA": (_sec("1", _iv(2, 500, 600, (2, 4))),)}
    html = _grid(secs, ("1",), week_1_start=date(2026, 8, 31), semester="20261")
    assert '<span class="term">Kỳ 20261</span>' in html
    assert html.index('class="view-all"') < html.index('class="view-week"')
    assert 'class="term"' not in _grid(secs, ("1",))


def test_day_columns_get_the_dates_of_each_week():
    sec = _sec("1", _iv(2, 500, 600, (2,)))
    courses = [SelectedCourse(Course("AA", "x", "", 3, (sec,)), True, (sec,))]
    g = render.grid(Schedule(("1",)), courses, date(2026, 8, 31))
    assert g.weeks["dates"][2][:2] == ["07/09", "08/09"]  # filled in by grid.js for the week shown
    assert re.findall(r'<span class="date" data-day="(\d)">', g.html) == ["0", "1", "2", "3", "4", "5"]
    assert render.grid(Schedule(("1",)), courses).weeks["dates"] == {}


def test_errors_and_warnings_are_counted():
    secs = {"AA": (_sec("1", _iv(2, 500, 600)),)}
    html = _grid(secs, ("1",), errors=["Lỗi <1>"], warnings=["w1", "w2"])
    counts = re.findall(r'<span class="(is-\w+)"><svg.*?</svg>(\d+)</span>', html)
    assert counts == [("is-error", "1"), ("is-warning", "2")]
    assert "Lỗi &lt;1&gt;" in html
    assert 'class="status"' not in _grid(secs, ("1",))
