# Schedule Allocation - HUST

## Table of Contents

*   [Summary](#summary)
*   [Repository Info](#repository-info)
*   [Setup Guidelines](#setup-guidelines)
*   [Data Preparation](#data-preparation)
*   [Course Configuration](#course-configuration)
*   [Pipeline Configuration (config.json)](#pipeline-configuration-configjson)
    *   [How Diverse Generation Works](#how-diverse-generation-works)
*   [Web App](#web-app)
*   [Running the Allocator (CLI)](#running-the-allocator-cli)
*   [Output](#output)
*   [Tests](#tests)
*   [Customization](#customization)

---

## Summary

### Vietnamese

Tool tạo lịch học tối ưu từ thời khóa biểu của Đại học Bách Khoa Hà Nội.

Pipeline sử dụng Google OR-Tools (CP-SAT) để tạo các lịch học khả thi (không trùng lặp), rồi chấm điểm và sắp xếp chúng bằng penalty score (ví dụ, tránh lịch 6h45, tối thiểu số ngày phải vác mặt đến trường, ưu tiên các ngày đến trường liên tiếp nhau) và xuất các lịch học tốt nhất ra file Markdown và một thời khóa biểu HTML trực quan theo tuần.

### English

This project automates the process of generating optimal university timetables for Hanoi University of Science and Technology (HUST) students.

Because university scheduling is a massive combinatorial problem, relying on brute force often fails. This pipeline uses **Google OR-Tools (CP-SAT)** to mathematically guarantee all non-overlapping, valid schedule combinations based on your selected courses. It then scores and ranks these feasible schedules using custom penalty logic (e.g., avoiding 6:45 AM classes, minimizing the number of days on campus, prioritizing consecutive days) and exports the top results to a Markdown table **and** an interactive, week-by-week HTML timetable.

---

## Repository Info

```text
.
├── app.py                      <-- Streamlit web app (`streamlit run app.py`)
├── config.json                 <-- CLI configuration (paths, constraints, penalties, solver, visual)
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
├── output/                      <-- schedules.md, schedules.html, solver.log (ignored in git)
├── schedule_alloc/              <-- Core package (no file I/O except cli.py)
│   ├── catalog.py              <-- Published semesters in data/, week-number -> date anchor
│   ├── models.py               <-- Dataclasses: Course, Section, Interval, Preferences, ...
│   ├── timetable.py            <-- Reads the raw export, auto-detects the header row
│   ├── validation.py           <-- Data problem messages, comparing two versions of a file
│   ├── check.py                <-- `python -m schedule_alloc.check`: check a timetable before publishing
│   ├── selection.py            <-- Course requests -> sections the solver may pick; request JSON
│   ├── solver.py               <-- CP-SAT model + iterative diverse generation
│   ├── scoring.py              <-- Penalty score of a schedule
│   ├── render.py               <-- Markdown and interactive HTML output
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
    "label": "20261 (chính thức, 29/07/2026)",
    "timetable": "timetable.xlsx",
    "week_1_start": "2026-08-31"
}
```

`week_1_start` is the Monday of **week 1 in the timetable's own week numbering**. HUST numbers weeks across the academic year (2026.1 starts at week 2, 2026.2 at week 22, after Tết in weeks 23–24), so it's the "Tuần 1" date from that year's *Khung kế hoạch năm học* and is the same for every semester of that year. Commit and push to publish; run it with `--semester 20261`.

**Updates during registration season:** HUST re-issues the timetable several times. Replace the file in the semester's folder (update the date in `label`), commit and push. Shared links keep working; if a link pins a class that no longer exists, the app says so and drops that pin.

**Check before you commit:**

```bash
python -m schedule_alloc.check          # everything in data/
python -m schedule_alloc.check 20261    # one semester
python -m schedule_alloc.check new.xlsx --against old.xlsx
```

It says whether the file is usable and lists what was left out, plus the classes added, removed, cancelled, moved or closed since the last commit. `pytest` also fails if a published file isn't usable.

**Unofficial / draft timetables:** put them in a folder ending in `-draft` (e.g. `data/20262-draft/`, same `meta.json` format). These folders are git-ignored, so they work locally (marked as a draft in the app) but are never published. Once the official file is published under the same semester code, it takes precedence over the draft.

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
* **`isRequired`**: `true` forces the solver to include it; `false` makes it optional.
* **`classIDs`**: Class codes (Mã lớp) to lock onto, e.g. to join a friend's class. Pins apply per group: pinning a lecture/exercise class still lets the solver choose any lab (TN), and vice versa. Pinning a BT keeps the LT it is attached to. An ID that isn't in the course is an error.
* Every section of a course is considered: the `Ghi_chú` note doesn't restrict who can register. The old `kw` field is ignored, as are `courseName`, `dateGenerated` and `data`.

---

## Pipeline Configuration (config.json)

All runtime parameters live in `config.json` at the repo root:

Penalties are counted **week by week** from the classes that actually meet that week, then summed over the semester (shown as an average per week). Classes sharing a slot on alternating weeks therefore count once a week, and part-semester courses weigh proportionally less.

| Key | Description |
| --- | --- |
| `semester` | Optional. Use a published `data/<semester>/` timetable and its week dates instead of `paths.data` / `visual.week_1_start`. |
| `paths.data` | Path to the raw timetable (`.csv` or `.xlsx`). Not needed when `semester` is set. |
| `paths.course` | Path to the course-request JSON. |
| `paths.output_dir` | Directory for generated Markdown/HTML files. |
| `constraints.min_credits` / `max_credits` | Inclusive credit-load bounds enforced by the solver. |
| `penalties.early_morning_threshold` / `early_morning_weight` | Minute-of-day cutoff (default `505` = 08:25) and penalty applied to classes starting earlier. |
| `penalties.late_afternoon_threshold` / `late_afternoon_weight` | Minute-of-day cutoff (default `950` = 15:50) and penalty applied to classes ending later. |
| `penalties.unique_day_weight` | Penalty per distinct weekday you must be on campus. |
| `penalties.gap_day_weight` | Penalty per empty weekday between two campus days (Mon + Thu = 2 empty days). |
| `solver.export_top_n` | Target number of *diverse* schedules. You may get fewer if the course list doesn't have enough real flexibility — see below. |
| `solver.diversity_ratio` | How different each new schedule must be from every one already found, as a fraction (0–1] of the largest possible difference for your course list. Default `0.3`. See [How Diverse Generation Works](#how-diverse-generation-works). |
| `visual.week_1_start` | Calendar date (`YYYY-MM-DD`) of Week 1, used to label real dates in the HTML timetable. |

### How Diverse Generation Works

The penalty score is built into the CP-SAT model as the objective, so the solver finds the **lowest-penalty** schedule directly (not the best of a sample). Schedules are then generated one at a time:

1. Find the lowest-penalty schedule and keep it.
2. Require every later schedule to differ from it by at least the diversity threshold.
3. Repeat until `export_top_n` schedules are kept, or no schedule different enough is left — you get fewer rather than near-duplicates.

**What counts as "different"?** Only what changes how your week looks. Each course has one or two independent choices (its lecture/exercise pick, and its lab pick if it has one). Within a choice, sections meeting at exactly the same weekly times count as one *option* — swapping to another section at the same times (different room or class code) is not a difference.

Each choice is worth `1000 / N` points, where `N` is its number of distinct time options, so a course with 2 options matters more than one with 30. Two schedules' distance is twice the points of every choice whose time option differs. The threshold is `diversity_ratio` × the largest distance possible for your course list (at least 1), so it adapts to any course list.

**Tuning it:** lower `diversity_ratio` → more schedules, more similar to each other; higher → fewer, more distinct schedules.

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

Pick a published semester (or upload a newer HUST export), search and add courses, optionally pin classes or mark courses optional, set credit bounds, preferences and blocked times, then press **Xếp lịch**. Each result has the class codes ready to copy, a class table and the weekly grid. If no schedule exists, the app lists the smallest set of your choices that clash.

Every choice is stored in the page URL (`?s=...`), so a link can be bookmarked or sent to a friend. Nothing is stored on the server.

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

* **`schedules.md`** — a Markdown table of the (up to) `export_top_n` diverse schedules, sorted by penalty score, with per-class day/time/room/week detail and the registration codes.
* **`schedules.html`** — a self-contained, color-coded weekly grid for the same schedules, with Prev/Next buttons to page through calendar weeks (dates derived from `visual.week_1_start`).
* **`solver.log`** — the full log of the run, including DEBUG detail not shown on the console unless `-v` is passed.

Lower penalty score = better schedule.

---

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

`tests/test_golden.py` checks the parsed data and the final schedules for the 20261 timetable against snapshots in `tests/golden/`. If a change is meant to alter results, regenerate them with `UPDATE_GOLDEN=1 pytest tests/test_golden.py` and review the diff.

---

## Customization

Most day-to-day tuning is now done through `config.json` — no code changes needed for credit bounds, penalty weights, or the calendar start date (see [Pipeline Configuration](#pipeline-configuration-configjson)).

If you want to change the *shape* of the scoring logic itself (not just weights), open `schedule_alloc/scoring.py` and edit `penalty()` (and add the weight to `Preferences` in `models.py`) — e.g. to add a brand-new penalty category rather than reweight an existing one.

*(Note: Lower scores are better. The solver minimizes the penalty.)*

---

If you find any bugs or want to suggest any improvements, feel free to contact me through email: hoangminhduc.als@gmail.com.
