import prep
import penalties
import export
import visualize
import logging_setup

from ortools.sat.python import cp_model
import argparse
import json
import logging
import os
import shutil
from datetime import datetime

logger = logging.getLogger(__name__)

# Repo root, computed from this file's own location (script/main.py -> repo root)
# so the tool works regardless of the caller's current working directory.
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Integer scale used to turn each course's inverse-flexibility (1/N) into a CP-SAT-
# friendly integer weight (see docs/ortools-update-3.md). Fixed rather than
# configurable: only the ratio between this and config.json's diversity_threshold
# actually matters, so exposing both would just be a redundant degree of freedom.
DIVERSITY_WEIGHT_SCALE = 1000


def _anchor_path(path, base_dir):
    """Resolves a possibly-relative path against base_dir. Absolute paths pass through
    unchanged."""
    if os.path.isabs(path):
        return path
    return os.path.join(base_dir, path)


def _validate_config(config, config_path):
    """Fail fast with a clear message if config.json is missing required structure."""
    required = {
        "paths": ["data", "course", "output_dir"],
        "constraints": ["min_credits", "max_credits"],
        "solver": ["solution_limit", "export_top_n", "diversity_threshold"],
    }
    for section, keys in required.items():
        if section not in config:
            raise ValueError(f"Config file '{config_path}' is missing required key '{section}'.")
        for key in keys:
            if key not in config[section]:
                raise ValueError(
                    f"Config file '{config_path}' is missing required key '{section}.{key}'."
                )


def load_config():
    """Loads defaults from JSON, then overrides with any provided CLI arguments.
    Returns (config, verbose)."""

    # Setup argparse
    parser = argparse.ArgumentParser(description="HUST Schedule Allocator")
    parser.add_argument("--config", type=str, default=os.path.join(PROJECT_ROOT, "config.json"), help="Path to the config file (default: config.json in the repo root, regardless of current directory)")
    parser.add_argument("--data", type=str, help="Override path to the university timetable CSV")
    parser.add_argument("--course", type=str, help="Override path to the requested courses JSON")
    parser.add_argument("--min_credits", type=int, help="Override minimum credits limit")
    parser.add_argument("--max_credits", type=int, help="Override maximum credits limit")
    parser.add_argument("--start_date", type=str, help="Override Week 1 Start Date (YYYY-MM-DD)")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable DEBUG-level console logging")

    args = parser.parse_args()

    # Load the base JSON config
    if not os.path.exists(args.config):
        raise FileNotFoundError(f"Configuration file not found: {args.config}")

    with open(args.config, 'r', encoding='utf-8') as f:
        try:
            config = json.load(f)
        except json.JSONDecodeError as e:
            raise ValueError(f"Config file '{args.config}' is not valid JSON: {e}") from e

    _validate_config(config, args.config)

    # Resolve relative paths.* entries against the config file's own directory
    # (not the current working directory) so the project stays runnable/relocatable
    # regardless of where the user launches it from. Absolute paths are untouched.
    config_dir = os.path.dirname(os.path.abspath(args.config))
    config["paths"]["data"] = _anchor_path(config["paths"]["data"], config_dir)
    config["paths"]["course"] = _anchor_path(config["paths"]["course"], config_dir)
    config["paths"]["output_dir"] = _anchor_path(config["paths"]["output_dir"], config_dir)

    # 3. Override JSON defaults with CLI arguments if they were provided
    # (CLI-provided paths are left CWD-relative, as normal shell semantics expect)
    if args.data:
        config["paths"]["data"] = args.data
    if args.course:
        config["paths"]["course"] = args.course
    if args.min_credits is not None:
        config["constraints"]["min_credits"] = args.min_credits
    if args.max_credits is not None:
        config["constraints"]["max_credits"] = args.max_credits
    if args.start_date:
        if "visual" not in config:
            config["visual"] = {}
        config["visual"]["week_1_start"] = args.start_date

    return config, args.verbose

