"""Golden snapshot of the full pipeline on the 20261 timetable.

Locks in current behaviour before the refactor: the parsed course/class data
(prep output) and the final diverse schedules (class sets + penalty scores).
Any refactor must reproduce these exactly. If a change is *meant* to alter
results, regenerate with:

    UPDATE_GOLDEN=1 pytest tests/test_golden.py

and review the diff of tests/golden/ before committing.
"""
import json
import os

import pytest

import main
import prep

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE_DIR = os.path.join(HERE, "fixtures", "20261")
GOLDEN_DIR = os.path.join(HERE, "golden")

# Pinned here rather than read from config.json, so editing your personal
# config never breaks the snapshot.
CONFIG = {
    "paths": {
        "data": os.path.join(FIXTURE_DIR, "timetable.xlsx"),
        "course": os.path.join(FIXTURE_DIR, "courses.json"),
    },
    "constraints": {"min_credits": 14, "max_credits": 20},
    "penalties": {
        "early_morning_threshold": 505,
        "early_morning_weight": 100,
        "late_afternoon_threshold": 950,
        "late_afternoon_weight": 50,
        "unique_day_weight": 300,
        "gap_day_weight": 50,
    },
    "solver": {"solution_limit": 50, "export_top_n": 10, "diversity_threshold": 1000},
}


def _check_golden(name, actual):
    path = os.path.join(GOLDEN_DIR, name)
    if os.environ.get("UPDATE_GOLDEN"):
        os.makedirs(GOLDEN_DIR, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(actual, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.write("\n")
        pytest.skip(f"golden file {name} updated")
    with open(path, encoding="utf-8") as f:
        expected = json.load(f)
    assert actual == expected


def test_prep_output_matches_golden():
    semester, class_list = prep.preprocess(CONFIG["paths"]["data"], CONFIG["paths"]["course"])
    # Round-trip through JSON so tuples/ints compare the same way as the file.
    actual = json.loads(json.dumps({"semester": semester, "courses": class_list}))
    _check_golden("20261_prep.json", actual)


def test_diverse_schedules_match_golden():
    model, class_vars, class_list, _, class_weights = main.build_schedule(CONFIG)
    top = main.generate_diverse_schedules(
        model, class_vars, class_list, class_weights,
        CONFIG["penalties"],
        batch_limit=CONFIG["solver"]["solution_limit"],
        target_count=CONFIG["solver"]["export_top_n"],
        diversity_threshold=CONFIG["solver"]["diversity_threshold"],
    )
    actual = [
        {"penalty_score": s["penalty_score"], "classes": sorted(s["classes"])}
        for s in top
    ]
    assert actual, "pipeline produced no schedules"
    _check_golden("20261_schedules.json", actual)
