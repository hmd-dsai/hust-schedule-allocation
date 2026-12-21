"""Streamlit web app: pick courses, get the best clash-free schedule, then edit it.

    streamlit run app.py

All choices live in the URL (?s=...), so a page can be bookmarked or sent to
a friend. The core logic is in schedule_alloc/; this file is only the UI.
"""
from __future__ import annotations

import io
import os
import re
from datetime import date, time
from urllib.parse import quote

import pandas as pd
import streamlit as st

from schedule_alloc import catalog, editing, render, selection, solver, timetable
from schedule_alloc.fmt import describe_meetings, format_day, format_weeks, mins_to_time, weekly_meetings
from schedule_alloc.models import MAX_CREDITS, MIN_CREDITS, Conflict, Schedule, Timetable
from schedule_alloc.validation import describe, is_error, schedule_issues
from schedule_alloc.webstate import CoursePick, UIState, decode, encode

HEADER_HEIGHT = 42  # px, a closed st.expander: keeps what's beside it level with the title
SIDE_WIDTH = 270     # px, the required toggle + pin badge + remove button
MAX_TIME_PER_ROUND = 10  # seconds; one server process is shared by every user
UPLOAD = "__upload__"
CONTACT = "hoangminhduc.als@gmail.com"
DAY_LABELS = {2: "Thứ 2", 3: "Thứ 3", 4: "Thứ 4", 5: "Thứ 5", 6: "Thứ 6", 7: "Thứ 7", 8: "Chủ nhật"}
DAY_BY_LABEL = {v: k for k, v in DAY_LABELS.items()}

st.set_page_config(page_title="Xếp lịch học HUST", page_icon=":material/calendar_month:", layout="wide")


def warn(text: str) -> None:
    st.warning(text, icon=":material/warning:")


def fail(text: str) -> None:
    st.error(text, icon=":material/error:")


def plain(text: str) -> str:
    """Text from the timetable file, shown as is wherever Streamlit expects Markdown."""
    return re.sub(r"([\\`*_$\[\]~<>#|]|:(?=[a-z]))", r"\\\1", text)


def footer() -> None:
    st.divider()
    with st.container(horizontal=True, horizontal_alignment="center"):
        st.link_button(f"Góp ý, báo lỗi: {CONTACT}", f"mailto:{CONTACT}?subject={quote('Xếp lịch học HUST')}",
                       icon=":material/mail:", type="tertiary")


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
    ss.blocked_init = pd.DataFrame(
        [{"Ngày": DAY_LABELS.get(d, "Thứ 2"), "Từ": to_time(a), "Đến": to_time(b)} for d, a, b in s.blocked],
        columns=["Ngày", "Từ", "Đến"],
    )
    ss.seeded = True

ss = st.session_state


# --- sidebar: semester + credits ---------------------------------------------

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


# --- main: courses ---------------------------------------------------------------------

st.title("Xếp lịch học HUST")

if tt is None:
    st.info("Tải file thời khóa biểu lên ở thanh bên để bắt đầu." if ss.semester == UPLOAD
            else "Chọn kỳ khác hoặc tải file thời khóa biểu lên ở thanh bên.")
    stop()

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
    parts = [class_id, sec.type or "?", describe_meetings(sec.intervals) or "chưa có lịch"]
    if weeks:
        parts.append(f"tuần {format_weeks(weeks)}")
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


# --- the request --------------------------------------------------------------------

state = UIState(
    semester=ss.semester,
    courses=[CoursePick(c, ss[f"req::{c}"], list(ss[f"pin::{c}"])) for c in ss.courses],
    min_credits=ss.credits[0], max_credits=ss.credits[1],
    blocked=blocked,
)
inputs = encode(state)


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


def set_result(courses, chosen, warnings=(), conflicts=()):
    ss.result = {"inputs": inputs, "tt": tt, "anchor": anchor, "courses": courses,
                 "constraints": state.constraints(), "chosen": chosen,
                 "removed": {},  # course -> the classes it had, for adding it back
                 "pins": {p for c in state.courses for p in c.pinned},
                 "choosing": None,  # (course, kind) being changed on the timetable
                 "warnings": warnings, "conflicts": conflicts}


