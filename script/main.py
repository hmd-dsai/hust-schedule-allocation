import prep
import penalties
import export
import visualize

from ortools.sat.python import cp_model
import argparse
import json
import os

def load_config():
    """Loads defaults from JSON, then overrides with any provided CLI arguments."""
    
    # Setup argparse
    parser = argparse.ArgumentParser(description="HUST Schedule Allocator")
    parser.add_argument("--config", type=str, default="config.json", help="Path to the config file")
    parser.add_argument("--data", type=str, help="Override path to the university timetable CSV")
    parser.add_argument("--course", type=str, help="Override path to the requested courses JSON")
    parser.add_argument("--min_credits", type=int, help="Override minimum credits limit")
    parser.add_argument("--max_credits", type=int, help="Override maximum credits limit")
    parser.add_argument("--start_date", type=str, help="Override Week 1 Start Date (YYYY-MM-DD)")
    
    args = parser.parse_args()

    # Load the base JSON config
    if not os.path.exists(args.config):
        raise FileNotFoundError(f"Configuration file not found: {args.config}")
        
    with open(args.config, 'r', encoding='utf-8') as f:
        config = json.load(f)

    # 3. Override JSON defaults with CLI arguments if they were provided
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

    return config

def build_schedule(config):
    # Configure here
    timetable_path = config["paths"]["data"]
    course_path = config["paths"]["course"]
    min_credit = config["constraints"]["min_credits"]
    max_credit = config["constraints"]["max_credits"]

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
                for week in cls["weeks"]:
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

    for course in class_list:
        req = course['isRequired']
        
        # LT / BT / LT+BT
        ltbt_classes = [c for c in course['classesReg'] if c['type'] == 'LT+BT']
        bt_classes = [c for c in course['classesReg'] if c['type'] == 'BT']
        lt_classes = [c for c in course['classesReg'] if c['type'] == 'LT']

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
            
            model.Add(lt_var == sum(pointing_bts))

        # TN
        if course['classesTN']:
            tn_vars = [class_vars[c['classID']] for c in course['classesTN']]
            if req:
                model.AddExactlyOne(tn_vars)
            else:
                model.AddAtMostOne(tn_vars)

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

    return model, class_vars, class_list, semester


class ScheduleCollector(cp_model.CpSolverSolutionCallback):
    def __init__(self, class_vars, limit=100):
        cp_model.CpSolverSolutionCallback.__init__(self)
        self._class_vars = class_vars
        self._limit = limit
        self._solution_count = 0
        self.schedules = []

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
            self.StopSearch()

def solve_model(model, class_vars, limit=500):
    solver = cp_model.CpSolver()
    solver.parameters.enumerate_all_solutions = True
    collector = ScheduleCollector(class_vars, limit=limit)
    
    print("Solving model...")
    status = solver.Solve(model, collector)
    
    print(f"Status: {solver.StatusName(status)}")
    print(f"Schedules found: {len(collector.schedules)}")
    
    return collector.schedules

if __name__ == "__main__":
    config = load_config()
    
    model, class_vars, raw_class_list, semester = build_schedule(config)
    print("Model built successfully.")

    schedules = solve_model(model, class_vars, limit=config["solver"]["solution_limit"])

    if schedules:
        # sort solutions by penalties
        print("Scoring and sorting schedules...")
        ranked_schedules = penalties.sort_schedules(schedules, raw_class_list, config["penalties"])

        # export to markdown
        export.to_markdown(
            ranked_schedules,
            raw_class_list,
            semester=semester,
            output_dir=config["paths"]["output_dir"],
            top_n=config["solver"]["export_top_n"]
        )

        # export to HTML/CSS
        visualize.to_html(
            ranked_schedules,
            raw_class_list,
            config=config,
            semester=semester,
            output_dir=config["paths"]["output_dir"],
            top_n=config["solver"]["export_top_n"]
        )
    else:
        print("No schedules to export (Model INFEASIBLE).")