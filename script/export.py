import logging
import os
from datetime import datetime

logger = logging.getLogger(__name__)

def _mins_to_time(mins):
    """Converts 505 minutes back to '08:25'"""
    h = mins // 60
    m = mins % 60
    return f"{h:02d}:{m:02d}"

def _format_weeks(weeks):
    """Formats the weeks list into a readable string"""
    if not weeks: 
        return ""
    return ",".join(map(str, weeks))

def to_markdown(ranked_schedules, class_list, semester="?", output_dir="output", top_n=5, timestamp=None):
    """Exports the top schedules to a clean Markdown table."""

    os.makedirs(output_dir, exist_ok=True)

    # Generate dynamic filename based on semester and current timestamp
    if timestamp is None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M")
    output_path = os.path.join(output_dir, f"schedules-{semester}-{timestamp}.md")
    
    # Build a lookup table to get course IDs and times from class IDs
    lookup = {}
    for crs in class_list:
        course_id = crs["courseID"]
        course_name = crs.get("courseName", "N/A")
        course_credits = crs.get("credits", 0)

        for cls in crs["classesReg"] + crs["classesTN"]:
            lookup[cls["classID"]] = {
                "courseID": course_id,
                "courseName": course_name,
                "credits": course_credits,
                "type": cls["type"],
                "intervals": cls["intervals"]
            }
            
    lines = [f"# Top Recommended Schedules - HUST {semester}\n"]
    
    # Iterate through the top N schedules
    limit = min(top_n, len(ranked_schedules))
    for i in range(limit):
        sched = ranked_schedules[i]

        # Calculate total credits and unique courses for this specific schedule
        unique_courses = set()
        total_credits = 0
        for class_id in sched["classes"]:
            info = lookup[class_id]
            if info["courseID"] not in unique_courses:
                unique_courses.add(info["courseID"])
                total_credits += info["credits"]
                
        total_courses = len(unique_courses)
        lines.append(f"## Option {i+1} (Penalty Score: {sched['penalty_score']})")
        lines.append(f"**Total Courses:** {total_courses} | **Total Credits:** {total_credits}")
        lines.append(f"**Registration Codes:** `{', '.join(sched['classes'])}`\n")
        
        lines.append("| Course ID | Course Name | Class ID | Type | Room | Day | Time | Weeks |")
        lines.append("|---|---|---|---|---|---|---|")
        
        # Gather all classes for this schedule and sort them chronologically (by day + start time)
        schedule_rows = []
        for class_id in sched["classes"]:
            info = lookup[class_id]
            c_id = info["courseID"]
            c_name = info["courseName"]
            c_type = info["type"]

            # a class may have multiple intervals, each with its own week range
            # (e.g. it moves to a different room partway through the semester)
            for interval in info["intervals"]:
                day = interval["dotw"]
                t_start = _mins_to_time(interval["dayStart"])
                t_end = _mins_to_time(interval["dayEnd"])
                room = interval.get("room", "N/A")
                weeks_str = _format_weeks(interval["weeks"])

                # save a sorting key (day, start time)
                schedule_rows.append({
                    "sort_key": (day, interval["dayStart"]),
                    "row": f"| **{c_id}** | {c_name} | {class_id} | {c_type} | {room} | Thứ {day} | {t_start} - {t_end} | {weeks_str} |"
                })
                
        # sort chronologically, append to markdown
        schedule_rows.sort(key=lambda x: x["sort_key"])
        for row_data in schedule_rows:
            lines.append(row_data["row"])
            
        lines.append("\n---\n")
        
    # Write to file
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
        
    logger.info(f"Exported top {limit} schedules to {output_path}")