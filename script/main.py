from ortools.sat.python import cp_model
import prep

def build_schedule():
    # Configure here
    timetable_path = "input/data/hust-timetable-20261-official-2026_07_29.csv"
    course_path = "input/course/20261.json"
    class_list = prep.preprocess(timetable_path, course_path)

    model = cp_model.CpModel()

    all_intervals = []
    class_vars = {} # boolean, keys are class IDs

    # Constraint 1: no overlapp

    for crs in class_list:
        for cls in crs["classesReg"] + crs["classesTN"]:
            class_id = cls["classID"]
            class_vars[class_id] = model.NewBoolVar(f'sel_{class_id}')

            for i, interval in enumerate(cls["intervals"]):
                start = interval["absStart"]
                end = interval["absEnd"]
                dur = end - start

                tmp = model.NewOptionalIntervalVar(
                    start,
                    dur,
                    end,
                    class_vars[class_id], # bool var
                    f'interval_{class_id}_{i}'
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

    return model, class_vars


if __name__ == "__main__":
    name, class_vars = build_schedule()
    print("Model built")