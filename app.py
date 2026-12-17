"""Streamlit web app: pick courses, set preferences, get diverse clash-free schedules.

    streamlit run app.py

All choices live in the URL (?s=...), so a page can be bookmarked or sent to
a friend. The core logic is in schedule_alloc/; this file is only the UI.
"""
from __future__ import annotations

import io
import os
from datetime import date, time

import pandas as pd
import streamlit as st

from schedule_alloc import catalog, render, selection, solver, timetable
from schedule_alloc.models import Conflict, Timetable
from schedule_alloc.validation import describe, schedule_issues
from schedule_alloc.webstate import LEVELS, CoursePick, UIState, decode, encode

HEADER_HEIGHT = 42  # px, a closed st.expander: keeps what's beside it level with the title
SIDE_WIDTH = 270     # px, the required toggle + pin badge + remove button
MAX_TIME_PER_ROUND = 10  # seconds; one server process is shared by every user
UPLOAD = "__upload__"
DAY_LABELS = {2: "Thứ 2", 3: "Thứ 3", 4: "Thứ 4", 5: "Thứ 5", 6: "Thứ 6", 7: "Thứ 7", 8: "Chủ nhật"}
DAY_BY_LABEL = {v: k for k, v in DAY_LABELS.items()}
WEIGHT_FIELDS = {
    "early_morning_weight": "Học sớm (mỗi buổi)",
    "late_afternoon_weight": "Học muộn (mỗi buổi)",
    "unique_day_weight": "Mỗi ngày lên trường",
    "gap_day_weight": "Mỗi ngày trống xen giữa",
}

st.set_page_config(page_title="Xếp lịch học HUST", page_icon=":material/calendar_month:", layout="wide")


def warn(text: str) -> None:
    st.warning(text, icon=":material/warning:")


def fail(text: str) -> None:
    st.error(text, icon=":material/error:")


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
    ss.credits = (s.min_credits, s.max_credits)
    ss.early_time, ss.early_level = to_time(s.early_threshold), s.early_level
    ss.late_time, ss.late_level = to_time(s.late_threshold), s.late_level
    ss.days_level, ss.gap_level = s.days_level, s.gap_level
    ss.target_count, ss.diversity_ratio = s.target_count, s.diversity_ratio
    ss.use_custom = s.custom_weights is not None
    for k, v in (s.custom_weights or s.level_weights()).items():
        ss[f"w::{k}"] = v
    ss.blocked_init = pd.DataFrame(
        [{"Ngày": DAY_LABELS.get(d, "Thứ 2"), "Từ": to_time(a), "Đến": to_time(b)} for d, a, b in s.blocked],
        columns=["Ngày", "Từ", "Đến"],
    )
    ss.seeded = True

ss = st.session_state


# --- sidebar: semester + preferences ---------------------------------------------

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
        if info.draft:
            st.caption(":material/warning: Bản nháp chỉ có trên máy này, có thể khác bản chính thức.")

    st.header("Tín chỉ")
    st.slider("Tổng tín chỉ", 0, 35, key="credits")

    st.header("Ưu tiên")
    st.caption("Mức độ quan trọng của từng mong muốn khi chọn lịch tốt nhất.")

    def level(label, key, help=None):
        st.radio(label, range(len(LEVELS)), format_func=lambda i: LEVELS[i],
                 horizontal=True, key=key, help=help)

    level("Tránh học sớm", "early_level")
    st.time_input("Bắt đầu trước", key="early_time", step=300, label_visibility="collapsed",
                  help="Buổi học bắt đầu trước giờ này bị tính là sớm.")
    level("Tránh học muộn", "late_level")
    st.time_input("Kết thúc sau", key="late_time", step=300, label_visibility="collapsed",
                  help="Buổi học kết thúc sau giờ này bị tính là muộn.")
    level("Ít ngày lên trường", "days_level")
    level("Các ngày học liền nhau", "gap_level",
          help="Phạt mỗi ngày trống nằm giữa hai ngày phải lên trường.")

    with st.expander("Nâng cao"):
        st.slider("Số lịch muốn xem", 1, 20, key="target_count")
        st.slider("Độ khác biệt giữa các lịch", 0.05, 0.8, step=0.05, key="diversity_ratio",
                  help="Cao hơn: các lịch khác nhau nhiều hơn nhưng có thể ít lịch hơn.")
        st.checkbox("Tự nhập trọng số điểm phạt", key="use_custom")
        if ss.use_custom:
            for k, label in WEIGHT_FIELDS.items():
                st.number_input(label, 0, 10_000, step=10, key=f"w::{k}")
        else:
            # Keep the custom inputs in step with the levels until switched on.
            preview = UIState(early_level=ss.early_level, late_level=ss.late_level,
                              days_level=ss.days_level, gap_level=ss.gap_level).level_weights()
            for k, v in preview.items():
                ss[f"w::{k}"] = v


# --- main: courses ---------------------------------------------------------------------

st.title("Xếp lịch học HUST")

