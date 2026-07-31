# Schedule Allocation - HUST

## Table of Contents

*   [Summary](#summary)
*   [Repository Info](#repository-info)
*   [Setup Guidelines](#setup-guidelines)
    *   [Windows Setup](#windows-setup)
    *   [Mac/Linux Setup](#maclinux-setup)
*   [Data Preparation](#data-preparation)
*   [Course Configuration](#course-configuration)
*   [Customization](#customization)

---

## Summary

### Vietnamese

Tool tạo lịch học tối ưu từ thời khóa biểu của Đại học Bách Khoa Hà Nội.

Pipeline sử dụng Google OR-Tools (CP-SAT) để tạo các lịch học khả thi (không trùng lặp), rồi chấm điểm và sắp xếp chúng bằng penalty score (ví dụ, tránh lịch 6h45, tối thiểu số ngày phải vác mặt đến trường, ưu tiên các ngày đến trường liên tiếp nhau) và xuất các lịch học tốt nhất ra file Markdown.

### English

This project automates the process of generating optimal university timetables for Hanoi University of Science and Technology (HUST) students. 

Because university scheduling is a massive combinatorial problem, relying on brute force often fails. This pipeline uses **Google OR-Tools (CP-SAT)** to mathematically guarantee all non-overlapping, valid schedule combinations based on your selected courses. It then scores and ranks these feasible schedules using custom penalty logic (e.g., avoiding 6:45 AM classes, minimizing the number of days on campus, prioritizing consecutive days) and exports the top results to a clean Markdown file.

---

## Repository Info

```text
.
├── .gitignore
├── README.md
├── config.json
├── input/
│   ├── course/
│   │   ├── .json.example
│   │   └── 20261.json          <-- User-defined course requests
│   └── data/
│       └── hust-timetable.csv  <-- Raw timetable data (ignored in git)
├── output/
│   └── top_schedules.md        <-- Generated best schedules (ignored in git)
├── requirements.txt
└── script/
    ├── export.py               <-- Formats solver output to Markdown
    ├── main.py                 <-- OR-Tools allocator (Run this file)
    ├── penalties.py            <-- Scoring logic for feasible solutions
    └── prep.py                 <-- Data preprocessing and cleaning

```

| Component | Description |
| --- | --- |
| **`input/`** | Contains your raw university data and personal schedule requests. |
| **`script/`** | The core pipeline. `main.py` orchestrates data ingestion (`prep`), solving, scoring (`penalties`), and formatting (`export`). |
| **`output/`** | Where your final, human-readable timetables are saved. |

---

## Setup Guidelines

Ensure you have Python 3.8+ installed on your system. It is highly recommended to use a virtual environment to avoid dependency conflicts.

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

The university timetable must be downloaded and manually cleaned before running the script.

1. Download the official HUST timetable (Excel format).
2. Open the file in Excel, Google Sheets, or equivalent.
3. **Delete the first 2 rows.** The file often contains title rows (e.g., "THỜI KHÓA BIỂU KỲ..."). You must delete these so that the actual column headers (`Kỳ`, `Trường_Viện_Khoa`, `Mã_lớp`, etc.) sit exactly on Row 1.
4. Export or Save As a CSV file.
5. Place the downloaded CSV file into the `input/data/` directory.

---

## Course Configuration

Your desired classes are defined via a JSON file. Create a file named after the semester (e.g., `20261.json`) inside the `input/course/` directory. You can use the provided `.json.example` as a template.

**JSON Structure:**

```json
{
    "semester": "2026.1",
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
            ]
        },
        {
            "courseID": "PE2501",
            "courseName": "Cầu lông 1",
            "isRequired": false,
            "separateLTBT": false,
            "hasTN": false,
            "kw": []
        }
    ]
}

```

* **`courseID`**: (Mã HP) The exact course code from the timetable.
* **`isRequired`**: Set to `true` to force the solver to include it. Set to `false` if it is optional.
* **`kw`**: An array of exact strings to look for in the `Ghi_chú` column (e.g., program restrictions). Leave the array empty `[]` to accept **all** available classes for that course regardless of the program note.

---

## Customization

Currently, specific parameters and file paths must be customized directly within the source code.

* **Editing Target Files:** Open `script/main.py`. At the top of the `build_schedule()` function, update `timetable_path` and `course_path` to point to the exact names of the files you placed in your `input/` directories.
* **Tweaking Penalties:** Open `script/penalties.py`. Inside `calculate_score()`, you can freely modify the point values added to the `score` variable.
* Change the threshold for "early morning" classes (currently set to penalize classes before 8:25 AM).
* Change the weights for non-consecutive days or total days on campus.
* *(Note: Lower scores are better. The solver minimizes the penalty).*

Once configured, simply execute `python script/main.py` to generate your optimized schedule in the `output/` folder!

---

If you find any bugs or want to suggest any improvements, feel free to contact me through email: hoangminhduc.als@gmail.com.