if ss.restore:  # a schedule from the link
    try:
        courses, sel_warnings = selection.select(tt, state.requests())
        chosen = editing.arrange(courses, ss.restore)
        warnings = [describe(w, "vi") for w in sel_warnings]
        gone = [c for c in ss.restore if c not in chosen]
        if gone:
            warnings.append(f"Không còn trong TKB này, đã bỏ khỏi lịch: {', '.join(gone)}")
        set_result(courses, chosen, warnings)
    except selection.SelectionError:
        pass  # solving explains what is wrong
    ss.restore = []

if st.button("Xếp lịch", key="solve", type="primary", disabled=not ss.courses):
    try:
        courses, sel_warnings = selection.select(tt, state.requests())
        with st.spinner("Đang tìm lịch..."):
            result = solver.solve(courses, state.constraints(), max_time=MAX_TIME_PER_ROUND)
        set_result(courses, result.schedule and result.schedule.class_ids,
                   [describe(w, "vi") for w in sel_warnings + result.warnings],
                   [describe_conflict(c) for c in result.conflicts])
    except (selection.SelectionError, solver.InfeasibleInput) as e:
        ss.result = None
        fail(describe(e.issue, "vi") if e.issue else str(e))


# --- current state -> URL -----------------------------------------------------------

res = ss.get("result")
if res and res["chosen"] and res["inputs"] == inputs:
    # A lecture is left out: it comes back with its BT.
    state.chosen = render.registration_codes(Schedule(res["chosen"]), res["courses"])
token = encode(state)
if st.query_params.get("s") != token:
    st.query_params["s"] = token


# --- the schedule ---------------------------------------------------------------------

def pick_class(cid, class_id):
    res["chosen"] = editing.switch(res["courses"], res["chosen"], cid, class_id)
    res["choosing"] = None


def take_out(cid):
    res["removed"][cid] = res["chosen"]
    res["chosen"] = editing.remove(res["courses"], res["chosen"], cid)
    res["choosing"] = None


def put_back(cid):
    res["chosen"] = editing.add(res["courses"], res["chosen"], cid, res["removed"].get(cid, ()))
    res["choosing"] = None


def class_options(cid, kind):
    return editing.options(res["courses"], res["chosen"], cid, kind, res["constraints"], res["pins"])


@st.dialog("Đổi lớp", width="large")
def class_dialog(cid, kind):
    course = next(c.course for c in res["courses"] if c.course.course_id == cid)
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


def table_rows():
    """One row per weekly meeting of each class, then one per course that was left
    out: (course, class or None, meeting or None, whether it is the class's first row)."""
    chosen = {c.course.course_id: editing.chosen_sections(c.course, res["chosen"]) for c in res["courses"]}
    rows = [(c, s, m, i == 0) for c in res["courses"] for s in chosen[c.course.course_id]
            for i, m in enumerate(weekly_meetings(s.intervals) or [None])]
    return rows + [(c, None, None, True) for c in res["courses"] if not chosen[c.course.course_id]]


def table_pencil():
    crs, sec, _, _ = res["rows"][ss.table_pencil.row]
    ss.dialog = (crs.course.course_id, editing.kind_of(crs.course, sec))


def table_button():
    crs, sec, _, _ = res["rows"][ss.table_button.row]
    (take_out if sec else put_back)(crs.course.course_id)


