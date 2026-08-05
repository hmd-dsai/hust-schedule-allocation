import json
import logging
import re
import pandas as pd
from typing import TypedDict, List, Optional

logger = logging.getLogger(__name__)

class Interval(TypedDict):
    dotw: int
    dayStart: int
    dayEnd: int
    absStart: int # minutes since 00:00 Monday
    absEnd: int
    room: str
    weeks: List[int] # weeks this specific interval meets - not necessarily the
                      # same as another interval of the same class (e.g. a class
                      # that moves rooms partway through the semester has two
                      # interval rows at the same day/time with different week
                      # ranges)

class ClassInfo(TypedDict):
    classID: str
    type: str
    attachedClassID: Optional[str]
    intervals: List[Interval]

class CourseObj(TypedDict):
    courseID: str
    courseName: str
    isRequired: bool
    credits: int
    classesReg: List[ClassInfo] # LT / BT / LT+BT
    classesTN: List[ClassInfo] # TN


def _load_and_clean_timetable(file_path: str) -> pd.DataFrame:
    """Intelligently loads CSV or XLSX and auto-detects the header row."""
    # Load raw data (unknown header row)
    if file_path.lower().endswith('.xlsx'):
        reader = pd.read_excel
    elif file_path.lower().endswith('.csv'):
        reader = pd.read_csv
    else:
        raise ValueError("Unsupported file format. Please provide a .csv or .xlsx file.")

    try:
        df_raw = reader(file_path, header=None)
    except Exception as e:
        raise ValueError(f"Failed to read timetable file '{file_path}': {e}") from e

    # Find the header row
    header_idx = None
    for idx, row in df_raw.iterrows():
        row_vals = [str(val).strip() for val in row.values if pd.notna(val)]
        if 'Mã_lớp' in row_vals or 'Mã_HP' in row_vals:
            header_idx = idx
            break

    if header_idx is None:
        raise ValueError("Could not find the header row containing 'Mã_lớp' or 'Mã_HP'. Please check the file.")

    # Reassign the detected row as columns and drop the metadata rows above it
    df_raw.columns = df_raw.iloc[header_idx]
    df_cleaned = df_raw.iloc[header_idx + 1:].reset_index(drop=True)
    
    # Strip any trailing whitespace from column names just to be safe
    df_cleaned.columns = df_cleaned.columns.str.strip()

    # Normalize 'Loại_lớp' (class type) here, once, since it's compared against
    # exact string literals ('LT', 'BT', 'LT+BT', 'TN') in several places below
    # and in main.py - stray whitespace in the source cell would otherwise make
    # a class silently fail to match any of them.
    df_cleaned["Loại_lớp"] = df_cleaned["Loại_lớp"].str.strip()

    return df_cleaned


def _resolve_time(time_str, dotw, room_str, class_id=None):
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
            "absEnd": day_offset + day_end,
            "room": str(room_str) if pd.notna(room_str) else "N/A"
        }
    except Exception as e:
        logger.warning(
            f"Skipping malformed time interval for class '{class_id}': "
            f"time='{time_str}', dotw='{dotw}' ({e})"
        )
        return None


def _resolve_semester(df, reqs):
    """Determines the semester label. Prefers the raw 'Kỳ' data column (structured,
    consistent across files); falls back to the course JSON's 'semester' field
    as-is; falls back to a generic placeholder if both are unavailable."""
    if "Kỳ" in df.columns:
        non_null = df["Kỳ"].dropna()
        if not non_null.empty:
            raw = non_null.iloc[0]
            try:
                sem = str(int(raw))
            except (TypeError, ValueError):
                sem = str(raw).strip()
            logger.debug(f"Semester resolved from 'Kỳ' column: '{sem}'")
            return sem

    json_semester = reqs.get("semester")
    if json_semester:
        sem = str(json_semester).strip()
        logger.debug(
            f"'Kỳ' column absent/empty; semester resolved from course JSON "
            f"'semester' field: '{sem}'"
        )
        return sem

    logger.warning(
        "Could not resolve semester from 'Kỳ' column or JSON 'semester' field; "
        "using placeholder '?' — this will appear in output filenames/titles."
    )
    return "?"