def build_schedule(config):
    # Configure here
    timetable_path = config["paths"]["data"]
    course_path = config["paths"]["course"]
    min_credit = config["constraints"]["min_credits"]
    max_credit = config["constraints"]["max_credits"]

    if min_credit > max_credit:
        raise ValueError(
            f"Invalid credit constraints: min_credits ({min_credit}) exceeds "
            f"max_credits ({max_credit}). Check config.json or "
            "--min_credits/--max_credits overrides."
        )

    semester, class_list = prep.preprocess(timetable_path, course_path)

    model = cp_model.CpModel()

    all_intervals = []
    class_vars = {} # boolean, keys are class IDs

    # Constraint 1: no overlap

    for crs in class_list:
        for cls in crs["classesReg"] + crs["classesTN"]:
            class_id = cls["classID"]
            class_vars[class_id] = model.NewBoolVar(f'sel_{class_id}')

            for i, interval in enumerate(cls["intervals"]):
                if not interval["weeks"]:
                    logger.warning(
                        f"Class '{class_id}' interval #{i} has an empty 'weeks' list "
                        "- it will be UNCONSTRAINED by no-overlap logic (no conflict "
                        "checking applied). Likely caused by malformed 'Tuần' data "
                        "upstream."
                    )

                for week in interval["weeks"]:
                    week_offset = (week - 1) * 10080
                    
                    start = week_offset + interval["absStart"]
                    end = week_offset + interval["absEnd"]
                    dur = end - start

                    tmp = model.NewOptionalIntervalVar(
                        start,
                        dur,
                        end,
                        class_vars[class_id], 
                        f'interval_{class_id}_{i}_wk{week}'
                    )

                    all_intervals.append(tmp)

    model.AddNoOverlap(all_intervals)

    # Constraint 2: LT/BT/TN

    # Per-class weights for the diversity-generation Hamming distance (see
    # docs/ortools-update-3.md): computed here, alongside the constraints that
    # define each course's real options, so it can never drift out of sync with
    # them. Restricted to primary_vars (LT+BT/BT) + TN classes - plain 'LT'
    # classes are excluded since they're slaved to their BT via the equality
    # constraint below, not an independent decision, and including them would
    # just add redundant noise to the distance calculation. A course with fewer
    # options (lower N) gets a higher weight, so the solver can't "fake"
    # diversity by only ever wiggling a wide-open elective.
    class_weights = {}

    for course in class_list:
        req = course['isRequired']

        # LT / BT / LT+BT
        ltbt_classes = [c for c in course['classesReg'] if c['type'] == 'LT+BT']
        bt_classes = [c for c in course['classesReg'] if c['type'] == 'BT']
        lt_classes = [c for c in course['classesReg'] if c['type'] == 'LT']

        bucketed_ids = {c['classID'] for c in ltbt_classes + bt_classes + lt_classes}
        for c in course['classesReg']:
            if c['classID'] not in bucketed_ids:
                logger.warning(
                    f"Class '{c['classID']}' in course '{course['courseID']}' has an "
                    f"unrecognized type '{c['type']}' (expected LT, BT, or LT+BT) - it "
                    "will float UNCONSTRAINED by the LT/BT selection logic."
                )

        primary_vars = [class_vars[c['classID']] for c in ltbt_classes + bt_classes] # only cares about BT / LT+BT
        
        if primary_vars:
            if req:
                model.AddExactlyOne(primary_vars)
            else:
                model.AddAtMostOne(primary_vars)
        elif req and course['classesReg']:
            # classesReg has entries (e.g. LT-only sections) but none are BT/LT+BT,
            # so nothing would actually be enforced/selectable for this required course.
            raise ValueError(
                f"CRITICAL ERROR: Required course '{course['courseID']}' only matched "
                "LT (lecture-only) sections with no linked BT/LT+BT class to select "
                "from. Cannot enforce selection for this course - check the timetable data."
            )

        # Link LT to BT
        for lt in lt_classes:
            lt_id = lt['classID']
            lt_var = class_vars[lt_id]
            
            pointing_bts = [class_vars[c['classID']] for c in bt_classes if c['attachedClassID'] == lt_id]

            if not pointing_bts:
                logger.warning(
                    f"LT class '{lt_id}' in course '{course['courseID']}' has no BT "
                    "class pointing to it via attachedClassID - it will be permanently "
                    "unselectable (forced to 0)."
                )

            model.Add(lt_var == sum(pointing_bts))

        # TN
        if course['classesTN']:
            tn_vars = [class_vars[c['classID']] for c in course['classesTN']]
            if req:
                model.AddExactlyOne(tn_vars)
            else:
                model.AddAtMostOne(tn_vars)

        # Diversity weighting: N = this course's total number of real options
        # (primary + TN combined). Fewer options -> higher weight, so a swap here
        # counts for more toward the diversity threshold than an easy, wide-open
        # elective swap would.
        weighted_classes = ltbt_classes + bt_classes + course['classesTN']
        n_options = len(weighted_classes)
        if n_options > 0:
            weight = DIVERSITY_WEIGHT_SCALE // n_options
            for c in weighted_classes:
                class_weights[c['classID']] = weight

    # Constraint 3: credits
    total_credits = 0
    for course in class_list:
        primary_vars = []
        for cls in course['classesReg']:
            if cls['type'] in ['LT+BT', 'BT']:
                primary_vars.append(class_vars[cls['classID']])
        total_credits += sum(primary_vars) * course['credits']
    
    model.Add(total_credits >= min_credit)
    model.Add(total_credits <= max_credit)

    return model, class_vars, class_list, semester, class_weights


class ScheduleCollector(cp_model.CpSolverSolutionCallback):
    def __init__(self, class_vars, limit=100):
        cp_model.CpSolverSolutionCallback.__init__(self)
        self._class_vars = class_vars
        self._limit = limit
        self._solution_count = 0
        self.schedules = []
        self.limit_hit = False

    def on_solution_callback(self):
        self._solution_count += 1

        selected_classes = []
        for class_id, var in self._class_vars.items():
            if self.Value(var):
                selected_classes.append(class_id)

        self.schedules.append({
            "solution_index": self._solution_count,
            "classes": selected_classes
        })

        if self._solution_count >= self._limit:
            self.limit_hit = True
            self.StopSearch()