def schedule_table():
    # Kept for the callbacks: a click reports the number of the row.
    res["rows"] = table_rows()
    rows, seen, credited = [], set(), set()
    for crs, sec, meeting, first_row in res["rows"]:
        course = crs.course
        choices = {editing.kind_of(course, g[0]): len(g) for g in editing.picks(course)}
        # The buttons are on the class that gets registered, not on its lecture.
        pickable = first_row and sec is not None and any(sec in g for g in editing.picks(course))
        first = pickable and course.course_id not in seen
        if pickable:
            seen.add(course.course_id)
        repeat = "-" if not first_row else None  # another meeting of the class above
        day, start, end, room, weeks = meeting or (None,) * 5
        rows.append({
            "pencil": ":material/edit:" if pickable and choices[editing.kind_of(course, sec)] > 1 else None,
            "button": ":material/add:" if sec is None else ":material/close:" if first else None,
            "required": "*" if crs.required else "",
            "Mã HP": course.course_id, "Tên HP": course.name,
            "TC": "-" if course.course_id in credited else str(course.credits),
            "Mã lớp": repeat or (sec and sec.class_id), "Loại": repeat or (sec and sec.type),
            "Thứ": day and format_day(day),
            "Giờ": day and f"{mins_to_time(start)}-{mins_to_time(end)}",
            "Phòng": room, "Tuần": weeks and format_weeks(weeks),
            "Ghi chú": repeat or (sec and sec.note),
        })
        credited.add(course.course_id)
    button = st.column_config.ButtonColumn
    st.dataframe(
        pd.DataFrame(rows).style.map(lambda _: "color: #d00000; font-weight: bold", subset=["required"]),
        hide_index=True, width="stretch", height="content", placeholder="", key="table",
        column_config={
            "pencil": button("", key="table_pencil", on_click=table_pencil, type="tertiary", width=40, pinned=True),
            "button": button("", key="table_button", on_click=table_button, type="tertiary", width=40, pinned=True),
            "required": st.column_config.TextColumn("", width=20, alignment="right"),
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
        res["choosing"] = (cid, action["kind"])
    elif act == "cancel":
        res["choosing"] = None
    elif act == "switch":
        pick_class(cid, action["id"])
    elif act == "remove":
        take_out(cid)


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


if not res:
    stop()

if res["inputs"] != inputs:
    st.info("Bạn đã thay đổi lựa chọn - bấm **Xếp lịch** để cập nhật kết quả.")

if res["chosen"] is None:
    for w in res["warnings"]:
        warn(w)
    if res["conflicts"]:
        fail("Không có lịch nào thỏa mãn đồng thời các điều kiện sau. "
             "Bỏ hoặc nới lỏng ít nhất một trong số đó:\n\n"
             + "\n".join(f"- {c}" for c in res["conflicts"]))
    else:
        fail("Không tìm được lịch nào (hết thời gian tìm kiếm). Thử bớt môn hoặc nới điều kiện.")
    stop()

if ss.get("dialog"):
    class_dialog(*ss.pop("dialog"))

courses, chosen = res["courses"], res["chosen"]
sched = Schedule(chosen)

st.subheader("Lịch học")
issues = editing.problems(courses, chosen, res["constraints"]) + schedule_issues(sched, courses)
errors = [describe(i, "vi") for i in issues if is_error(i)]
warnings = [describe(i, "vi") for i in issues if not is_error(i)] + res["warnings"]
if errors:
    fail("  \n".join(map(plain, errors)))
if warnings:
    warn("  \n".join(map(plain, warnings)))

m1, m2 = st.columns(2)
m1.metric("Tín chỉ", editing.total_credits(courses, chosen))
m2.metric("Số ngày lên trường", len({iv.dotw for c in courses for s in editing.chosen_sections(c.course, chosen)
                                     for iv in s.intervals}))

codes = render.registration_codes(sched, courses)
if codes:
    st.markdown("**Mã lớp để đăng ký**")
    copy_box(key="codes", data={"text": ", ".join(codes)})

schedule_table()

choosing = res["choosing"] and render.Choosing(*res["choosing"], class_options(*res["choosing"]))
g = render.grid(sched, courses, res["tt"].semester, res["anchor"], errors, warnings, editable=True, choosing=choosing)
timetable_grid(key="grid", data={"html": g.html, "weeks": g.weeks}, on_action_change=grid_action)

footer()
