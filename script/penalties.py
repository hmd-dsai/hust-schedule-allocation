def build_lookup_table(class_list):
    """Creates a dictionary to look up class times by their ID (O(1))."""
    lookup = {}
    for crs in class_list:
        for cls in crs["classesReg"] + crs["classesTN"]:
            lookup[cls["classID"]] = cls
    return lookup

def calculate_score(schedule, lookup):
    """Calculates the penalty score for a single schedule."""
    score = 0
    active_days = set()
    
    for class_id in schedule["classes"]:
        cls_data = lookup[class_id]
        
        for interval in cls_data["intervals"]:
            day = interval["dotw"]
            active_days.add(day)
            
            # Time penalties
            # 8:25 AM is (8 * 60) + 25 = 505 minutes
            if interval["dayStart"] < 505:
                score += 100  # High penalty for early morning
                
            # 15:50 PM is (15 * 60) + 50 = 950 minutes
            if interval["dayEnd"] > 950:
                score += 50   # Moderate penalty for late afternoon

    # Day compactness penalties
    score += len(active_days) * 300 # penalize number of active days
    
    sorted_days = sorted(list(active_days))
    for i in range(len(sorted_days) - 1):
        gap = sorted_days[i+1] - sorted_days[i]
        if gap > 1:
            score += gap * 50  # penalize non-consecutive days
            
    return score

def sort_schedules(schedules, class_list):
    """Takes the 500 solver schedules, scores them, and returns the sorted list."""
    lookup = build_lookup_table(class_list)
    
    for sched in schedules:
        sched["penalty_score"] = calculate_score(sched, lookup)
        
    # sort by lowest penalty
    schedules.sort(key=lambda x: x["penalty_score"])
    
    return schedules