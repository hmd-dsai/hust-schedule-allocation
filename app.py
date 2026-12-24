"""Streamlit web app: pick courses, get the best clash-free schedule, then edit it.

    streamlit run app.py

All choices live in the URL (?s=...), so a page can be bookmarked or sent to
a friend. The core logic is in schedule_alloc/; this file is only the UI.
"""
from __future__ import annotations

import functools
import io
import os
import re
from dataclasses import dataclass
from datetime import date, time
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import streamlit as st

from schedule_alloc import catalog, editing, render, selection, solver, timetable
from schedule_alloc.fmt import describe_meetings, format_day, format_weeks, mins_to_time, weekly_meetings
from schedule_alloc.models import (
    LT, MAX_CREDITS, MIN_CREDITS, Conflict, Course, CourseRequest, Schedule, Section, Timetable,
)
from schedule_alloc.validation import describe, is_error, schedule_issues
from schedule_alloc.webstate import (
    DAYS_CHOICES, EARLY_CHOICES, LATE_CHOICES, SESSION_CHOICES, CoursePick, UIState, decode, encode,
)

MAX_TIME_PER_ROUND = 10  # seconds; one server process is shared by every user
HISTORY = 50  # changes that can be undone
UPLOAD = "__upload__"
CONTACT = "hoangminhduc.als@gmail.com"
DAY_LABELS = {2: "Thứ 2", 3: "Thứ 3", 4: "Thứ 4", 5: "Thứ 5", 6: "Thứ 6", 7: "Thứ 7", 8: "Chủ nhật"}
DAY_BY_LABEL = {v: k for k, v in DAY_LABELS.items()}
DAYS_TEXT = {"few": "Ít ngày nhất", "spread": "Dàn đều các ngày", "any": "Sao cũng được"}
SESSION_TEXT = {"any": "Sao cũng được", "morning": "Buổi sáng", "afternoon": "Buổi chiều",
                "same": "Cùng một buổi mỗi ngày"}
# Tùy chọn xếp lịch: widget key -> UIState field.
PREFS = {"pref_days": "days", "pref_session": "session", "pref_early": "early", "pref_late": "late",
         "pref_lunch": "lunch", "pref_idle": "idle", "pref_long": "long_block", "pref_pe": "pe",
         "pref_free": "free_days"}
# The table's own checkboxes can't have icons: these are buttons that look like them.
REQUIRED, PINNED, UNTICKED = ":material/emergency:", ":material/push_pin:", ":material/check_box_outline_blank:"

ASSETS = Path(__file__).parent / "schedule_alloc" / "assets"
TOUR_JS = (ASSETS / "tour.js").read_text(encoding="utf-8")

st.set_page_config(page_title="Xếp lịch học HUST", page_icon=":material/calendar_month:", layout="wide")
# Slanted like the timetable's pins (in Đổi lớp; the table draws its icons itself and can't).
# The tour's own CSS too: it draws over the page, outside its component.
st.html('<style>[aria-label="push_pin icon"] { transform: rotate(45deg); }\n'
        f'{(ASSETS / "tour.css").read_text(encoding="utf-8")}</style>')


def warn(text: str) -> None:
    st.warning(text, icon=":material/warning:")


def fail(text: str) -> None:
    st.error(text, icon=":material/error:")


def plain(text: str) -> str:
    """Text from the timetable file, shown as is wherever Streamlit expects Markdown."""
    return re.sub(r"([\\`*_$\[\]~<>#|]|:(?=[a-z]))", r"\\\1", text)


# Keys for the whole page, listed in shortcuts_dialog (the timetable's own are
# in grid.js). Not while typing, where they belong to the text, except Ctrl/⌘+Enter.
# Streamlit's own button shortcuts fire while typing too, and write the key on
# the button.
# It also runs the guided tour (tour.js).
page_keys = st.components.v2.component("page_keys", html="", js=TOUR_JS + """
export default function ({ data }) {
  tourUpdate(data);
  const onKey = (e) => {
    const target = e.composedPath()[0];
    const mod = e.ctrlKey || e.metaKey, key = e.key.toLowerCase();
    const click = (q) => { e.preventDefault(); document.querySelector(q)?.click(); };
    if (e.altKey) return;
    if (mod && key === 'enter') return click('.st-key-solve button');
    if (target instanceof Element && target.closest('input, textarea, select, [contenteditable]')) return;
    if (key === '?') click('.st-key-shortcuts button');
    else if (mod && key === 'z') click(e.shiftKey ? '.st-key-redo button' : '.st-key-undo button');
    else if (e.ctrlKey && !e.shiftKey && key === 'y') click('.st-key-redo button');
    else if (key === '/' && !mod) {
      e.preventDefault();
      document.querySelector('.st-key-add input')?.focus();
    }
  };
  // Esc leaves the course search, which closes its list too. Caught first and
  // stopped there: the search would keep the focus, and the timetable would
  // take the same Esc to stop switching a class.
  const onEscape = (e) => {
    const target = e.composedPath()[0];
    if (e.key !== 'Escape' || !(target instanceof Element) || !target.closest('.st-key-add')) return;
    e.stopPropagation();
    target.blur();
  };
  document.addEventListener('keydown', onKey);
  document.addEventListener('keydown', onEscape, true);
  return () => {
    document.removeEventListener('keydown', onKey);
    document.removeEventListener('keydown', onEscape, true);
  };
}
""")


