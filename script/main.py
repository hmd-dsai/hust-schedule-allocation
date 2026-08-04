from ortools.sat.python import cp_model
import prep
import penalties
import export

def build_schedule():
    # Configure here
    timetable_path = "input/data/hust-timetable-20261-official-2026_07_29.csv"
    course_path = "input/course/20261.json"
    min_credit = 12
    max_credit = 28

    class_list = prep.preprocess(timetable_path, course_path)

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

    return model, class_vars, class_list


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

def solve_model(model, class_vars):
    solver = cp_model.CpSolver()
    solver.parameters.enumerate_all_solutions = True
    collector = ScheduleCollector(class_vars, limit=500)
    
    print("Solving model...")
    status = solver.Solve(model, collector)
    
    print(f"Status: {solver.StatusName(status)}")
    print(f"Schedules found: {len(collector.schedules)}")
    
    return collector.schedules

if __name__ == "__main__":
    model, class_vars, raw_class_list = build_schedule()
    print("Model built successfully.")
    
    schedules = solve_model(model, class_vars)

    if schedules:
        # sort solutions by penalties
        print("Scoring and sorting schedules...")
        ranked_schedules = penalties.sort_schedules(schedules, raw_class_list)

        export.to_markdown(ranked_schedules, raw_class_list, semester="20261", output_dir="output", top_n=5)
    else:
        print("No schedules to export (Model INFEASIBLE).")