def solve_model(model, class_vars, limit=500):
    solver = cp_model.CpSolver()
    solver.parameters.enumerate_all_solutions = True
    collector = ScheduleCollector(class_vars, limit=limit)

    logger.info("Solving model...")
    status = solver.Solve(model, collector)

    logger.info(f"Solver status: {solver.StatusName(status)}")
    if collector.limit_hit:
        logger.warning(
            f"Solution limit ({limit}) reached - search stopped early; more "
            "schedules may exist beyond this cap."
        )
    else:
        logger.info(
            f"Found {len(collector.schedules)} schedule(s); search exhausted all "
            "possibilities naturally."
        )

    return collector.schedules


def generate_diverse_schedules(model, class_vars, class_list, class_weights, penalties_cfg,
                                batch_limit, target_count, diversity_threshold):
    """Iterative Diverse Generation (see docs/ortools-update-3.md): repeatedly solves a
    small batch, keeps only the single best-scoring schedule from each batch, then
    injects a weighted Hamming distance constraint before the next iteration requiring
    every future schedule to differ from this one by at least `diversity_threshold`
    weighted units. Unlike banning a specific class outright, no option is ever made
    permanently unreachable - a class can still reappear later as long as enough else
    changes alongside it, which is what avoids the DFS-style search truncation a plain
    "ban the bottleneck class" approach would cause.
    """
    top_schedules = []

    for iteration in range(target_count):
        schedules = solve_model(model, class_vars, limit=batch_limit)

        if not schedules:
            logger.warning(
                f"Diverse generation stopped after {len(top_schedules)}/{target_count} "
                "schedules - the accumulated diversity constraints made the model "
                "INFEASIBLE."
            )
            break

        ranked = penalties.sort_schedules(schedules, class_list, penalties_cfg)
        winner = ranked[0]
        top_schedules.append(winner)

        # Restrict to the weighted universe (primary_vars + TN classes) - anything
        # else (e.g. a slaved LT class) isn't an independent decision and is excluded.
        selected_set = set(winner["classes"]) & class_weights.keys()
        weight_sum_in_s = sum(class_weights[cid] for cid in selected_set)

        # sum_{i not in S} W_i*V_i - sum_{i in S} W_i*V_i >= D_target - sum_{i in S} W_i
        not_in_s_terms = [
            class_weights[cid] * class_vars[cid]
            for cid in class_weights
            if cid not in selected_set
        ]
        in_s_terms = [class_weights[cid] * class_vars[cid] for cid in selected_set]

        model.Add(sum(not_in_s_terms) - sum(in_s_terms) >= diversity_threshold - weight_sum_in_s)

        logger.info(
            f"Diverse generation {iteration + 1}/{target_count}: kept schedule "
            f"(penalty {winner['penalty_score']}); future schedules must now differ "
            f"from it by >= {diversity_threshold} weighted units."
        )

    top_schedules.sort(key=lambda x: x["penalty_score"])
    return top_schedules


if __name__ == "__main__":
    timestamp = datetime.now().strftime("%Y%m%d_%H%M")

    config, verbose = load_config()

    # Every artifact from this run lives together in output/run_<timestamp>/,
    # instead of accumulating as loose same-named-but-timestamped files directly
    # in output/.
    run_dir = logging_setup.setup_logging(config["paths"]["output_dir"], timestamp, verbose=verbose)

    model, class_vars, raw_class_list, semester, class_weights = build_schedule(config)
    logger.info("Model built successfully.")

    top_schedules = generate_diverse_schedules(
        model, class_vars, raw_class_list, class_weights,
        config["penalties"],
        batch_limit=config["solver"]["solution_limit"],
        target_count=config["solver"]["export_top_n"],
        diversity_threshold=config["solver"]["diversity_threshold"],
    )

    if top_schedules:
        # export to markdown
        export.to_markdown(
            top_schedules,
            raw_class_list,
            semester=semester,
            run_dir=run_dir,
            top_n=len(top_schedules)
        )

        # export to HTML/CSS
        visualize.to_html(
            top_schedules,
            raw_class_list,
            config=config,
            semester=semester,
            run_dir=run_dir,
            top_n=len(top_schedules)
        )
    else:
        logger.warning("No schedules to export - model is INFEASIBLE from the start.")

    # Refresh a stable "latest" copy directly in output/ - bookmarkable/
    # refreshable without hunting for the newest run_<timestamp>/ folder. Only
    # ever reflects the last run that actually produced that file; a failed or
    # empty run leaves whatever was there from the last successful one alone.
    for handler in logging.getLogger().handlers:
        handler.flush()
    for filename in ("schedules.md", "schedules.html", "solver.log"):
        src = os.path.join(run_dir, filename)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(config["paths"]["output_dir"], filename))