import math

import pytest

import prep


class TestResolveWeeks:
    def test_ranges_and_singles(self):
        assert prep._resolve_weeks("2-4,6,8-9") == [2, 3, 4, 6, 8, 9]

    def test_dedupes_and_sorts(self):
        assert prep._resolve_weeks("5,3-5,1") == [1, 3, 4, 5]

    def test_academic_year_weeks(self):
        # 20262 uses academic-year numbering (22-41), not 1-18
        assert prep._resolve_weeks("22,25-27") == [22, 25, 26, 27]

    def test_single_int_value(self):
        # Excel cells with one week can arrive as a number, not a string
        assert prep._resolve_weeks(7) == [7]

    def test_missing_is_empty(self):
        assert prep._resolve_weeks(math.nan) == []

    def test_malformed_is_empty(self):
        assert prep._resolve_weeks("abc") == []


class TestResolveTime:
    def test_basic(self):
        # Thứ 3 = Tuesday -> offset 1 day from Monday
        r = prep._resolve_time("1505-1730", 3.0, "D9-101")
        assert r == {
            "dotw": 3,
            "dayStart": 15 * 60 + 5,
            "dayEnd": 17 * 60 + 30,
            "absStart": 1440 + 15 * 60 + 5,
            "absEnd": 1440 + 17 * 60 + 30,
            "room": "D9-101",
        }

    def test_monday_offset_zero(self):
        r = prep._resolve_time("0645-0815", 2, "TC-201")
        assert r["absStart"] == 6 * 60 + 45

    def test_missing_room(self):
        assert prep._resolve_time("0645-0815", 2, math.nan)["room"] == "N/A"

    @pytest.mark.parametrize("time_str,dotw", [(math.nan, 2), ("0645-0815", math.nan)])
    def test_missing_time_or_day(self, time_str, dotw):
        assert prep._resolve_time(time_str, dotw, "x") is None

    def test_malformed(self):
        assert prep._resolve_time("bad", 2, "x") is None
