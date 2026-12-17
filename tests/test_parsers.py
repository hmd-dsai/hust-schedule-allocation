import math

import pytest

from schedule_alloc.models import Interval
from schedule_alloc.timetable import parse_time, parse_weeks


class TestResolveWeeks:
    def test_ranges_and_singles(self):
        assert parse_weeks("2-4,6,8-9") == (2, 3, 4, 6, 8, 9)

    def test_dedupes_and_sorts(self):
        assert parse_weeks("5,3-5,1") == (1, 3, 4, 5)

    def test_academic_year_weeks(self):
        # 20262 uses academic-year numbering (22-41), not 1-18
        assert parse_weeks("22,25-27") == (22, 25, 26, 27)

    def test_single_int_value(self):
        # Excel cells with one week can arrive as a number, not a string
        assert parse_weeks(7) == (7,)

    def test_float_cell(self):
        assert parse_weeks(7.0) == (7,)

    def test_trailing_comma(self):
        assert parse_weeks("4,7,11,13,") == (4, 7, 11, 13)

    def test_dot_separator(self):
        assert parse_weeks("11.13") == (11, 13)

    def test_spaces(self):
        assert parse_weeks("8, 12, 16") == (8, 12, 16)

    def test_missing_is_empty(self):
        assert parse_weeks(math.nan) == ()

    def test_malformed_is_empty(self):
        assert parse_weeks("abc") == ()


class TestResolveTime:
    def test_basic(self):
        # Thứ 3 = Tuesday -> offset 1 day from Monday
        r = parse_time("1505-1730", 3.0, "D9-101")
        assert r == Interval(dotw=3, day_start=15 * 60 + 5, day_end=17 * 60 + 30,
                             room="D9-101", weeks=())
        assert (r.abs_start, r.abs_end) == (1440 + 15 * 60 + 5, 1440 + 17 * 60 + 30)

    def test_monday_offset_zero(self):
        r = parse_time("0645-0815", 2, "TC-201")
        assert r.abs_start == 6 * 60 + 45

    def test_missing_room(self):
        assert parse_time("0645-0815", 2, math.nan).room == "N/A"

    @pytest.mark.parametrize("time_str,dotw", [(math.nan, 2), ("0645-0815", math.nan)])
    def test_missing_time_or_day(self, time_str, dotw):
        assert parse_time(time_str, dotw, "x") is None

    def test_malformed(self):
        assert parse_time("bad", 2, "x") is None