def _resolve_weeks(week_str, class_id=None):
    """Parses '2-9,11-18' into a flat list of integers."""
    if pd.isna(week_str):
        return []

    try:
        weeks = []
        for part in str(week_str).split(','):
            if '-' in part:
                start, end = part.split('-')
                weeks.extend(range(int(start), int(end) + 1))
            else:
                weeks.append(int(part))

        # sort, remove duplicates
        return sorted(list(set(weeks)))
    except (ValueError, IndexError) as e:
        logger.warning(
            f"Skipping malformed 'Tuần' (weeks) value for class '{class_id}': "
            f"'{week_str}' ({e}). Class will have an empty weeks list."
        )
        return []


def _group_classes(df_subset):
    """Iterates through rows, grouping split intervals into single class objects.

    Each row's 'Tuần' (weeks) value is resolved per-row and attached to that
    row's own interval, not shared across the whole class - a class can have
    multiple rows at the same day/time with different week ranges (e.g. it
    moves to a different room partway through the semester), and treating
    the first row's weeks as authoritative for all of them would silently
    misrepresent when the other row(s) actually meet.
    """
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
            }

        interval = _resolve_time(row["Thời_gian"], row["Thứ"], row["Phòng"], class_id=class_id)
        if interval:
            interval["weeks"] = _resolve_weeks(row["Tuần"], class_id=class_id)
            class_dict[class_id]["intervals"].append(interval)

    return list(class_dict.values())


def _validate_course_json(reqs, course_path: str):
    """Fail fast with a clear message if the course JSON is missing required structure."""
    if "courses" not in reqs:
        raise ValueError(
            f"Course requirements JSON '{course_path}' is missing required top-level "
            "key 'courses'."
        )


def preprocess(timetable_path: str, course_path: str) -> tuple[str, List[CourseObj]]:
    df = _load_and_clean_timetable(timetable_path)

    try:
        with open(course_path, 'r', encoding='utf-8') as f:
            reqs = json.load(f)
    except FileNotFoundError:
        raise FileNotFoundError(f"Course requirements file not found: '{course_path}'")
    except json.JSONDecodeError as e:
        raise ValueError(f"Course requirements file '{course_path}' is not valid JSON: {e}") from e

    _validate_course_json(reqs, course_path)

    semester = _resolve_semester(df, reqs)

    class_list: List[CourseObj] = []

    for course in reqs["courses"]:
        obj = {
            "courseID": course["courseID"],
            # Seed from the user-provided JSON name as a fallback; the official
            # timetable's own name (Tên_HP) takes priority below if the course
            # is actually found there.
            "courseName": str(course["courseName"]) if course.get("courseName") else "N/A",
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

        # check for explicit class IDs
        target_class_ids = course.get("classIDs", [])
        
        if target_class_ids:
            target_ids_str = [str(c) for c in target_class_ids]
            
            safe_class_ids = course_df["Mã_lớp"].apply(
                lambda x: str(int(x)) if pd.notna(x) else ""
            )
            
            mask = safe_class_ids.isin(target_ids_str)
            matched_df = course_df[mask]
            
            # case class ID not found
            found_ids = set(safe_class_ids[mask].unique())
            missing_ids = set(target_ids_str) - found_ids
            if missing_ids:
                raise ValueError(
                    f"CRITICAL ERROR: The requested class IDs {missing_ids} for course "
                    f"'{obj['courseID']}' were not found in the timetable dataset. "
                    "Please check your JSON configuration for typos."
                )
                
        else:
            # case classIDs empty or missing
            if not course.get("kw"): # check for wildcard (empty kw field)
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

        logger.debug(
            f"Course '{obj['courseID']}': matched {len(obj['classesReg'])} classesReg, "
            f"{len(obj['classesTN'])} classesTN."
        )

        # case required course matched zero classes (typo'd courseID, course not
        # offered this semester, or a 'kw' filter that excluded every section)
        if obj["isRequired"] and not obj["classesReg"] and not obj["classesTN"]:
            raise ValueError(
                f"CRITICAL ERROR: Required course '{obj['courseID']}' matched zero "
                "classes in the timetable data. This usually means the courseID has "
                "a typo, the course isn't offered this semester, or your 'kw' filter "
                "excluded every section. If this is intentional, set "
                "\"isRequired\": false in your course JSON."
            )
        elif not obj["classesReg"] and not obj["classesTN"]:
            # optional course matched zero classes - not fatal, but worth flagging
            logger.warning(
                f"Optional course '{obj['courseID']}' matched zero classes "
                "(typo'd courseID, kw filter matched nothing, or not offered this "
                "semester); it will be silently excluded from the model."
            )

        class_list.append(obj)

    return semester, class_list
