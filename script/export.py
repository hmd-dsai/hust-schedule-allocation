import os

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

def to_markdown(ranked_schedules, class_list, output_path="output/top_schedules.md", top_n=5):
    """Exports the top schedules to a clean Markdown table."""
    
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    # Build a lookup table to get course IDs and times from class IDs
    lookup = {}
    for crs in class_list:
        course_id = crs["courseID"]
        for cls in crs["classesReg"] + crs["classesTN"]:
            lookup[cls["classID"]] = {
                "courseID": course_id,
                "type": cls["type"],
                "intervals": cls["intervals"],
                "weeks": cls["weeks"]
            }
            
    lines = ["# Top Recommended Schedules - HUST 2026.1\n"]
    
    # Iterate through the top N schedules
    limit = min(top_n, len(ranked_schedules))
    for i in range(limit):
        sched = ranked_schedules[i]
        lines.append(f"## Option {i+1} (Penalty Score: {sched['penalty_score']})")
        lines.append(f"**Registration Codes:** `{', '.join(sched['classes'])}`\n")
        
        lines.append("| Course | Class ID | Type | Day | Time | Weeks |")
        lines.append("|---|---|---|---|---|---|")
        
        # Gather all classes for this schedule and sort them chronologically (by day + start time)
        schedule_rows = []
        for class_id in sched["classes"]:
            info = lookup[class_id]
            c_name = info["courseID"]
            c_type = info["type"]
            weeks_str = _format_weeks(info["weeks"])
            
            # a class may have multiple intervals
            for interval in info["intervals"]:
                day = interval["dotw"]
                t_start = _mins_to_time(interval["dayStart"])
                t_end = _mins_to_time(interval["dayEnd"])
                
                # save a sorting key (day, start time)
                schedule_rows.append({
                    "sort_key": (day, interval["dayStart"]),
                    "row": f"| **{c_name}** | {class_id} | {c_type} | Thứ {day} | {t_start} - {t_end} | {weeks_str} |"
                })
                
        # sort chronologically, append to markdown
        schedule_rows.sort(key=lambda x: x["sort_key"])
        for row_data in schedule_rows:
            lines.append(row_data["row"])
            
        lines.append("\n---\n")
        
    # Write to file
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
        
    print(f"Exported top {limit} schedules to {output_path}")