@st.dialog("Phím tắt")
def shortcuts_dialog() -> None:
    mod = "⌘" if "Macintosh" in st.context.headers.get("User-Agent", "") else "Ctrl"
    keys = [("/", "Tìm môn để thêm"), (f"{mod} Enter", "Xếp lịch"), (f"{mod} Z", "Hoàn tác"),
            (f"{mod} Shift Z", "Làm lại"), ("V", "Đổi Cả kỳ / Theo tuần"), ("← →", "Tuần trước / tuần sau"),
            ("Esc", "Rời ô tìm môn, đóng menu, hủy đổi lớp"), ("?", "Mở bảng này")]
    st.markdown("| | |\n|---|---|\n" + "\n".join(
        f"| {' '.join(f'`{k}`' for k in combo.split())} | {what} |" for combo, what in keys))


# The guided tour, run by tour.js: each step lights up its target (a CSS selector,
# or the sidebar) and shows its text (our own HTML). In a step with `wait`, Tiếp
# is greyed out: it moves on once its `appear` selector is on the page, or once
# its target is clicked. Steps whose target isn't on the page are skipped.
TOUR = [
    {"target": "sidebar",
     "text": "Ở thanh bên: chọn <b>kỳ học</b>, <b>số tín chỉ</b> muốn học và những <b>giờ bận</b> "
             "(giờ bạn không học được)."},
    {"target": ".st-key-prefs",
     "text": "<b>Tùy chọn xếp lịch</b>: ít ngày hay dàn đều, học buổi nào, nghỉ trưa, ngày muốn nghỉ… "
             "Xếp lịch cố gắng theo các tùy chọn này, còn <b>giờ bận</b> thì luôn được tránh."},
    {"target": ".st-key-add", "wait": {"appear": ".st-key-courses"},
     "text": "Gõ mã hoặc tên môn để thêm vào lịch.", "hint": "Thêm một môn để tiếp tục."},
    {"target": ".st-key-courses",
     "text": "Các môn đã thêm.<br><b>Bắt buộc</b>: môn phải có trong lịch. Bỏ đánh dấu nếu chỉ muốn học môn này "
             "khi xếp được.<br><b>Ghim</b>: Xếp lịch giữ nguyên lớp này.<br>Bút chì để đổi lớp, dấu × để bỏ môn."},
    {"target": ".st-key-solve", "wait": {"click": True},
     "text": "Bấm <b>Xếp lịch</b> để tìm lịch tốt nhất: không trùng giờ, đúng số tín chỉ, tránh giờ bận.",
     "hint": "Bấm Xếp lịch để tiếp tục."},
    {"target": ".st-key-timetable",
     "text": "Thời khóa biểu. Di chuột hoặc chạm vào một lớp để đổi lớp, ghim hoặc bỏ môn.<br>"
             "Xem <b>Cả kỳ</b> hoặc <b>Theo tuần</b>."},
    {"target": ".st-key-register", "text": "Sao chép mã lớp để đăng ký."},
    {"target": ".st-key-guide", "text": "Bấm vào đây để xem lại hướng dẫn này."},
]


def tour_steps() -> list[dict]:
    # Once there's a schedule, Xếp lịch is only shown: pressing it would undo the
    # hand edits of someone who reopened the tour.
    return [{k: v for k, v in s.items() if k != "wait"} if s["target"] == ".st-key-solve" and ss.get("solved")
            else s for s in TOUR]


def start_tour() -> None:
    ss.tour = ss.get("tour", 0) + 1


