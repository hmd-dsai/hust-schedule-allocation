def build_lookup_table(class_list):
    """Creates a dictionary to look up class times by their ID (O(1))."""
    lookup = {}
    for crs in class_list:
        for cls in crs["classesReg"] + crs["classesTN"]:
            lookup[cls["classID"]] = cls
    return lookup

def calculate_score(schedule, lookup, penalties_cfg):
    """Calculates the penalty score for a single schedule."""
    score = 0
    active_days = set()

    # load config
    early_thresh = penalties_cfg.get("early_morning_threshold", 505)
    early_weight = penalties_cfg.get("early_morning_weight", 100)
    
    late_thresh = penalties_cfg.get("late_afternoon_threshold", 950)
    late_weight = penalties_cfg.get("late_afternoon_weight", 50)
    
    day_weight = penalties_cfg.get("unique_day_weight", 300)
    gap_weight = penalties_cfg.get("gap_day_weight", 50)
    
    for class_id in schedule["classes"]:
        cls_data = lookup[class_id]
        
        for interval in cls_data["intervals"]:
            day = interval["dotw"]
            active_days.add(day)
            
            # Time penalties
            # 8:25 AM is (8 * 60) + 25 = 505 minutes
            if interval["dayStart"] < early_thresh:
                score += early_weight  # High penalty for early morning
                
            # 15:50 PM is (15 * 60) + 50 = 950 minutes
            if interval["dayEnd"] > late_thresh:
                score += late_weight   # Moderate penalty for late afternoon

    # Day compactness penalties
    score += len(active_days) * day_weight # penalize number of active days
    
    sorted_days = sorted(list(active_days))
    for i in range(len(sorted_days) - 1):
        gap = sorted_days[i+1] - sorted_days[i]
        if gap > 1:
            score += gap * gap_weight  # penalize non-consecutive days
            
    return score

def sort_schedules(schedules, class_list, penalties_cfg):
    """Takes the 500 solver schedules, scores them, and returns the sorted list."""
    lookup = build_lookup_table(class_list)
    
    for sched in schedules:
        sched["penalty_score"] = calculate_score(sched, lookup, penalties_cfg)
        
    # sort by lowest penalty
    schedules.sort(key=lambda x: x["penalty_score"])
    
    return schedules