import json
import re
import pandas as pd
from typing import TypedDict, List, Optional

class Interval(TypedDict):
    dotw: int
    dayStart: int
    dayEnd: int
    absStart: int # minutes since 00:00 Monday
    absEnd: int

class ClassInfo(TypedDict):
    classID: str
    type: str
    attachedClassID: Optional[str]
    intervals: List[Interval]
    weeks: List[int]

class CourseObj(TypedDict):
    courseID: str
    courseName: str
    isRequired: bool
    credits: int
    classesReg: List[ClassInfo] # LT / BT / LT+BT
    classesTN: List[ClassInfo] # TN


def _resolve_time(time_str, dotw):
    """Parses '1505-1730' and '3.0' into the required time dictionary."""
    if pd.isna(time_str) or pd.isna(dotw): 
        return None

    try:
        start_str, end_str = str(time_str).split('-')
        start_hour, start_min = int(start_str[:2]), int(start_str[2:])
        end_hour, end_min = int(end_str[:2]), int(end_str[2:])

        day_start = (start_hour * 60) + start_min
        day_end = (end_hour * 60) + end_min
        
        day_offset = (int(dotw) - 2) * 1440

        return {
            "dotw": int(dotw),
            "dayStart": day_start,
            "dayEnd": day_end,
            "absStart": day_offset + day_start,
            "absEnd": day_offset + day_end
        }
    except Exception:
        return None


def _resolve_weeks(week_str):
    """Parses '2-9,11-18' into a flat list of integers."""
    if pd.isna(week_str): 
        return []
        
    weeks = []
    for part in str(week_str).split(','):
        if '-' in part:
            start, end = part.split('-')
            weeks.extend(range(int(start), int(end) + 1))
        else:
            weeks.append(int(part))
            
    # sort, remove duplicates
    return sorted(list(set(weeks)))


def _group_classes(df_subset):
    """Iterates through rows, grouping split intervals into single class objects."""
    class_dict = {}
    
    for _, row in df_subset.iterrows():
        class_id = str(int(row["Mã_lớp"])) if pd.notna(row["Mã_lớp"]) else None
        if not class_id:
            continue
            
        if class_id not in class_dict: # init new class
            attached_id = str(int(row["Mã_lớp_kèm"])) if pd.notna(row["Mã_lớp_kèm"]) else None
            class_dict[class_id] = {
                "classID": class_id,
                "type": row["Loại_lớp"],
                "attachedClassID": attached_id,
                "intervals": [],
                "weeks": _resolve_weeks(row["Tuần"])
            }
            
        interval = _resolve_time(row["Thời_gian"], row["Thứ"])
        if interval:
            class_dict[class_id]["intervals"].append(interval)
            
    return list(class_dict.values())


def load_config(config_path: str) -> dict:
    with open(config_path, 'r') as f:
        return json.load(f)


def preprocess(timetable_path: str, course_path: str) -> List[CourseObj]:
    df = pd.read_csv(timetable_path)
    with open(course_path, 'r') as f:
        reqs = json.load(f)

    class_list: List[CourseObj] = []

    for course in reqs["courses"]:
        obj = {
            "courseID": course["courseID"],
            "courseName": "N/A",
            "isRequired": course.get("isRequired", True),
            "credits": 0
        }

        # filter classes
        course_df = df[df["Mã_HP"] == obj["courseID"]]

        # extract credits + name
        if not course_df.empty:
            obj["courseName"] = str(course_df["Tên_HP"].iloc[0])
            
            credit_str = course_df["Khối_lượng"].iloc[0]
            match = re.search(r'^(\d+)', str(credit_str))
            if match:
                obj["credits"] = int(match.group(1))

        # check for wildcard (empty kw field)
        if not course.get("kw"):
            matched_df = course_df
        else:
            notes = course_df["Ghi_chú"].fillna('').str.strip()
            mask = notes.isin(course["kw"])
            matched_df = course_df[mask]

        # split LT/BT vs TN
        reg_classes_sr = matched_df[matched_df["Loại_lớp"] != "TN"]
        tn_classes_sr = matched_df[matched_df["Loại_lớp"] == "TN"]

        obj["classesReg"] = _group_classes(reg_classes_sr)
        obj["classesTN"] = _group_classes(tn_classes_sr)

        class_list.append(obj)

    return class_list
