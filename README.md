# Schedule Allocation - HUST

## Table of Contents

*   [Summary](#summary)
*   [Repository Info](#repository-info)
*   [Setup Guidelines](#setup-guidelines)
*   [Data Preparation](#data-preparation)
*   [Course Configuration](#course-configuration)
*   [Pipeline Configuration (config.json)](#pipeline-configuration-configjson)
    *   [How the Schedule Is Chosen](#how-the-schedule-is-chosen)
*   [Web App](#web-app)
*   [Running the Allocator (CLI)](#running-the-allocator-cli)
*   [Output](#output)
*   [Tests](#tests)
*   [Customization](#customization)

---

## Summary

### Vietnamese

Tool tạo lịch học tối ưu từ thời khóa biểu của Đại học Bách Khoa Hà Nội.

Pipeline sử dụng Google OR-Tools (CP-SAT) để tìm một lịch học tốt nhất: không trùng giờ, đủ mọi môn bắt buộc, thêm được nhiều môn không bắt buộc nhất có thể, và ưu tiên lịch thuận tiện (ví dụ, tránh lịch 6h45, tối thiểu số ngày phải vác mặt đến trường, ưu tiên các ngày đến trường liên tiếp nhau). Trên web app, bạn có thể đổi lớp, bỏ hoặc thêm lại môn ngay trên lịch đó.

### English

This project automates the process of generating optimal university timetables for Hanoi University of Science and Technology (HUST) students.

Because university scheduling is a massive combinatorial problem, relying on brute force often fails. This pipeline uses **Google OR-Tools (CP-SAT)** to find the single best clash-free schedule: every required course, as many optional ones as fit, and a convenient timetable (e.g., avoiding 6:45 AM classes, few days on campus, consecutive days). In the web app you can then switch classes and remove or add courses by hand; the command line exports the schedule to a Markdown table **and** an interactive, week-by-week HTML timetable.

---

## Repository Info

```text
.
├── app.py                      <-- Streamlit web app (`streamlit run app.py`)
├── config.json                 <-- CLI configuration (paths, constraints, visual)
├── requirements.txt
├── requirements-dev.txt        <-- pytest
├── input/
│   ├── course/
│   │   ├── .json.example       <-- Template for course requests
│   │   └── <semester>.json     <-- Your course requests (ignored in git)
│   └── data/
│       └── <raw timetable>.csv | .xlsx   <-- Unmodified university export (ignored in git)
├── data/
│   └── <semester>/             <-- Published timetables: unmodified HUST export + meta.json
├── output/                      <-- schedule.md, schedule.html, solver.log (ignored in git)
├── schedule_alloc/              <-- Core package (no file I/O except cli.py)
│   ├── catalog.py              <-- Published semesters in data/, week-number -> date anchor
│   ├── models.py               <-- Dataclasses: Course, Section, Interval, Preferences, ...
│   ├── timetable.py            <-- Reads the raw export, auto-detects the header row
│   ├── validation.py           <-- Data problem messages, comparing two versions of a file
│   ├── check.py                <-- `python -m schedule_alloc.check`: check a timetable before publishing
│   ├── selection.py            <-- Course requests -> sections the solver may pick; request JSON
│   ├── solver.py               <-- CP-SAT model: finds the one best schedule
│   ├── scoring.py              <-- Penalty score of a schedule (internal)
│   ├── editing.py              <-- Switch/remove/add classes by hand, find clashes
│   ├── fmt.py                  <-- Short text for times, weeks, meetings
│   ├── render.py               <-- Markdown output and the weekly timetable's HTML
│   ├── assets/                 <-- CSS and JS of the weekly timetable
│   ├── webstate.py             <-- Web app choices <-> core types <-> URL token
│   └── cli.py                  <-- `python -m schedule_alloc`
└── tests/                       <-- Golden snapshot on the 20261 timetable + unit tests
```

---

## Setup Guidelines

Requires **Python 3.11+** (`pandas==3.0.3` needs it).

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

---

## Data Preparation

Timetables are used **unmodified**: the real header row is found by scanning for the `Mã_lớp` or `Mã_HP` column, so title/metadata rows above it are ignored. Both `.xlsx` and `.csv` work.

### Publishing a semester

Put the file in `data/<semester>/` next to a `meta.json`:

```json
{
    "semester": "20261",
    "updated": "2026-07-29",
    "timetable": "timetable.xlsx",
    "week_1_start": "2026-08-31"
}
```

`updated` is the date of HUST's file. The app shows it in the name: `20261 (cập nhật 29/07/2026)`.

`week_1_start` is the Monday of **week 1 in the timetable's own week numbering**. HUST numbers weeks across the academic year (2026.1 starts at week 2, 2026.2 at week 22, after Tết in weeks 23–24), so it's the "Tuần 1" date from that year's *Khung kế hoạch năm học* and is the same for every semester of that year. Commit and push to publish; run it with `--semester 20261`.

**Updates during registration season:** HUST re-issues the timetable several times. Replace the file in the semester's folder (update the date in `updated`), commit and push. Shared links keep working; if a link pins a class that no longer exists, the app says so and drops that pin.

**Check before you commit:**

```bash
python -m schedule_alloc.check          # everything in data/
python -m schedule_alloc.check 20261    # one semester
python -m schedule_alloc.check new.xlsx --against old.xlsx
```

It says whether the file is usable and lists what was left out, plus the classes added, removed, cancelled, moved or closed since the last commit. `pytest` also fails if a published file isn't usable.

**Unofficial / draft timetables:** put them in a folder ending in `-draft` (e.g. `data/20262-draft/`, same `meta.json` format). These folders are git-ignored, so they work locally (shown as `20262 (không chính thức)`) but are never published. Once the official file is published under the same semester code, it takes precedence over the draft.

### What is checked

| Problem in the file | What happens |
| --- | --- |
| Missing columns, wrong or mixed semesters, no classes, over 5% of classes with unreadable times | File rejected with the reason |
| Class cancelled (`Huỷ lớp`), or its time is impossible or unreadable | Class left out |
| One meeting listed once per room | Merged into one meeting (`room A / room B`) |
| Exercise class (BT) whose lecture is under another course code | The lecture's meetings are added to it |
| Class has no time yet | Used only if pinned, or if the course has no class with a time |
| Some weeks make no sense (`25-26,39-30`) | Readable weeks are used; warning on the schedule |
| Registration closed (`Kết thúc ĐK`), or the lecture isn't in the file | Usable; warning on the schedule |
| Course needs a lab (`Cần_TN`) but has no usable lab class | Warning |

### Using a file directly

Put any export in `input/data/` (git-ignored) and point `paths.data` in `config.json`, or `--data`, at it. Set `visual.week_1_start` (or `--start_date`) for correct dates.

---

## Course Configuration

Your desired classes are defined via a JSON file. Create a file named after the semester (e.g., `20261.json`) inside the `input/course/` directory. You can use the provided `.json.example` as a template.

**JSON Structure:**

```json
{
    "semester": "20261",
    "courses": [
        { "courseID": "MI1131E", "isRequired": true, "classIDs": [] },
        { "courseID": "PE2501", "isRequired": false, "classIDs": ["123456"] }
    ]
}
```

* **`courseID`**: (Mã HP) The exact course code from the timetable. Variants such as `MI1131` and `MI1131E` are different courses.
* **`isRequired`**: `true` forces the solver to include it; `false` makes it optional: it is added whenever it fits (see [How the Schedule Is Chosen](#how-the-schedule-is-chosen)).
* **`classIDs`**: Class codes (Mã lớp) to lock onto, e.g. to join a friend's class. Pins apply per group: pinning a lecture/exercise class still lets the solver choose any lab (TN), and vice versa. Pinning a BT keeps the LT it is attached to. An ID that isn't in the course is an error.
* Every section of a course is considered: the `Ghi_chú` note doesn't restrict who can register. The old `kw` field is ignored, as are `courseName`, `dateGenerated` and `data`.

---

## Pipeline Configuration (config.json)

All runtime parameters live in `config.json` at the repo root:

| Key | Description |
| --- | --- |
| `semester` | Optional. Use a published `data/<semester>/` timetable and its week dates instead of `paths.data` / `visual.week_1_start`. |
| `paths.data` | Path to the raw timetable (`.csv` or `.xlsx`). Not needed when `semester` is set. |
| `paths.course` | Path to the course-request JSON. |
| `paths.output_dir` | Directory for generated Markdown/HTML files. |
| `constraints.min_credits` / `max_credits` | Inclusive credit-load bounds enforced by the solver. |
| `visual.week_1_start` | Calendar date (`YYYY-MM-DD`) of Week 1, used to label real dates in the HTML timetable. |

### How the Schedule Is Chosen

1. Hard rules: every required course, no clashes in any week, credits within the bounds, nothing in a blocked time, pinned classes respected.
2. As many optional courses as fit. One is left out only if it clashes or would exceed the credit maximum.
3. Among those, the most convenient timetable: few early (before 08:25) and late (after 15:50) classes, few days on campus, no empty days in between.

Step 3 is an internal penalty score, never shown to users. It is counted week by week from the classes that actually meet, so classes sharing a slot on alternating weeks count once, and part-semester courses weigh less.

### Command-line overrides

Any of these can be overridden per-run without editing the file, via CLI flags:

```bash
python -m schedule_alloc --data input/data/raw.xlsx --course input/course/20261.json --min_credits 16 --max_credits 20 --start_date 2026-08-31
```

| Flag | Overrides |
| --- | --- |
| `--config` | Path to an alternate config file (default: `config.json` in the repo root). |
| `-v` / `--verbose` | Show DEBUG-level detail on the console (the log file always captures DEBUG regardless of this flag). |
| `--semester` | `semester` |
| `--data` | `paths.data` |
| `--course` | `paths.course` |
| `--min_credits` / `--max_credits` | `constraints.min_credits` / `max_credits` |
| `--start_date` | `visual.week_1_start` |

---

## Web App

```bash
streamlit run app.py
```

Pick a published semester (or upload a newer HUST export), search and add courses, optionally pin classes or mark courses optional, set credit bounds and blocked times, then press **Xếp lịch**. The app shows the best schedule, with the class codes ready to copy. If no schedule exists, it lists the smallest set of your choices that clash.

The schedule can then be edited, in the table or on the timetable itself (point at a class, or tap it on a phone):

* **Pencil:** switch to another class (or lab) of the course. In the table it opens a list: the current class, then pinned ones, then those that fit, then those that clash. On the timetable, every other time shows as a dashed empty tag, red if it clashes; click one to take it.
* **×:** take the course out, required (marked with a red asterisk) or not. **+** in the table puts it back.

Problems are listed above the schedule, and counted in the timetable's bar (click to list them):

* **Errors**, which make registering impossible: classes that clash, or fewer than 8 / more than 24 credits. Clashing classes are outlined in red.
* **Warnings**, which don't: a missing required course, a class in a blocked time, credits outside the chosen range, closed registration, and so on.

Pressing **Xếp lịch** again replaces the edits with a new best schedule.

Every choice, including the edited schedule, is stored in the page URL (`?s=...`), so a link can be bookmarked or sent to a friend. Nothing is stored on the server.

**Deploying** (Streamlit Community Cloud): connect the GitHub repo, main file `app.py`, Python 3.11+. Publishing a new semester = committing a `data/<semester>/` folder (see [Publishing a semester](#publishing-a-semester)); the app redeploys on push.

---

## Running the Allocator (CLI)

With your virtual environment active, from the repo root:

```bash
python -m schedule_alloc                                          # paths from config.json
python -m schedule_alloc --semester 20262 --course input/course/20262.json
```

Relative paths inside `config.json` resolve against `config.json`'s own folder; paths passed as CLI flags (`--data`, `--course`) resolve against the current directory.

---

## Output

Each run overwrites three files in `paths.output_dir` (default `output/`):

* **`schedule.md`** — a Markdown table of the schedule, with per-class day/time/room/week detail and the registration codes.
* **`schedule.html`** — a self-contained, color-coded weekly grid, with Prev/Next buttons to page through calendar weeks (dates derived from `visual.week_1_start`).
* **`solver.log`** — the full log of the run, including DEBUG detail not shown on the console unless `-v` is passed.

---

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

`tests/test_golden.py` checks the parsed data and the final schedule for the 20261 timetable against snapshots in `tests/golden/`. If a change is meant to alter results, regenerate them with `UPDATE_GOLDEN=1 pytest tests/test_golden.py` and review the diff.

---

## Customization

Credit bounds and the calendar start date are set in `config.json` (see [Pipeline Configuration](#pipeline-configuration-configjson)).

What makes a timetable convenient is defined in code: the weights are the defaults of `Preferences` in `schedule_alloc/models.py`. To add a new kind of penalty, change both `penalty()` in `scoring.py` and `add_penalty_objective()` in `solver.py`; `tests/test_solver.py` checks that they agree.

---

If you find any bugs or want to suggest any improvements, feel free to contact me through email: hoangminhduc.als@gmail.com.