def footer() -> None:
    st.divider()
    with st.container(horizontal=True, horizontal_alignment="center"):
        st.link_button(f"Góp ý, báo lỗi: {CONTACT}", f"mailto:{CONTACT}?subject={quote('Xếp lịch học HUST')}",
                       icon=":material/mail:", type="tertiary")
        st.button("Hướng dẫn", key="guide", icon=":material/help:", type="tertiary", on_click=start_tour)
        if st.button("Phím tắt", key="shortcuts", icon=":material/keyboard:", type="tertiary"):
            shortcuts_dialog()
    page_keys(key="page_keys", data={"tour": ss.get("tour", 0), "steps": tour_steps(),
                                     "primary": st.get_option("theme.primaryColor")})


def stop() -> None:
    """Ends the page early, still with its footer."""
    footer()
    st.stop()


# --- data --------------------------------------------------------------------

@st.cache_resource(show_spinner="Đang đọc thời khóa biểu...", max_entries=10)
def _load_path(path: str, mtime: float, semester: str) -> Timetable:
    return timetable.load(path, expect_semester=semester)


def load_published(info: catalog.SemesterInfo) -> Timetable:
    # Keyed on the file's mtime too, so replacing the file during registration
    # season is picked up without restarting the app.
    return _load_path(info.timetable_path, os.path.getmtime(info.timetable_path), info.semester)


@st.cache_resource(show_spinner="Đang đọc file tải lên...", max_entries=5)
def load_uploaded(data: bytes, name: str) -> Timetable:
    return timetable.load(io.BytesIO(data), filename=name)


