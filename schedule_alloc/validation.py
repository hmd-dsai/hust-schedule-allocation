"""Explaining timetable data problems, and comparing two versions of a file.

timetable.py finds and records the problems (as Issues); this module says
them in words and picks out the ones that matter for a course or a schedule.
"""
from __future__ import annotations

from .models import TIMED_TYPES, Course, Issue, Schedule, Section, SelectedCourse, Timetable

# code -> (Vietnamese, English). {c} course, {ids} class IDs, {d} detail.
_TEXT = {
    # the whole file is unusable
    "unsupported_format": ("chỉ nhận file .xlsx hoặc .csv", "only .xlsx and .csv files are supported"),
    "unreadable_file": ("file bị hỏng hoặc sai định dạng", "the file is damaged or not in its stated format ({d})"),
    "no_header": ("không thấy dòng tiêu đề có cột Mã_lớp / Mã_HP", "no header row with a Mã_lớp / Mã_HP column"),
    "missing_columns": ("thiếu cột: {d}", "missing columns: {d}"),
    "mixed_semesters": ("file chứa nhiều kỳ: {d}", "the file mixes several semesters: {d}"),
    "wrong_semester": ("file không đúng kỳ ({d})", "the file is for another semester ({d})"),
    "empty": ("file không có lớp nào", "the file has no classes"),
    "too_many_bad": ("quá nhiều lớp có thời gian không đọc được ({d}), có thể HUST đã đổi định dạng file",
                     "too many classes have unreadable times ({d}); the file format may have changed"),
    # repaired or left out
    "cancelled": ("{c}: đã loại lớp bị huỷ {ids}", "{c}: left out cancelled classes {ids}"),
    "bad_time": ("{c}: đã loại lớp {ids} vì thời gian không hợp lệ ({d})",
                 "{c}: left out class {ids}, its time makes no sense ({d})"),
    "merged_rooms": ("{c}: lớp {ids} học ở hai phòng cùng lúc, đã gộp thành một buổi",
                     "{c}: classes {ids} list one meeting in several rooms; merged"),
    "foreign_lecture": ("{c}: lớp {ids} học lý thuyết chung với môn khác, đã tính cả buổi lý thuyết đó",
                        "{c}: classes {ids} share another course's lecture; its meetings were added"),
    # usable, but the user should know
    "no_check_column": ("file không có cột {d}, nên không kiểm tra được lớp huỷ / thí nghiệm",
                        "the file has no {d} column, so cancelled classes / labs can't be checked"),
    "missing_lecture": ("{c}: không tìm thấy lớp lý thuyết của lớp {ids}. Lịch chưa tính buổi lý thuyết.",
                        "{c}: the lecture of class {ids} isn't in the timetable, so it isn't scheduled"),
    "missing_lab": ("{c}: môn này cần thí nghiệm nhưng TKB không có lớp thí nghiệm nào dùng được. Lịch chưa tính buổi thí nghiệm.",
                    "{c}: needs a lab, but the timetable has no usable lab class for it, so none is scheduled"),
    "untimed": ("{c}: lớp {ids} chưa có đủ giờ học, nên chưa kiểm tra được trùng giờ.",
                "{c}: class {ids} has no (complete) time yet, so clashes can't be checked"),
    "unclear_weeks": ("{c}: lớp {ids} có tuần học ghi sai trong TKB ({d}). Các tuần đó chưa được tính, hãy kiểm tra lại với HUST.",
                      "{c}: the timetable lists impossible weeks for class {ids} ({d}); those weeks aren't scheduled, check with HUST"),
    "untimed_skipped": ("{c}: bỏ qua {d} lớp chưa có giờ học. Ghim lớp nếu vẫn muốn chọn.",
                        "{c}: skipped {d} classes with no time yet; pin one to use it anyway"),
    "closed": ("{c}: lớp {ids} đã kết thúc đăng ký. Chỉ dùng được nếu bạn đã đăng ký lớp này.",
               "{c}: registration for class {ids} is closed; only usable if you're already in it"),
    "not_offered": ("{c}: không có lớp nào trong TKB kỳ {d}.", "{c}: no classes in the {d} timetable (typo, or not offered)."),
    "all_excluded": ("{c}: mọi lớp đều bị huỷ hoặc có thời gian không hợp lệ.",
                     "{c}: every class is cancelled or has an invalid time."),
    "bad_pin": ("{c}: không có lớp {ids}.", "{c}: class {ids} not found."),
    "excluded_pin": ("{c}: lớp {ids} đã bị huỷ hoặc có thời gian không hợp lệ.",
                     "{c}: class {ids} is cancelled or has an invalid time."),
    # from the solver
    "time_limit": ("Đã hết thời gian tìm kiếm, có thể còn lịch tốt hơn.",
                   "Hit the time limit; there may be a better schedule."),
    "credit_bounds": ("Số tín chỉ tối thiểu lớn hơn tối đa ({d}).",
                      "The minimum number of credits is above the maximum ({d})."),
    "only_lectures": ("{c}: TKB chỉ có lớp lý thuyết, không có lớp BT hay LT+BT để đăng ký.",
                      "{c}: the timetable only has lectures (LT), with no BT or LT+BT to register for."),
    # from editing a schedule by hand
    "missing_required": ("Thiếu môn bắt buộc: {c} {d}", "Missing required course: {c} {d}"),
    "clash": ("Trùng giờ: {d}", "Clash: {d}"),
    "in_blocked": ("{c}: lớp {ids} trùng giờ bận ({d})", "{c}: class {ids} is in a blocked time ({d})"),
    "credits_low": ("Ít hơn số tín chỉ đã chọn: {d}", "Below the chosen number of credits: {d}"),
    "credits_high": ("Nhiều hơn số tín chỉ đã chọn: {d}", "Above the chosen number of credits: {d}"),
    "too_few_credits": ("Không đủ tín chỉ tối thiểu để đăng ký: {d}", "Below the fewest credits HUST allows: {d}"),
    "too_many_credits": ("Vượt quá tín chỉ tối đa được đăng ký: {d}", "Above the most credits HUST allows: {d}"),
}
MAX_IDS = 8