if tt is None:
    st.info("Tải file thời khóa biểu lên ở thanh bên để bắt đầu." if ss.semester == UPLOAD
            else "Chọn kỳ khác hoặc tải file thời khóa biểu lên ở thanh bên.")
    st.stop()

for issue in tt.issues:
    if issue.course_id is None:  # about the file as a whole
        warn(f"TKB {tt.semester}: {describe(issue, 'vi')}")

course_ids = sorted(tt.courses)
missing = [c for c in ss.courses if c not in tt.courses]
if missing:
    warn(f"Không có trong TKB {tt.semester}, đã bỏ: {', '.join(missing)}")
    ss.courses = [c for c in ss.courses if c in tt.courses]


def add_course():
    if ss.add and ss.add not in ss.courses:
        ss.courses = [*ss.courses, ss.add]
    ss.add = None


def remove_course(cid):
    ss.courses = [c for c in ss.courses if c != cid]
    for prefix in ("req", "pin"):  # so adding it again starts fresh
        ss.pop(f"{prefix}::{cid}", None)


st.selectbox(
    "Thêm môn", [c for c in course_ids if c not in ss.courses], key="add", index=None,
    on_change=add_course, placeholder="Gõ mã hoặc tên môn...",
    format_func=lambda cid: f"{cid} — {tt.courses[cid].name} ({tt.courses[cid].credits} TC)",
)


def section_label(course, class_id):
    sec = next(s for s in course.sections if s.class_id == class_id)
    weeks = [w for iv in sec.intervals for w in iv.weeks]
    parts = [class_id, sec.type or "?", render.describe_meetings(sec.intervals) or "chưa có lịch"]
    if weeks:
        parts.append(f"tuần {render.format_weeks(weeks)}")
    if sec.closed:
        parts.append("đã kết thúc đăng ký")
    if sec.note:
        parts.append(sec.note)
    return " · ".join(parts)


for cid in ss.courses:
    course = tt.courses[cid]
    ss.setdefault(f"req::{cid}", True)
    valid = {s.class_id for s in course.sections}
    pins = ss.get(f"pin::{cid}", [])
    gone = [p for p in pins if p not in valid]
    if gone:
        # e.g. a shared link from before the timetable was updated
        reasons = {"cancelled": "đã bị huỷ", "bad_time": "có thời gian không hợp lệ"}
        out = tt.excluded(cid)
        for p in gone:
            why = reasons.get(out.get(p), "không còn trong TKB này")
            warn(f"{cid}: lớp đã ghim {p} {why}, đã bỏ ghim.")
    ss[f"pin::{cid}"] = [p for p in pins if p in valid]
    pins = ss[f"pin::{cid}"]
    # Pins and the toggle sit beside the expander so they show without opening the
    # course. The label must not change with them: a new label closes the expander.
    title = f"**{cid}** — {course.name} · {course.credits} TC"
    row = st.container(horizontal=True)
    details = row.container(width="stretch")
    side = row.container(horizontal=True, width=SIDE_WIDTH, height=HEADER_HEIGHT,
                         border=False, vertical_alignment="center")
    side.toggle("Bắt buộc", key=f"req::{cid}", width="content")
    if pins:
        more = f" +{len(pins) - 1}" if len(pins) > 1 else ""
        side.badge(pins[0] + more, icon=":material/push_pin:", color="primary")
    side.space("stretch")  # so the X buttons line up with or without a pin
    side.button("", key=f"rm::{cid}", icon=":material/close:", type="tertiary",
                on_click=remove_course, args=(cid,))
    with details.expander(title, key=f"box::{cid}"):
        st.multiselect(
            "Ghim lớp (tùy chọn)", [s.class_id for s in course.sections], key=f"pin::{cid}",
            format_func=lambda x, c=course: section_label(c, x),
            placeholder="Để trống = xét mọi lớp", select_all=False,
            help="Chỉ xếp vào các lớp đã ghim, ví dụ để học cùng bạn. Ghim lớp BT sẽ tự giữ lớp LT đi kèm.",
        )
        for issue in tt.issues:
            if issue.course_id == cid and issue.code in ("cancelled", "bad_time", "foreign_lecture"):
                st.caption(describe(issue, "vi"))

with st.expander("Giờ bận"):
    blocked_df = st.data_editor(
        ss.blocked_init, key="blocked_editor", num_rows="dynamic", hide_index=True,
        column_config={
            "Ngày": st.column_config.SelectboxColumn(options=list(DAY_LABELS.values()), required=True),
            "Từ": st.column_config.TimeColumn(format="HH:mm", step=300, required=True),
            "Đến": st.column_config.TimeColumn(format="HH:mm", step=300, required=True),
        },
    )

blocked = []
for row in blocked_df.itertuples(index=False):
    day, start, end = row
    if pd.isna(day) or pd.isna(start) or pd.isna(end):
        continue
    if to_minutes(end) <= to_minutes(start):
        warn(f"Bỏ qua giờ bận {day} {start:%H:%M}-{end:%H:%M}: giờ kết thúc phải sau giờ bắt đầu.")
        continue
    blocked.append((DAY_BY_LABEL[day], to_minutes(start), to_minutes(end)))


