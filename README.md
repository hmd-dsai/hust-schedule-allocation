# Schedule Allocation - HUST

## Table of Contents

*   [Summary](#summary)
*   [Repository Info](#repository-info)
*   [Setup Guidelines](#setup-guidelines)
    *   [Windows Setup](#windows-setup)
    *   [Mac/Linux Setup](#maclinux-setup)
*   [Data Preparation](#data-preparation)
*   [Course Configuration](#course-configuration)
*   [Pipeline Configuration (config.json)](#pipeline-configuration-configjson)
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
├── docs/
│   └── roadmap.md              <-- Local planning notes (gitignored, not part of the published repo)
├── input/
│   ├── course/
│   │   ├── .json.example       <-- Template for course requests
│   │   └── <semester>.json     <-- User-defined course requests (ignored in git)
│   └── data/
│       └── <raw timetable>.csv | .xlsx   <-- Unmodified university export (ignored in git)
├── output/                      <-- Generated results (ignored in git)
│   ├── schedules-<semester>-<timestamp>.md
│   └── visual-schedules-<timestamp>.html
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

It is highly recommended to use a virtual environment to avoid dependency conflicts.

> **Note:** `requirements.txt` pins `pandas==3.0.3`, which requires **Python 3.11+**. Older interpreters (e.g. 3.8) will fail to install dependencies.

### Windows Setup

Open your terminal (Command Prompt or PowerShell) and run:

1. Create a virtual environment: `python -m venv .venv`
2. Activate it: `.venv\Scripts\activate`
3. Install dependencies: `pip install -r requirements.txt`

### Mac/Linux Setup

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
            "separateLTBT": true,
            "hasTN": false,
            "kw": [
                "CTTT Data Science, An toàn KG - TA-K70S"
            ],
            "classIDs": []
        },
        {
            "courseID": "PE2501",
            "courseName": "Cầu lông 1",
            "isRequired": false,
            "separateLTBT": false,
            "hasTN": false,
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
* **`courseName`**, **`semester`**, **`dateGenerated`**: informational only, not read by the pipeline.
* **`separateLTBT`**, **`hasTN`**: reserved fields, **not currently consumed** by `prep.py` or `main.py` — the solver already auto-detects LT/BT/TN structure from the `Loại_lớp` column, so editing these has no effect yet.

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
| `solver.solution_limit` | Max number of feasible schedules CP-SAT will enumerate before stopping. |
| `solver.export_top_n` | Number of best-scoring schedules to write to the Markdown/HTML output. |
| `visual.week_1_start` | Calendar date (`YYYY-MM-DD`) of Week 1, used to label real dates in the HTML timetable. |

Any of these can be overridden per-run without editing the file, via CLI flags:

```bash
python script/main.py --data input/data/raw.xlsx --course input/course/20261.json --min_credits 16 --max_credits 20 --start_date 2026-08-31
```

| Flag | Overrides |
| --- | --- |
| `--config` | Path to an alternate config file (default `config.json`). |
| `--data` | `paths.data` |
| `--course` | `paths.course` |
| `--min_credits` / `--max_credits` | `constraints.min_credits` / `max_credits` |
| `--start_date` | `visual.week_1_start` |

---

## Running the Allocator

From the repository root, with your virtual environment active:

```bash
python script/main.py
```

Run it from the repo root — the default `--config config.json` path and `paths.output_dir` are both resolved relative to the current working directory, not to the script's location.

---

## Output

Each run generates two timestamped files in `output/`:

* **`schedules-<semester>-<timestamp>.md`** — a Markdown table of the top `export_top_n` schedules, sorted by penalty score, with per-class day/time/room/week detail.
* **`visual-schedules-<timestamp>.html`** — a self-contained, color-coded weekly grid for the same schedules, with Prev/Next buttons to page through calendar weeks (dates derived from `visual.week_1_start`).

Lower penalty score = better schedule.

---

## Customization

Most day-to-day tuning is now done through `config.json` — no code changes needed for credit bounds, penalty weights, or the calendar start date (see [Pipeline Configuration](#pipeline-configuration-configjson)).

If you want to change the *shape* of the scoring logic itself (not just weights), open `script/penalties.py` and edit `calculate_score()` — e.g. to add a brand-new penalty category rather than reweight an existing one.

*(Note: Lower scores are better. The solver minimizes the penalty.)*

---

If you find any bugs or want to suggest any improvements, feel free to contact me through email: hoangminhduc.als@gmail.com.
