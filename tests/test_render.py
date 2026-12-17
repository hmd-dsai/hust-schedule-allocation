"""The weekly HTML grid: sized to the schedule, readable class tags."""
import re

from schedule_alloc import render
from schedule_alloc.models import Course, Interval, Schedule, Section, SelectedCourse


def _iv(dotw, start, end, weeks=(2, 3)):
    return Interval(dotw=dotw, day_start=start, day_end=end, room="D9-205", weeks=weeks)


def _html(*intervals, name="Giải tích <I>", type="LT+BT", **kwargs):
    sec = Section(class_id="1001", type=type, attached_class_id=None, intervals=intervals)
    course = Course("AA1000", name, name, 3, (sec,))
    selected = [SelectedCourse(course, True, (sec,))]
    return render.to_html([Schedule(("1001",), 0)], selected, **kwargs)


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


def test_titles_can_be_left_out():
    assert "Lựa chọn 1" in _html(_iv(2, 500, 600))
    assert "Lựa chọn" not in _html(_iv(2, 500, 600), titles=False)