# --- current state -> URL -----------------------------------------------------------

state = UIState(
    semester=ss.semester,
    courses=[CoursePick(c, ss[f"req::{c}"], list(ss[f"pin::{c}"])) for c in ss.courses],
    min_credits=ss.credits[0], max_credits=ss.credits[1],
    blocked=blocked,
    early_threshold=to_minutes(ss.early_time), early_level=ss.early_level,
    late_threshold=to_minutes(ss.late_time), late_level=ss.late_level,
    days_level=ss.days_level, gap_level=ss.gap_level,
    target_count=ss.target_count, diversity_ratio=round(ss.diversity_ratio, 2),
    custom_weights={k: int(ss[f"w::{k}"]) for k in WEIGHT_FIELDS} if ss.use_custom else None,
)
token = encode(state)
if st.query_params.get("s") != token:
    st.query_params["s"] = token


# --- solve ----------------------------------------------------------------------------

def describe_conflict(c: Conflict) -> str:
    if c.kind == "required":
        return f"Môn bắt buộc **{c.course_id}** ({tt.courses[c.course_id].name})"
    if c.kind == "pinned":
        return f"Các lớp đã ghim của **{c.course_id}**"
    if c.kind == "blocked":
        s = c.slot
        return f"Giờ bận {DAY_LABELS[s.dotw]} {render.mins_to_time(s.start)}-{render.mins_to_time(s.end)}"
    if c.kind == "min_credits":
        return f"Tối thiểu {state.min_credits} tín chỉ"
    if c.kind == "max_credits":
        return f"Tối đa {state.max_credits} tín chỉ"
    return c.kind


if st.button("Xếp lịch", key="solve", type="primary", disabled=not ss.courses):
    try:
        courses, sel_warnings = selection.select(tt, state.requests())
        with st.spinner("Đang tìm lịch..."):
            result = solver.solve(courses, state.constraints(), state.preferences(),
                                  state.solver_settings(MAX_TIME_PER_ROUND))
        ss.result = {"token": token, "tt": tt, "anchor": anchor, "courses": courses,
                     "result": result, "warnings": [describe(w, "vi") for w in sel_warnings + result.warnings],
                     "conflicts": [describe_conflict(c) for c in result.conflicts]}
    except (selection.SelectionError, solver.InfeasibleInput) as e:
        ss.result = None
        fail(describe(e.issue, "vi") if e.issue else str(e))


# --- results --------------------------------------------------------------------------

res = ss.get("result")
if res:
    if res["token"] != token:
        st.info("Bạn đã thay đổi lựa chọn - bấm **Xếp lịch** để cập nhật kết quả.")
    for w in res["warnings"]:
        warn(w)

    scheds = res["result"].schedules
    courses = res["courses"]
    rtt = res["tt"]
    if not scheds:
        if res["conflicts"]:
            fail("Không có lịch nào thỏa mãn đồng thời các điều kiện sau. "
                     "Bỏ hoặc nới lỏng ít nhất một trong số đó:\n\n"
                     + "\n".join(f"- {c}" for c in res["conflicts"]))
        else:
            fail("Không tìm được lịch nào (hết thời gian tìm kiếm). Thử bớt môn hoặc nới điều kiện.")
    else:
        st.subheader(f"{len(scheds)} lịch gợi ý")
        by_id = {s.class_id: (c.course, s) for c in courses for s in c.sections}
        tabs = st.tabs([f"Lựa chọn {i + 1} · {s.per_week:.0f}" for i, s in enumerate(scheds)])
        for tab, sched in zip(tabs, scheds):
            with tab:
                days = {iv.dotw for cid in sched.class_ids for iv in by_id[cid][1].intervals}
                m1, m2, m3 = st.columns(3)
                m1.metric("Điểm phạt / tuần", f"{sched.per_week:.0f}")
                m2.metric("Tín chỉ", render.total_credits(sched, courses))
                m3.metric("Số ngày lên trường", len(days))

                for issue in schedule_issues(sched, courses):
                    warn(describe(issue, "vi"))

                st.markdown("**Mã lớp để đăng ký**")
                st.code(", ".join(render.registration_codes(sched, courses)), language=None)

                rows = []
                for cid in sched.class_ids:
                    course, sec = by_id[cid]
                    rows.append({
                        "Mã HP": course.course_id, "Tên HP": course.name, "Mã lớp": cid,
                        "Loại": sec.type, "Lịch": render.describe_meetings(sec.intervals),
                        "Tuần": render.format_weeks(w for iv in sec.intervals for w in iv.weeks),
                        "Ghi chú": sec.note,
                    })
                st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

                # All text from the timetable file is HTML-escaped by render.to_html.
                # The frame takes its content's height, so the page is the only thing that scrolls.
                st.iframe(render.to_html([sched], courses, rtt.semester, res["anchor"], titles=False))