def to_time(minutes: int) -> time:
    return time(minutes // 60, minutes % 60)


def to_minutes(t: time) -> int:
    return t.hour * 60 + t.minute


def as_time(value) -> time | None:
    # A column of the Giờ bận editor that starts empty has no type, so its new
    # cells come back as text ("02:48:00.000") rather than times.
    if isinstance(value, time):
        return value
    try:
        stamp = pd.Timestamp(value)
    except (ValueError, TypeError):
        return None
    return None if pd.isna(stamp) else stamp.time()


# --- first run: seed widgets from the URL --------------------------------------

semesters = catalog.list_semesters()
semester_by_code = {m.semester: m for m in semesters}

if "seeded" not in st.session_state:
    url_state = decode(st.query_params.get("s", ""))
    if st.query_params.get("s") and url_state is None:
        st.toast("Không đọc được liên kết, đã dùng cài đặt mặc định.")
    s = url_state or UIState()
    ss = st.session_state
    ss.semester = s.semester if s.semester in [*semester_by_code, UPLOAD] \
        else (semesters[0].semester if semesters else UPLOAD)
    ss.courses = [c.course_id for c in s.courses]
    for c in s.courses:
        ss[f"req::{c.course_id}"] = c.required
        ss[f"pin::{c.course_id}"] = list(c.pinned)
    ss.credits = tuple(min(max(c, MIN_CREDITS), MAX_CREDITS) for c in (s.min_credits, s.max_credits))
    ss.restore = s.chosen  # shown once the timetable is loaded
    for key, name in PREFS.items():
        ss[key] = getattr(s, name)
    ss.blocked_init = pd.DataFrame(
        [{"Ngày": DAY_LABELS.get(d, "Thứ 2"), "Từ": to_time(a), "Đến": to_time(b)} for d, a, b in s.blocked],
        columns=["Ngày", "Từ", "Đến"],
    )
    ss.seeded = True

ss = st.session_state


# --- sidebar: semester, credits, blocked times ---------------------------------

with st.sidebar:
    st.header("Kỳ học")
    st.selectbox(
        "Thời khóa biểu", [*semester_by_code, UPLOAD], key="semester",
        format_func=lambda k: "Tải file khác lên..." if k == UPLOAD else semester_by_code[k].label,
    )

    tt: Timetable | None = None
    if ss.semester == UPLOAD:
        up = st.file_uploader("File TKB từ HUST (.xlsx / .csv)", type=["xlsx", "csv"])
        anchor = st.date_input(
            "Ngày bắt đầu tuần 1",
            value=semesters[0].week_1_start if semesters else date.today(), format="DD/MM/YYYY",
            help="Thứ 2 của 'Tuần 1' trong Khung kế hoạch năm học (dùng để đổi số tuần sang ngày).",
        )
        if up is not None:
            try:
                tt = load_uploaded(up.getvalue(), up.name)
            except timetable.TimetableError as e:
                fail(f"Không dùng được file này: {describe(e.issue, 'vi')}")
    else:
        info = semester_by_code[ss.semester]
        anchor = info.week_1_start
        try:
            tt = load_published(info)
        except timetable.TimetableError as e:
            fail(f"TKB này đang bị lỗi: {describe(e.issue, 'vi')}")

    st.header("Tín chỉ")
    st.slider("Tổng tín chỉ", MIN_CREDITS, MAX_CREDITS, key="credits")

    st.header("Giờ bận")
    blocked_df = st.data_editor(
        ss.blocked_init, key="blocked_editor", num_rows="dynamic", hide_index=True,
        column_config={
            "Ngày": st.column_config.SelectboxColumn(options=list(DAY_LABELS.values()), required=True),
            "Từ": st.column_config.TimeColumn(format="HH:mm", step=300, required=True),
            "Đến": st.column_config.TimeColumn(format="HH:mm", step=300, required=True),
        },
    )

    def any_or_time(minutes):
        return "Sao cũng được" if minutes is None else mins_to_time(minutes)

    with st.container(key="prefs"):  # the tour's target
        st.header("Tùy chọn xếp lịch")
        st.radio("Số ngày lên trường", DAYS_CHOICES, key="pref_days", format_func=DAYS_TEXT.get)
        st.radio("Buổi học", SESSION_CHOICES, key="pref_session", format_func=SESSION_TEXT.get)
        st.selectbox("Tránh học trước", [None, *EARLY_CHOICES], key="pref_early", format_func=any_or_time)
        st.selectbox("Tránh học sau", [None, *LATE_CHOICES], key="pref_late", format_func=any_or_time)
        st.checkbox("Nghỉ trưa ít nhất 1 tiếng", key="pref_lunch")
        st.checkbox("Học liền, ít giờ trống", key="pref_idle")
        st.checkbox("Không học quá 4 tiếng một buổi", key="pref_long")
        st.checkbox("Gom các lớp GDTC vào cùng buổi", key="pref_pe")
        st.multiselect("Ngày muốn nghỉ", list(DAY_LABELS), key="pref_free", format_func=DAY_LABELS.get,
                       placeholder="Chọn ngày", select_all=False)


# --- main ---------------------------------------------------------------------------

st.title("Xếp lịch học HUST")

if tt is None:
    st.info("Tải file thời khóa biểu lên ở thanh bên để bắt đầu." if ss.semester == UPLOAD
            else "Chọn kỳ khác hoặc tải file thời khóa biểu lên ở thanh bên.")
    stop()

for issue in tt.issues:
    if issue.course_id is None:  # about the file as a whole
        warn(f"TKB {tt.semester}: {describe(issue, 'vi')}")

missing = [c for c in ss.courses if c not in tt.courses or not tt.courses[c].sections]
if missing:
    warn(f"Không có trong TKB {tt.semester}, đã bỏ: {', '.join(missing)}")
    ss.courses = [c for c in ss.courses if c not in missing]

if ss.get("chosen_for") != tt.semester:  # another timetable: its classes are different
    ss.chosen, ss.solved, ss.chosen_for = (), False, tt.semester
    ss.undo_stack, ss.redo_stack = [], []

for cid in ss.courses:
    ss.setdefault(f"req::{cid}", True)
    valid = {s.class_id for s in tt.courses[cid].sections}
    pins = ss.setdefault(f"pin::{cid}", [])
    gone = [p for p in pins if p not in valid]
    if gone:
        # e.g. a shared link from before the timetable was updated
        reasons = {"cancelled": "đã bị huỷ", "bad_time": "có thời gian không hợp lệ"}
        out = tt.excluded(cid)
        for p in gone:
            why = reasons.get(out.get(p), "không còn trong TKB này")
            warn(f"{cid}: lớp đã ghim {p} {why}, đã bỏ ghim.")
        ss[f"pin::{cid}"] = [p for p in pins if p in valid]


def requests() -> list:
    return [CourseRequest(c, ss[f"req::{c}"], tuple(ss[f"pin::{c}"])) for c in ss.courses]


def selected():
    """The courses as the solver and the editing functions see them, from the
    current choices. Callbacks run before the page, so they call this too."""
    return selection.select(tt, requests())[0]


def edited() -> None:
    """After any change by hand: the last solve's message and the timetable's
    open choice no longer apply."""
    ss.solve_note = None
    ss.choosing = None


# --- undo / redo: of the courses and the schedule, not of the sidebar's settings

def snapshot() -> tuple:
    return (tuple(ss.courses), tuple((ss[f"req::{c}"], tuple(ss[f"pin::{c}"])) for c in ss.courses),
            tuple(ss.chosen), ss.solved)


def restore(snap: tuple) -> None:
    courses, choices, ss.chosen, ss.solved = snap
    for cid in ss.courses:
        for prefix in ("req", "pin"):
            ss.pop(f"{prefix}::{cid}", None)
    ss.courses = list(courses)
    for cid, (required, pins) in zip(courses, choices):
        ss[f"req::{cid}"], ss[f"pin::{cid}"] = required, list(pins)
    edited()


def record(before: tuple) -> None:
    """Remembers the state before a change, if anything changed."""
    if snapshot() != before:
        ss.undo_stack, ss.redo_stack = [*ss.undo_stack, before][-HISTORY:], []


def undoable(change):
    @functools.wraps(change)
    def run(*args):
        before = snapshot()
        change(*args)
        record(before)
    return run


def undo():
    ss.redo_stack = [*ss.redo_stack, snapshot()]
    restore(ss.undo_stack.pop())


def redo():
    ss.undo_stack = [*ss.undo_stack, snapshot()]
    restore(ss.redo_stack.pop())


@undoable

def add_course():
    cid, ss.add = ss.add, None
    if not cid or cid in ss.courses:
        return
    ss.courses = [*ss.courses, cid]
    ss[f"req::{cid}"], ss[f"pin::{cid}"] = True, []
    ss.chosen = editing.add(selected(), ss.chosen, cid, constraints=state.constraints(), prefs=state.preferences())
    edited()


@undoable
def remove_course(cid):
    ss.chosen = editing.remove(selected(), ss.chosen, cid)
    ss.courses = [c for c in ss.courses if c != cid]
    for prefix in ("req", "pin"):  # so adding it again starts fresh
        ss.pop(f"{prefix}::{cid}", None)
    edited()


@undoable
def put_in(cid):
    ss.chosen = editing.add(selected(), ss.chosen, cid, constraints=state.constraints(), prefs=state.preferences())
    edited()


@undoable
def toggle_pin(cid, class_id):
    pins = ss[f"pin::{cid}"]
    ss[f"pin::{cid}"] = [p for p in pins if p != class_id] if class_id in pins else [*pins, class_id]
    edited()


@undoable
def pick_class(cid, class_id):
    courses = selected()
    course = tt.courses[cid]
    group = next(g for g in editing.picks(course) if any(s.class_id == class_id for s in g))
    pins = ss[f"pin::{cid}"]
    if set(pins) & {s.class_id for s in group if s.class_id in ss.chosen}:
        # The pin follows the class it was on.
        ss[f"pin::{cid}"] = [p for p in pins if p not in {s.class_id for s in group}] + [class_id]
    ss.chosen = editing.switch(courses, ss.chosen, cid, class_id)
    edited()


course_ids = [c for c in sorted(tt.courses) if tt.courses[c].sections and c not in ss.courses]
with st.container(horizontal=True, vertical_alignment="bottom"):
    st.selectbox(
        "Thêm môn", course_ids, key="add", index=None, on_change=add_course,
        placeholder="Gõ mã hoặc tên môn...", width="stretch",
        format_func=lambda cid: f"{cid} — {tt.courses[cid].name} ({tt.courses[cid].credits} TC)",
    )
    history = st.container(horizontal=True, width="content", gap="xxsmall")  # filled once the page has solved
    solve_clicked = st.button("Xếp lịch", key="solve", type="primary", disabled=not ss.courses)


def section_label(course, class_id):
    sec = next(s for s in course.sections if s.class_id == class_id)
    weeks = [w for iv in sec.intervals for w in iv.weeks]
    parts = [class_id, sec.type or "?", describe_meetings(sec.intervals) or "chưa có lịch"]
    if weeks:
        parts.append(f"tuần {format_weeks(weeks)}")
    if sec.closed:
        parts.append("đã kết thúc đăng ký")
    if sec.note:
        parts.append(sec.note)
    return " · ".join(parts)


blocked = []
for row in blocked_df.itertuples(index=False):
    day, start, end = row[0], as_time(row[1]), as_time(row[2])
    if day not in DAY_BY_LABEL or start is None or end is None:
        continue
    if to_minutes(end) <= to_minutes(start):
        warn(f"Bỏ qua giờ bận {day} {start:%H:%M}-{end:%H:%M}: giờ kết thúc phải sau giờ bắt đầu.")
        continue
    blocked.append((DAY_BY_LABEL[day], to_minutes(start), to_minutes(end)))


# --- the request --------------------------------------------------------------------

state = UIState(
    semester=ss.semester,
    courses=[CoursePick(c, ss[f"req::{c}"], list(ss[f"pin::{c}"])) for c in ss.courses],
    min_credits=ss.credits[0], max_credits=ss.credits[1],
    blocked=blocked,
    **{name: ss[key] for key, name in PREFS.items()},
)
courses, sel_warnings = selection.select(tt, state.requests())


# --- solve ----------------------------------------------------------------------------

def describe_conflict(c: Conflict) -> str:
    if c.kind == "required":
        return f"Môn bắt buộc **{c.course_id}** ({tt.courses[c.course_id].name})"
    if c.kind == "pinned":
        return f"Các lớp đã ghim của **{c.course_id}**"
    if c.kind == "blocked":
        s = c.slot
        return f"Giờ bận {DAY_LABELS[s.dotw]} {mins_to_time(s.start)}-{mins_to_time(s.end)}"
    if c.kind == "min_credits":
        return f"Tối thiểu {state.min_credits} tín chỉ"
    if c.kind == "max_credits":
        return f"Tối đa {state.max_credits} tín chỉ"
    return c.kind


if ss.restore:  # a schedule from the link
    ss.chosen = editing.arrange(courses, ss.restore)
    gone = [c for c in ss.restore if c not in ss.chosen]
    if gone:
        warn(f"Không còn trong TKB này, đã bỏ khỏi lịch: {', '.join(gone)}")
    ss.solved = bool(ss.chosen)
    ss.restore = []

if solve_clicked:
    before = snapshot()
    edited()
    try:
        with st.spinner("Đang tìm lịch..."):
            result = solver.solve(courses, state.constraints(), state.preferences(), max_time=MAX_TIME_PER_ROUND,
                                  soft_credits=True)
        if result.schedule:
            ss.chosen, ss.solved = result.schedule.class_ids, True
            ss.solve_note = {"warnings": [describe(w, "vi") for w in result.warnings]}
        else:
            ss.solve_note = {"conflicts": [describe_conflict(c) for c in result.conflicts]}
    except solver.InfeasibleInput as e:
        ss.solve_note = {"error": describe(e.issue, "vi")}
    record(before)

with history:
    st.button("", key="undo", icon=":material/undo:", type="tertiary", help="Hoàn tác", on_click=undo,
              disabled=not ss.undo_stack)
    st.button("", key="redo", icon=":material/redo:", type="tertiary", help="Làm lại", on_click=redo,
              disabled=not ss.redo_stack)


# --- current state -> URL -----------------------------------------------------------

chosen = ss.chosen
# A lecture is left out: it comes back with its BT.
state.chosen = render.registration_codes(Schedule(chosen), courses)
token = encode(state)
if st.query_params.get("s") != token:
    st.query_params["s"] = token


# --- the course table -------------------------------------------------------------------

def class_options(cid, kind):
    pins = {p for c in ss.courses for p in ss[f"pin::{c}"]}
    return editing.options(selected(), ss.chosen, cid, kind, state.constraints(), pins)


@st.dialog("Đổi lớp", width="large")
def class_dialog(cid, kind):
    course = tt.courses[cid]
    by_id = {o.section.class_id: o for o in class_options(cid, kind)}

    def label(class_id):
        o = by_id[class_id]
        text = plain(section_label(course, class_id))
        if o.lecture:
            text += plain(f" · LT {describe_meetings(o.lecture.intervals)}")
        if o.pinned:
            text = f":primary-badge[:material/push_pin: Đã ghim] {text}"
        clash = [*o.clash, *(["giờ bận"] if o.blocked else [])]
        return f"{text} · :red[trùng {', '.join(clash)}]" if clash else text

    current = next((c for c, o in by_id.items() if o.current), None)
    new = st.radio(f"**{cid}** — {plain(course.name)}", list(by_id), format_func=label,
                   index=list(by_id).index(current) if current else None, key=f"pick::{cid}::{kind}::{current}")
    if new != current:
        pick_class(cid, new)
        st.rerun()  # closes the dialog


@dataclass(frozen=True)
class Row:
    """A row of the course table: one weekly meeting of a chosen class, or a
    course with nothing chosen (sec None)."""
    course: Course
    sec: Section | None = None
    meeting: tuple | None = None
    first_meeting: bool = True   # the class's first row: its code, buttons, pin
    first_of_course: bool = False  # where the course's × and Bắt buộc are


def table_rows() -> list[Row]:
    """The chosen classes of each course, then the courses left out."""
    rows, empty = [], []
    for crs in courses:
        course = crs.course
        picked = editing.chosen_sections(course, chosen)
        if not picked:
            empty.append(Row(course, first_of_course=True))
            continue
        main = [s for s in picked if any(s in g for g in editing.picks(course))]
        for sec in picked:
            for i, m in enumerate(weekly_meetings(sec.intervals) or [None]):
                # The course's buttons are on the class that gets registered, not on its lecture.
                rows.append(Row(course, sec, m, i == 0, i == 0 and sec in main[:1]))
    return rows + empty


def table_pencil():
    row = ss.table_rows[ss.table_pencil.row]
    if row.sec is None:
        put_in(row.course.course_id)
    else:
        ss.dialog = (row.course.course_id, editing.kind_of(row.course, row.sec))


def table_button():
    remove_course(ss.table_rows[ss.table_button.row].course.course_id)


@undoable
def table_required():
    cid = ss.table_rows[ss.table_required.row].course.course_id
    ss[f"req::{cid}"] = not ss[f"req::{cid}"]
    edited()


def table_pin():
    row = ss.table_rows[ss.table_pin.row]
    toggle_pin(row.course.course_id, row.sec.class_id)


def course_table():
    ss.table_rows = table_rows()  # for the callbacks: a click reports the number of the row
    rows, credited = [], set()
    for row in ss.table_rows:
        course, sec, cid = row.course, row.sec, row.course.course_id
        choices = {editing.kind_of(course, g[0]): len(g) for g in editing.picks(course)}
        pickable = row.first_meeting and sec is not None and any(sec in g for g in editing.picks(course))
        pinnable = row.first_meeting and sec is not None and sec.type != LT
        repeat = None if row.first_meeting else "-"  # another meeting of the class above
        day, start, end, room, weeks = row.meeting or (None,) * 5
        rows.append({
            "pencil": ":material/add:" if sec is None
            else ":material/edit:" if pickable and choices[editing.kind_of(course, sec)] > 1 else None,
            "button": ":material/close:" if row.first_of_course else None,
            "Bắt buộc": (REQUIRED if ss[f"req::{cid}"] else UNTICKED) if row.first_of_course else None,
            "Ghim": (PINNED if sec.class_id in ss[f"pin::{cid}"] else UNTICKED) if pinnable else None,
            "Mã HP": cid, "Tên HP": course.name,
            "TC": "-" if cid in credited else str(course.credits),
            "Mã lớp": repeat or (sec and sec.class_id), "Loại": repeat or (sec and sec.type),
            "Thứ": day and format_day(day),
            "Giờ": day and f"{mins_to_time(start)}-{mins_to_time(end)}",
            "Phòng": room, "Tuần": weeks and format_weeks(weeks),
            "Ghi chú": repeat or (sec and sec.note),
        })
        credited.add(cid)
    df = pd.DataFrame(rows)
    button = st.column_config.ButtonColumn
    st.dataframe(
        df, hide_index=True, width="stretch", height="content", placeholder="",
        column_config={
            "pencil": button("Chọn lớp", key="table_pencil", on_click=table_pencil, type="tertiary", width=70, pinned=True),
            "button": button("Xóa HP", key="table_button", on_click=table_button, type="tertiary", width=70, pinned=True),
            "Bắt buộc": button(key="table_required", on_click=table_required, type="tertiary"),
            "Ghim": button(key="table_pin", on_click=table_pin, type="tertiary"),
            "TC": st.column_config.TextColumn(width=40, alignment="center"),
            "Thứ": st.column_config.TextColumn(width=50),
            "Phòng": st.column_config.TextColumn(width=130),
        },
    )


def grid_action():
    action = ss.grid.action
    if not action:
        return
    act, cid = action["act"], action.get("course")
    if act == "edit":
        ss.choosing = (cid, action["kind"])
    elif act == "cancel":
        ss.choosing = None
    elif act == "switch":
        pick_class(cid, action["id"])
    elif act == "remove":
        remove_course(cid)
    elif act == "pin":
        toggle_pin(cid, action["id"])


# Streamlit's own copy button only shows on hover, at the far right, and in English.
copy_box = st.components.v2.component(
    "copy_box",
    html="""<div class="box"><button title="Sao chép" aria-label="Sao chép">
<svg class="copy" viewBox="0 0 24 24"><path d="M16 1H4a2 2 0 0 0-2 2v14h2V3h12V1zm3 4H8a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2zm0 16H8V7h11v14z"/></svg>
<svg class="tick" viewBox="0 0 24 24"><path d="M9 16.17 4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41z"/></svg>
</button><code></code></div>""",
    css="""
.box { display: flex; align-items: center; gap: 14px; padding: 12px; border-radius: var(--st-base-radius); background: var(--st-secondary-background-color); color: var(--st-text-color); font-family: var(--st-font); }
button { flex: none; display: flex; padding: 7px; font-size: 18px; color: inherit; background: none; border: none; border-radius: var(--st-base-radius); cursor: pointer; }
button:hover { color: var(--st-primary-color); }
svg { width: 1em; height: 1em; fill: currentColor; }
.tick, .copied .copy { display: none; }
.copied .tick { display: block; }
button.copied { color: #1a9c4b; animation: flash 0.6s ease-out; }
@keyframes flash { from { background: #7be3a0; } to { background: transparent; } }
code { font-family: var(--st-code-font); font-size: 14px; line-height: 1.6; overflow-wrap: anywhere; }
""",
    js="""
async function copy(text) {
  if (navigator.clipboard) return navigator.clipboard.writeText(text);
  // Browsers only offer the clipboard over https or on localhost.
  const area = document.createElement('textarea');
  area.value = text;
  document.body.append(area);
  area.select();
  const ok = document.execCommand('copy');
  area.remove();
  if (!ok) throw new Error('copy failed');
}
export default function ({ data, parentElement }) {
  const button = parentElement.querySelector('button');
  let timer;
  parentElement.querySelector('code').textContent = data.text;
  button.onclick = async () => {
    await copy(data.text);  // the tick only shows if this worked
    button.classList.add('copied');
    clearTimeout(timer);
    timer = setTimeout(() => button.classList.remove('copied'), 1500);
  };
  return () => clearTimeout(timer);
}
""")


# The timetable's HTML is made by render.grid, which escapes all text from the file.
timetable_grid = st.components.v2.component(
    "timetable_grid", html="<div class='mount'></div>",
    css=f":host {{ --bar-top: 3.75rem; }}\n{render.GRID_CSS}",  # below Streamlit's own header
    js=render.GRID_JS + """
const states = new WeakMap();
export default function ({ data, parentElement, setTriggerValue }) {
  const mount = parentElement.querySelector('.mount');
  if (!states.has(mount)) states.set(mount, {});
  mount.innerHTML = data.html;
  return setupTimetable(mount, data.weeks, states.get(mount), (action) => setTriggerValue('action', action));
}
""")


note = ss.get("solve_note") or {}
for w in note.get("warnings", []):
    warn(w)
if note.get("error"):
    fail(note["error"])
if note.get("conflicts") is not None:
    if note["conflicts"]:
        fail("Không có lịch nào thỏa mãn đồng thời các điều kiện sau. "
             "Bỏ hoặc nới lỏng ít nhất một trong số đó:\n\n"
             + "\n".join(f"- {c}" for c in note["conflicts"]))
    else:
        fail("Không tìm được lịch nào (hết thời gian tìm kiếm). Thử bớt môn hoặc nới điều kiện.")

if not ss.courses:
    stop()

if ss.get("dialog"):
    class_dialog(*ss.pop("dialog"))

sched = Schedule(chosen)
issues = editing.problems(courses, chosen, state.constraints()) + schedule_issues(sched, courses)
if not ss.solved:  # still adding courses: too few credits is expected
    issues = [i for i in issues if i.code not in ("too_few_credits", "credits_low")]
errors = [describe(i, "vi") for i in issues if is_error(i)]
warnings = [describe(i, "vi") for i in issues + sel_warnings if not is_error(i)]
if errors:
    fail("  \n".join(map(plain, errors)))
if warnings:
    warn("  \n".join(map(plain, warnings)))

if chosen:
    picked = [(c, s) for c in courses for s in editing.chosen_sections(c.course, chosen)]
    hours = f"{editing.hours_per_week(courses, chosen):.1f}".removesuffix(".0").replace(".", ",")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Tín chỉ", editing.total_credits(courses, chosen))
    m2.metric("Số môn", len({c.course.course_id for c, _ in picked}))
    m3.metric("Số ngày lên trường", len({iv.dotw for _, s in picked for iv in s.intervals}))
    m4.metric("Giờ học / tuần", hours)
    with st.container(key="register"):  # the keys of these containers are the tour's targets
        st.markdown("**Mã lớp để đăng ký**")
        copy_box(key="codes", data={"text": ", ".join(state.chosen)})

with st.container(key="courses"):
    course_table()

if chosen:
    choosing = ss.get("choosing") and render.Choosing(*ss.choosing, class_options(*ss.choosing))
    pins = {p for c in ss.courses for p in ss[f"pin::{c}"]}
    g = render.grid(sched, courses, anchor, errors, warnings, editable=True, choosing=choosing,
                    semester=tt.semester, pinned=pins)
    with st.container(key="timetable"):
        timetable_grid(key="grid", data={"html": g.html, "weeks": g.weeks}, on_action_change=grid_action)

footer()
