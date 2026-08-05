import logging
import os
import json
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

def _mins_to_time(mins):
    """Converts minutes since midnight to HH:MM format."""
    return f"{mins // 60:02d}:{mins % 60:02d}"

def _get_week_labels(start_date_str, max_week=25):
    """Generates an array of week labels for the JS controller. Falls back to a
    plain 'Tuần N' label (no date range) if the start date is missing or malformed,
    rather than guessing a date."""
    week_1_start = None
    if start_date_str:
        try:
            week_1_start = datetime.strptime(start_date_str, "%Y-%m-%d")
        except ValueError:
            week_1_start = None

    labels = {}
    for w in range(1, max_week + 1):
        if week_1_start is None:
            labels[w] = f"Tuần {w}"
        else:
            w_start = week_1_start + timedelta(days=(w - 1) * 7)
            w_end = w_start + timedelta(days=6)
            labels[w] = f"Tuần {w} ({w_start.strftime('%d/%m')} - {w_end.strftime('%d/%m')})"
    return labels

def to_html(ranked_schedules, class_list, config, semester="?", output_dir="output", top_n=5, timestamp=None):
    """Exports top schedules to an interactive, weekly HTML timetable."""
    os.makedirs(output_dir, exist_ok=True)
    if timestamp is None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M")
    output_path = os.path.join(output_dir, f"schedules-{semester}-{timestamp}.html")

    # 1. Parse configuration
    start_date_str = config.get("visual", {}).get("week_1_start")
    week_labels = _get_week_labels(start_date_str)
    
    # 2. Build Lookup Table & Determine Min/Max Weeks
    lookup = {}
    colors = ["#e2f0cb", "#ffdfba", "#ffb3ba", "#b5ead7", "#c7ceea", "#f1cbff", "#e0feff", "#ffd1d1"]
    course_colors = {}
    color_idx = 0
    
    global_min_week = 999
    global_max_week = 1
    
    for crs in class_list:
        c_id = crs["courseID"]
        if c_id not in course_colors:
            course_colors[c_id] = colors[color_idx % len(colors)]
            color_idx += 1
            
        for cls in crs["classesReg"] + crs["classesTN"]:
            lookup[cls["classID"]] = {
                "courseID": c_id,
                "type": cls["type"],
                "intervals": cls["intervals"],
                "color": course_colors[c_id]
            }
            # each interval carries its own week range (a class may move rooms
            # partway through the semester, at the same day/time)
            for interval in cls["intervals"]:
                if interval["weeks"]:
                    global_min_week = min(global_min_week, min(interval["weeks"]))
                    global_max_week = max(global_max_week, max(interval["weeks"]))

    # Fallback if no weeks found
    if global_min_week == 999: global_min_week = 1

    # 3. HTML & CSS Setup
    html_content = [f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <title>HUST - TKB {semester}</title>
        <style>
            body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; background: #f4f4f9; color: #333; margin: 0; padding: 20px; padding-top: 80px; }}
            .sticky-controls {{ position: fixed; top: 0; left: 0; right: 0; background: white; padding: 15px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); display: flex; justify-content: center; align-items: center; gap: 20px; z-index: 1000; }}
            .semester-tag {{ font-weight: bold; color: #0056b3; font-size: 1.1rem; padding-right: 20px; border-right: 1px solid #ddd; }}
            .btn {{ padding: 8px 16px; border: none; border-radius: 4px; background: #0056b3; color: white; font-weight: bold; cursor: pointer; transition: background 0.2s; }}
            .btn:hover {{ background: #003d82; }}
            .btn:disabled {{ background: #ccc; cursor: not-allowed; }}
            #week-display {{ margin: 0; font-size: 1.2rem; min-width: 250px; text-align: center; }}

            .schedule-wrapper {{ background: white; margin: 20px auto; padding: 20px; border-radius: 8px; box-shadow: 0 4px 6px rgba(0,0,0,0.1); max-width: 1200px; }}
            h2 {{ text-align: center; margin-top: 0; }}
            .grid {{ display: grid; grid-template-columns: 60px repeat(7, 1fr); gap: 5px; position: relative; border-top: 1px solid #ddd; border-left: 1px solid #ddd; }}
            .header-cell {{ text-align: center; font-weight: bold; padding: 10px 0; background: #eee; border-right: 1px solid #ddd; border-bottom: 1px solid #ddd; }}
            
            .time-col {{ display: flex; flex-direction: column; position: relative; height: 720px; border-right: 1px solid #ddd; background: #fafafa; }}
            .time-label {{ position: absolute; width: 100%; text-align: center; font-size: 12px; color: #666; transform: translateY(-50%); }}
            
            .day-col {{ position: relative; height: 720px; border-right: 1px solid #ddd; }}
            .class-block {{ position: absolute; width: 94%; left: 3%; border-radius: 4px; padding: 5px; font-size: 12px; overflow: hidden; box-sizing: border-box; border-left: 4px solid rgba(0,0,0,0.2); box-shadow: 0 2px 4px rgba(0,0,0,0.1); display: flex; flex-direction: column; justify-content: center; transition: opacity 0.3s ease; }}
            .class-block strong {{ font-size: 14px; display: block; margin-bottom: 3px; }}
        </style>
    </head>
    <body>
        <div class="sticky-controls">
            <span class="semester-tag">Kỳ {semester}</span>
            <button class="btn" id="btn-prev" onclick="changeWeek(-1)">&#8592; Trước</button>
            <h2 id="week-display">Loading...</h2>
            <button class="btn" id="btn-next" onclick="changeWeek(1)">Sau &#8594;</button>
        </div>
    """]

    # 4. Generate visual grids (No grouping logic needed anymore!)
    limit = min(top_n, len(ranked_schedules))
    days = {2: "Thứ 2", 3: "Thứ 3", 4: "Thứ 4", 5: "Thứ 5", 6: "Thứ 6", 7: "Thứ 7", 8: "Chủ Nhật"}
    
    for i in range(limit):
        sched = ranked_schedules[i]
        html_content.append(f'<div class="schedule-wrapper">')
        html_content.append(f'<h2>Lựa chọn {i+1} (Penalty: {sched["penalty_score"]})</h2>')
        
        html_content.append('<div class="grid">')
        html_content.append('<div class="header-cell">Giờ</div>')
        for d in range(2, 9):
            html_content.append(f'<div class="header-cell">{days[d]}</div>')
            
        # Time Axis (6:00 to 18:00)
        html_content.append('<div class="time-col">')
        for hour in range(6, 19):
            top_offset = (hour * 60) - 360
            html_content.append(f'<div class="time-label" style="top: {top_offset}px;">{hour:02d}:00</div>')
        html_content.append('</div>')
        
        # Day Columns - Render every single interval independently
        for d in range(2, 9):
            html_content.append('<div class="day-col">')
            for class_id in sched["classes"]:
                info = lookup[class_id]
                for interval in info["intervals"]:
                    if interval["dotw"] == d:
                        # Positioning logic (Offset from 6:00 AM / 360 mins)
                        top_px = interval["dayStart"] - 360
                        height_px = interval["dayEnd"] - interval["dayStart"]
                        weeks_json = json.dumps(interval["weeks"])
                        room = interval.get('room', 'N/A')
                        
                        block = f"""
                        <div class="class-block" style="top: {top_px}px; height: {height_px}px; background-color: {info['color']};" data-weeks='{weeks_json}'>
                            <strong>{info['courseID']} ({info['type']})</strong>
                            <span>{_mins_to_time(interval['dayStart'])} - {_mins_to_time(interval['dayEnd'])}</span>
                            <span style="font-size: 10px; margin-top: 2px;">{room} | {class_id}</span>
                        </div>
                        """
                        html_content.append(block)
                        
            html_content.append('</div>')
        html_content.append('</div></div>')
        
    # 5. Inject JavaScript controller
    week_labels_json = json.dumps(week_labels)
    js_script = f"""
    <script>
        const weekLabels = {week_labels_json};
        const minWeek = {global_min_week};
        const maxWeek = {global_max_week};
        let currentWeek = minWeek;

        function renderWeek() {{
            // Update Title
            document.getElementById('week-display').innerText = weekLabels[currentWeek] || ("Tuần " + currentWeek);
            
            // Update Buttons
            document.getElementById('btn-prev').disabled = (currentWeek <= minWeek);
            document.getElementById('btn-next').disabled = (currentWeek >= maxWeek);

            // Filter Blocks
            const blocks = document.querySelectorAll('.class-block');
            blocks.forEach(block => {{
                const weeks = JSON.parse(block.getAttribute('data-weeks'));
                if (weeks.includes(currentWeek)) {{
                    block.style.display = 'flex';
                }} else {{
                    block.style.display = 'none';
                }}
            }});
        }}

        function changeWeek(delta) {{
            currentWeek += delta;
            if (currentWeek < minWeek) currentWeek = minWeek;
            if (currentWeek > maxWeek) currentWeek = maxWeek;
            renderWeek();
        }}

        // Initialize on page load
        window.onload = renderWeek;
    </script>
    """
    
    html_content.append(js_script)
    html_content.append("</body></html>")
    
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(html_content))
        
    logger.info(f"Exported interactive visual timetable to {output_path}")