# Registering is impossible. Everything else is a warning: unwise or incomplete,
# but HUST would accept it.
_ERRORS = {"clash", "too_few_credits", "too_many_credits"}


def is_error(issue: Issue) -> bool:
    return issue.code in _ERRORS


def describe(issue: Issue, lang: str = "en") -> str:
    ids = ", ".join(issue.class_ids[:MAX_IDS])
    if len(issue.class_ids) > MAX_IDS:
        ids += f" (+{len(issue.class_ids) - MAX_IDS})"
    text = _TEXT[issue.code][0 if lang == "vi" else 1]
    return text.format(c=issue.course_id, ids=ids, d=issue.detail)


def course_issues(course: Course) -> list[Issue]:
    """Gaps in the data for a course, whichever classes end up chosen."""
    if any(s.needs_lab for s in course.sections) and not course.tn_sections:
        return [Issue("missing_lab", course.course_id)]
    return []


def schedule_issues(schedule: Schedule, courses: list[SelectedCourse]) -> list[Issue]:
    """What to know before registering for this particular schedule."""
    chosen = set(schedule.class_ids)
    issues = []
    for crs in courses:
        picked = [s for s in crs.course.sections if s.class_id in chosen]
        for code, flagged in (
            ("closed", [s for s in picked if s.closed]),
            ("untimed", [s for s in picked if s.untimed and s.type in TIMED_TYPES]),
            ("missing_lecture", [s for s in picked if s.lecture_missing]),
        ):
            if flagged:
                issues.append(Issue(code, crs.course.course_id, tuple(s.class_id for s in flagged)))
        unclear = [s for s in picked if s.unclear_weeks]
        if unclear:
            issues.append(Issue("unclear_weeks", crs.course.course_id, tuple(s.class_id for s in unclear),
                                ", ".join(dict.fromkeys(s.unclear_weeks for s in unclear))))
    return issues


def compare(old: Timetable, new: Timetable) -> dict[str, list[tuple[str, str]]]:
    """What changed between two versions of a semester's file, as
    {kind: [(course_id, class_id), ...]}. A class counts once, under the
    change that matters most to someone who already picked it."""
    def index(tt: Timetable) -> dict[str, tuple[str, Section]]:
        return {s.class_id: (c.course_id, s) for c in tt.courses.values() for s in c.sections}

    def when(s: Section):
        return sorted((iv.dotw, iv.day_start, iv.day_end, iv.weeks) for iv in s.intervals)

    def where(s: Section):
        return sorted((iv.dotw, iv.day_start, iv.weeks, iv.room) for iv in s.intervals)

    a, b = index(old), index(new)
    cancelled = {cid for i in new.issues if i.code == "cancelled" for cid in i.class_ids}
    changes: dict[str, list[tuple[str, str]]] = {
        k: [] for k in ("added", "removed", "cancelled", "moved", "room", "closed", "reopened")}
    for cid, (course_id, _) in a.items():
        if cid not in b:
            changes["cancelled" if cid in cancelled else "removed"].append((course_id, cid))
    for cid, (course_id, sec) in b.items():
        if cid not in a:
            changes["added"].append((course_id, cid))
            continue
        before = a[cid][1]
        if when(before) != when(sec):
            changes["moved"].append((course_id, cid))
        elif before.closed != sec.closed:
            changes["closed" if sec.closed else "reopened"].append((course_id, cid))
        elif where(before) != where(sec):
            changes["room"].append((course_id, cid))
    return changes
