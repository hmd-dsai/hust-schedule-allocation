# Schedule Allocation - HUST

## Table of Contents

*   [Summary](#summary)
*   [Repository Info](#repository-info)
*   [Setup Guidelines](#setup-guidelines)
    *   [Quick Start (double-click)](#quick-start-double-click)
    *   [Windows Setup (manual)](#windows-setup-manual)
    *   [Mac/Linux Setup (manual)](#maclinux-setup-manual)
*   [Data Preparation](#data-preparation)
*   [Course Configuration](#course-configuration)
*   [Pipeline Configuration (config.json)](#pipeline-configuration-configjson)
    *   [How Diverse Generation Works](#how-diverse-generation-works)
*   [Running the Allocator](#running-the-allocator)
*   [Output](#output)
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
├── .gitignore
├── README.md
├── config.json                 <-- Central configuration (paths, constraints, penalties, solver, visual)
├── requirements.txt
├── run.command                  <-- Double-click launcher (Mac/Linux)
├── run.bat                      <-- Double-click launcher (Windows)
├── docs/
│   └── roadmap.md              <-- Local planning notes (gitignored, not part of the published repo)
├── input/
│   ├── course/
│   │   ├── .json.example       <-- Template for course requests
│   │   └── <semester>.json     <-- User-defined course requests (ignored in git)
│   └── data/
│       └── <raw timetable>.csv | .xlsx   <-- Unmodified university export (ignored in git)
├── output/                      <-- Generated results (ignored in git)
│   ├── schedules.md             <-- Copy of the most recent run (bookmark/refresh-friendly)
│   ├── schedules.html
│   ├── solver.log
│   └── run_<timestamp>/         <-- Full archive of every past run
│       ├── schedules.md
│       ├── schedules.html
│       └── solver.log
└── script/
    ├── main.py                 <-- Entry point: CLI/config loading, CP-SAT model, solver
    ├── prep.py                 <-- Raw file ingestion, header auto-detection, data cleaning
    ├── penalties.py            <-- Scoring logic for feasible solutions
    ├── export.py               <-- Formats solver output to Markdown
    └── visualize.py            <-- Formats solver output to an interactive HTML weekly grid

```

| Component | Description |
| --- | --- |
| **`config.json`** | Single source of truth for file paths, credit bounds, penalty weights, solver limits, and the visual calendar start date. |
| **`input/`** | Contains your raw university data and personal course requests. |
| **`script/`** | The core pipeline. `main.py` orchestrates data ingestion (`prep`), solving, scoring (`penalties`), and formatting (`export`, `visualize`). |
| **`output/`** | Where your final, human-readable timetables (Markdown + HTML) are saved. |

---

## Setup Guidelines

Requires **Python 3.11+** already installed on the machine (`requirements.txt` pins `pandas==3.0.3`, which needs it — older interpreters like 3.8 will fail to install dependencies).

### Quick Start (double-click)

If you'd rather not touch a terminal at all: double-click **`run.command`** (Mac/Linux) or **`run.bat`** (Windows) in the project's root folder.

- The first time, it creates a virtual environment and installs everything automatically (may take a minute or two, needs an internet connection).
- Every time after that, it just runs the allocator directly.
- The window stays open afterward so you can read the output — press Enter/close it when done.
- The whole project folder can be moved or copied anywhere; the launcher always finds its own files regardless of where it's double-clicked from.

On Mac, the first double-click may get blocked by Gatekeeper ("unidentified developer") — right-click the file → **Open** instead, which allows a one-time override.

### Windows Setup (manual)

Open your terminal (Command Prompt or PowerShell) and run:

1. Create a virtual environment: `python -m venv .venv`
2. Activate it: `.venv\Scripts\activate`
3. Install dependencies: `pip install -r requirements.txt`

### Mac/Linux Setup (manual)

Open your terminal and run:

1. Create a virtual environment: `python3 -m venv .venv`
2. Activate it: `source .venv/bin/activate`
3. Install dependencies: `pip install -r requirements.txt`

---

## Data Preparation

The raw timetable no longer needs to be manually cleaned. `script/prep.py` auto-detects the real header row by scanning for the `Mã_lớp` or `Mã_HP` column, so any metadata/title rows above it (e.g. "THỜI KHÓA BIỂU KỲ...") are safely ignored.

1. Download the official HUST timetable, in either `.xlsx` or `.csv` format.
2. Place the file, **unmodified**, into the `input/data/` directory.
3. Point `config.json` (or the `--data` CLI flag) at its filename.

---

## Course Configuration

Your desired classes are defined via a JSON file. Create a file named after the semester (e.g., `20261.json`) inside the `input/course/` directory. You can use the provided `.json.example` as a template.

**JSON Structure:**

```json
{
    "semester": "20261",
    "dateGenerated": "2026/07/29",
    "data": "hust-timetable-20261-official-2026_07_29.csv",
    "courses": [
        {
            "courseID": "MI1131E",
            "courseName": "Calculus III",
            "isRequired": true,
            "kw": [
                "CTTT Data Science, An toàn KG - TA-K70S"
            ],
            "classIDs": []
        },
        {
            "courseID": "PE2501",
            "courseName": "Cầu lông 1",
            "isRequired": false,
            "kw": [],
            "classIDs": ["123456"]
        }
    ]
}

```

* **`courseID`**: (Mã HP) The exact course code from the timetable.
* **`isRequired`**: Set to `true` to force the solver to include it. Set to `false` if it is optional.
* **`kw`**: An array of exact strings to look for in the `Ghi_chú` column (e.g., program restrictions). Leave the array empty `[]` to accept **all** available classes for that course regardless of the program note.
* **`classIDs`**: An array of exact class registration codes (Mã lớp) to lock the solver onto — useful for joining a specific class a friend is already registered in. When non-empty, this **overrides** `kw` matching entirely. If any listed ID isn't found in the timetable, the pipeline raises an error immediately instead of silently ignoring it.
* **`courseName`**: used only as a fallback if the course isn't found in the timetable (typo, not offered, or filtered out entirely) — the timetable's own official name always takes priority when the course is actually found there.
* **`semester`**, **`dateGenerated`**: informational only, not read by the pipeline.

---

## Pipeline Configuration (config.json)

All runtime parameters live in `config.json` at the repo root:

| Key | Description |
| --- | --- |
| `paths.data` | Path to the raw timetable (`.csv` or `.xlsx`). |
| `paths.course` | Path to the course-request JSON. |
| `paths.output_dir` | Directory for generated Markdown/HTML files. |
| `constraints.min_credits` / `max_credits` | Inclusive credit-load bounds enforced by the solver. |
| `penalties.early_morning_threshold` / `early_morning_weight` | Minute-of-day cutoff (default `505` = 08:25) and penalty applied to classes starting earlier. |
| `penalties.late_afternoon_threshold` / `late_afternoon_weight` | Minute-of-day cutoff (default `950` = 15:50) and penalty applied to classes ending later. |
| `penalties.unique_day_weight` | Penalty per distinct weekday you must be on campus. |
| `penalties.gap_day_weight` | Penalty per non-consecutive day gap in your weekly schedule. |
| `solver.solution_limit` | Max number of feasible schedules CP-SAT enumerates **per diversity-generation round** (not a total cap across the whole run — see below). |
| `solver.export_top_n` | Target number of *diverse* schedules to generate. You may get fewer if the course list doesn't have enough real flexibility left to keep satisfying the diversity requirement — see below. |
| `solver.diversity_threshold` | How different each new schedule must be from every schedule already found, before it's accepted. See [How Diverse Generation Works](#how-diverse-generation-works). |
| `visual.week_1_start` | Calendar date (`YYYY-MM-DD`) of Week 1, used to label real dates in the HTML timetable. |

### How Diverse Generation Works

Rather than solving once and taking the top `export_top_n` best-scoring schedules (which tends to return N near-identical schedules that just swap one interchangeable class), the allocator generates them one at a time:

1. Solve for up to `solution_limit` feasible schedules, and keep only the single best-scoring one (by penalty).
2. Before solving again, tell the solver: *"every future schedule must differ from this one by at least `diversity_threshold` points."*
3. Repeat until `export_top_n` schedules have been kept, or the accumulated diversity requirements make it impossible to find another one that's different enough — whichever comes first. (If you ask for 10 and your course list only has enough real flexibility for 6 genuinely distinct options, you'll get 6, not 10 padded-out near-duplicates.)

**What counts as "different"?** Every class is worth `1000 / N` points, where `N` is how many real alternatives its course has (only counting the actual decision points — a lecture+lab combo, or a standalone practicum session; not the internal lecture/lab split, since picking a lab section already implies its lecture). Two schedules' "distance" is the sum of the points for every class that's in one but not the other. A course with only 2 options is worth up to 500 points per class — swapping it alone can satisfy the whole default threshold of `1000`. A wide-open elective with 30 sections is worth only ~33 points per class — nowhere near enough on its own, so the solver can't fake diversity by only ever wiggling something you don't care about; it has to actually change a course that matters.

**Tuning it:**
* **Lower `diversity_threshold`** → schedules can be more similar to each other, but you're more likely to actually get all `export_top_n` of them.
* **Raise `diversity_threshold`** → schedules are guaranteed to differ more substantially, at the cost of possibly getting fewer than `export_top_n` back.
* The default `1000` guarantees *at least* one meaningfully different class per pair of schedules, but — as above — for a very rigid course (2–3 options) that alone can be enough to satisfy the threshold once. If you're seeing two schedules that feel too similar, try raising the threshold a bit (e.g. `1200`–`1500`).

Any of these can be overridden per-run without editing the file, via CLI flags:

```bash
python script/main.py --data input/data/raw.xlsx --course input/course/20261.json --min_credits 16 --max_credits 20 --start_date 2026-08-31
```

| Flag | Overrides |
| --- | --- |
| `--config` | Path to an alternate config file (default: `config.json` in the repo root, regardless of current directory). |
| `-v` / `--verbose` | Show DEBUG-level detail on the console (the log file always captures DEBUG regardless of this flag). |
| `--data` | `paths.data` |
| `--course` | `paths.course` |
| `--min_credits` / `--max_credits` | `constraints.min_credits` / `max_credits` |
| `--start_date` | `visual.week_1_start` |

---

## Running the Allocator

Easiest: double-click `run.command` (Mac/Linux) or `run.bat` (Windows) — see [Quick Start](#quick-start-double-click).

From a terminal, with your virtual environment active, it can be run from **any** directory:

```bash
python script/main.py
```

Relative paths inside `config.json` (`paths.data`, `paths.course`, `paths.output_dir`) resolve against `config.json`'s own location, not your current directory — so the project folder can be moved, copied, or launched from anywhere and still find its own files. The `--config` flag itself defaults to the repo root the same way. Paths passed directly as CLI flags (`--data`, `--course`) are the one exception — those follow normal shell behavior and resolve relative to wherever you're currently standing in the terminal.

---

## Output

Each run writes three files into its own `output/run_<timestamp>/` folder, so nothing accumulates as loose same-named files directly in `output/`:

* **`schedules.md`** — a Markdown table of the (up to) `export_top_n` diverse schedules found, sorted by penalty score, with per-class day/time/room/week detail.
* **`schedules.html`** — a self-contained, color-coded weekly grid for the same schedules, with Prev/Next buttons to page through calendar weeks (dates derived from `visual.week_1_start`).
* **`solver.log`** — the full log of that run (including DEBUG-level detail not shown on the console, unless `-v` was passed), useful for figuring out why a run behaved unexpectedly.

Right after, those same three files are copied up to `output/schedules.md` / `schedules.html` / `solver.log` — a stable "latest" set you can bookmark or keep open in a browser tab and just refresh, instead of hunting through `run_<timestamp>/` folders for the newest one. If a run fails or produces nothing, these stable copies are left untouched (they always reflect the last run that actually succeeded).

Lower penalty score = better schedule.

---

## Customization

Most day-to-day tuning is now done through `config.json` — no code changes needed for credit bounds, penalty weights, or the calendar start date (see [Pipeline Configuration](#pipeline-configuration-configjson)).

If you want to change the *shape* of the scoring logic itself (not just weights), open `script/penalties.py` and edit `calculate_score()` — e.g. to add a brand-new penalty category rather than reweight an existing one.

*(Note: Lower scores are better. The solver minimizes the penalty.)*

---

If you find any bugs or want to suggest any improvements, feel free to contact me through email: hoangminhduc.als@gmail.com.
