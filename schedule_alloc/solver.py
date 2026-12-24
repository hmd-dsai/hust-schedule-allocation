"""CP-SAT model and the search for the one best schedule."""
from __future__ import annotations

import itertools
import logging
import time
from dataclasses import dataclass, field, replace

from ortools.sat.python import cp_model

from .models import (
    AFTERNOON, BT, LT, LT_BT, MINUTES_PER_WEEK, MORNING, NOON, SAME, Conflict, Constraints, Issue,
    Preferences, Schedule, SelectedCourse, Section, SolveResult, is_pe,
)
from . import scoring
from .validation import describe

logger = logging.getLogger(__name__)


class InfeasibleInput(ValueError):
    """The request can't be modelled at all (as opposed to having no solution)."""

    def __init__(self, issue: Issue):
        self.issue = issue
        super().__init__(describe(issue))


@dataclass
class ScheduleModel:
    model: cp_model.CpModel
    class_vars: dict[str, cp_model.IntVar]   # creation order = output order
    sections_by_id: dict[str, Section]
    # One 0/1 expression per optional course: is it in the schedule?
    optional_taken: list[cp_model.LinearExpr] = field(default_factory=list)
    # Only in diagnostic models: assumption literal (proto index) -> the user
    # choice it stands for, and -> its variable.
    assumptions: dict[int, Conflict] = field(default_factory=dict)
    assumption_vars: dict[int, cp_model.IntVar] = field(default_factory=dict)
    course_of: dict[str, str] = field(default_factory=dict)  # class ID -> course ID
    # What the model was built from (find_best makes smaller ones from them).
    courses: list[SelectedCourse] = field(default_factory=list)
    constraints: Constraints = field(default_factory=Constraints)


def build_model(
    courses: list[SelectedCourse], constraints: Constraints, diagnose: bool = False,
) -> ScheduleModel:
    """Builds the CP-SAT model.

    With diagnose=True, each user choice (a required course, a course's pins,
    a blocked slot, each credit bound) is enforced only through its own
    assumption literal instead of unconditionally, so an infeasible model can
    report which choices clash (see explain_infeasibility). Pinned courses
    then use all their sections, with the pin itself as the assumption.
    """
    if constraints.min_credits > constraints.max_credits:
        raise InfeasibleInput(Issue(
            "credit_bounds", detail=f"{constraints.min_credits} > {constraints.max_credits}"))

    model = cp_model.CpModel()
    class_vars: dict[str, cp_model.IntVar] = {}
    sections_by_id: dict[str, Section] = {}
    course_of: dict[str, str] = {}
    all_intervals = []
    assumptions: dict[int, Conflict] = {}
    assumption_vars: dict[int, cp_model.IntVar] = {}

    def assume(conflict: Conflict) -> cp_model.IntVar:
        lit = model.NewBoolVar(f"assume_{len(assumptions)}")
        assumptions[lit.Index()] = conflict
        assumption_vars[lit.Index()] = lit
        return lit

    if diagnose:
        # Pins become assumptions over everything that was eligible before them.
        def eligible(c: SelectedCourse):
            return c.course.sections if c.candidates is None else c.candidates
        pinned = {c.course.course_id: {s.class_id for s in c.sections}
                  for c in courses if len(c.sections) < len(eligible(c))}
        courses = [SelectedCourse(c.course, c.required, eligible(c)) for c in courses]

    # 1. No two selected sections may overlap in any week.
    for crs in courses:
        for sec in crs.reg_sections + crs.lab_sections:
            class_vars[sec.class_id] = model.NewBoolVar(f"sel_{sec.class_id}")
            sections_by_id[sec.class_id] = sec
            course_of[sec.class_id] = crs.course.course_id

            for i, iv in enumerate(sec.intervals):
                if not iv.weeks:
                    logger.warning(
                        f"Class '{sec.class_id}' interval #{i} has no weeks - it is not "
                        "checked for clashes (malformed 'Tuần' in the timetable?)."
                    )
                for week in iv.weeks:
                    offset = (week - 1) * MINUTES_PER_WEEK
                    start = offset + iv.abs_start
                    end = offset + iv.abs_end
                    all_intervals.append(model.NewOptionalIntervalVar(
                        start, end - start, end, class_vars[sec.class_id],
                        f"interval_{sec.class_id}_{i}_wk{week}",
                    ))

    model.AddNoOverlap(all_intervals)

    # 2. Pick one main class per course (exactly one if required): an LT+BT, a
    #    BT, or a project/internship/workshop class. An LT is selected exactly
    #    when one of its BTs is. One lab goes with the main class, if the course
    #    has labs (selection leaves them out when none is needed).
    optional_taken = []
    total_credits = 0
    for crs in courses:
        cid = crs.course.course_id
        reg = crs.reg_sections
        ltbt = [s for s in reg if s.type == LT_BT]
        bt = [s for s in reg if s.type == BT]
        lt = [s for s in reg if s.type == LT]
        other = [s for s in reg if s.type not in (LT_BT, BT, LT)]
        main = ltbt + bt + other

        required_lit = assume(Conflict("required", cid)) if diagnose and crs.required else None

        primary = [class_vars[s.class_id] for s in main]
        if primary:
            if required_lit is not None:
                model.AddAtMostOne(primary)
                model.Add(sum(primary) == 1).OnlyEnforceIf(required_lit)
            elif crs.required:
                model.AddExactlyOne(primary)
            else:
                model.AddAtMostOne(primary)
        elif crs.required and reg:
            raise InfeasibleInput(Issue("only_lectures", cid))

        for lt_sec in lt:
            pointing = [class_vars[s.class_id] for s in bt if s.attached_class_id == lt_sec.class_id]
            if not pointing:
                logger.warning(
                    f"LT class '{lt_sec.class_id}' in course '{cid}' has no BT attached "
                    "to it - it can never be selected."
                )
            model.Add(class_vars[lt_sec.class_id] == sum(pointing))

        if crs.lab_sections:
            lab_vars = [class_vars[s.class_id] for s in crs.lab_sections]
            if required_lit is not None:
                model.AddAtMostOne(lab_vars)
                model.Add(sum(lab_vars) == 1).OnlyEnforceIf(required_lit)
            elif crs.required:
                model.AddExactlyOne(lab_vars)
            else:
                model.AddAtMostOne(lab_vars)
            if primary and not crs.required:
                # Taking an optional course means taking its lab too.
                model.Add(sum(lab_vars) == sum(primary))

        # Credits come with the main class.
        total_credits += sum(primary) * crs.course.credits
        if primary and not crs.required:
            optional_taken.append(sum(primary))

    # 3. Credit bounds.
    min_ct = model.Add(total_credits >= constraints.min_credits)
    max_ct = model.Add(total_credits <= constraints.max_credits)
    if diagnose:
        min_ct.OnlyEnforceIf(assume(Conflict("min_credits")))
        max_ct.OnlyEnforceIf(assume(Conflict("max_credits")))
        for crs in courses:
            keep = pinned.get(crs.course.course_id)
            if keep is not None:
                lit = assume(Conflict("pinned", crs.course.course_id))
                for sec in crs.sections:
                    if sec.class_id not in keep:
                        model.Add(class_vars[sec.class_id] == 0).OnlyEnforceIf(lit)

    # 4. Blocked times: no section meeting during one may be picked.
    for slot in constraints.blocked:
        lit = assume(Conflict("blocked", slot=slot)) if diagnose else None
        for cid, sec in sections_by_id.items():
            if any(slot.overlaps(iv) for iv in sec.intervals):
                ct = model.Add(class_vars[cid] == 0)
                if lit is not None:
                    ct.OnlyEnforceIf(lit)

    return ScheduleModel(model, class_vars, sections_by_id, optional_taken, assumptions, assumption_vars,
                         course_of, courses, constraints)


def add_penalty_objective(sm: ScheduleModel, prefs: Preferences) -> cp_model.LinearExpr:
    """Encodes scoring.penalty() as a linear objective and minimizes it.

    Like scoring.penalty it works per week, summed over weeks:
    - early/late/session: a fixed cost per selected section (per meeting, per
                  week it runs); for SAME, the smaller of the two session totals
    - days:       day_{w,d} <=> some selected section meets on weekday d in week w
    - gaps:       per week, empty weekdays between its first and last campus day
                  = last - first + 1 - (number of campus days), 0 if none
    - the shape of each day (lunch, idle time, long sessions...), see _day_terms
    Weeks in which exactly the same meetings happen are identical, so they
    share variables and are weighted by how often they occur. A rule with
    weight 0 adds nothing to the model.
    """
    m = sm.model
    cv = sm.class_vars
    terms = []
    # week -> {weekday -> (section ID, start, end) of the meetings then}
    week_days: dict[int, dict[int, set[tuple[str, int, int]]]] = {}
    session_minutes = {MORNING: [], AFTERNOON: []}  # (minutes over the semester, var)

    for cid, var in cv.items():
        cost = 0
        minutes = {MORNING: 0, AFTERNOON: 0}
        for iv in sm.sections_by_id[cid].intervals:
            per_meeting = 0
            if iv.day_start < prefs.early_morning_threshold:
                per_meeting += prefs.early_morning_weight
            if iv.day_end > prefs.late_afternoon_threshold:
                per_meeting += prefs.late_afternoon_weight
            session = MORNING if iv.day_start < NOON else AFTERNOON
            if prefs.session in (MORNING, AFTERNOON) and session != prefs.session:
                per_meeting += prefs.session_weight * (iv.day_end - iv.day_start)
            cost += per_meeting * len(iv.weeks)
            minutes[session] += (iv.day_end - iv.day_start) * len(iv.weeks)
            for w in iv.weeks:
                week_days.setdefault(w, {}).setdefault(iv.dotw, set()).add((cid, iv.day_start, iv.day_end))
        if cost:
            terms.append(cost * var)
        for session, n in minutes.items():
            if n:
                session_minutes[session].append((n, var))

    if prefs.session == SAME and prefs.session_weight:
        totals, most = [], []
        for session, parts in session_minutes.items():
            most.append(sum(n for n, _ in parts))
            total = m.NewIntVar(0, most[-1], f"{session}_minutes")
            m.Add(total == sum(n * var for n, var in parts))
            totals.append(total)
        smaller = m.NewIntVar(0, min(most), "smaller_session")
        m.AddMinEquality(smaller, totals)
        terms.append(prefs.session_weight * smaller)

    # Group identical weeks.
    shapes: dict[tuple, int] = {}
    for days in week_days.values():
        shape = tuple(sorted((d, tuple(sorted(meetings))) for d, meetings in days.items()))
        shapes[shape] = shapes.get(shape, 0) + 1

    pe_ids = {cid for cid in cv if is_pe(sm.course_of.get(cid, ""))}
    for n, (shape, count) in enumerate(shapes.items()):
        week = []
        day_vars = {}
        busy = {}
        for d, meetings in shape:
            day = m.NewBoolVar(f"day_{n}_{d}")
            # exact OR, so gaps can't be gamed by switching on an empty day
            m.AddMaxEquality(day, [cv[cid] for cid in sorted({c for c, _, _ in meetings})])
            day_vars[d] = day
            if d in prefs.free_days:
                week.append(prefs.free_day_weight * day)
            busy[d] = sum((e - s) * cv[cid] for cid, s, e in meetings)
            week += _day_terms(m, cv, meetings, day, busy[d], prefs, f"{n}_{d}")
        week.append(prefs.unique_day_weight * sum(day_vars.values()))

        if prefs.gap_day_weight and len(day_vars) > 1:
            lo, hi = min(day_vars), max(day_vars)
            first = m.NewIntVar(lo, hi, f"first_day_{n}")
            last = m.NewIntVar(lo, hi, f"last_day_{n}")
            any_day = m.NewBoolVar(f"any_day_{n}")
            m.AddMaxEquality(any_day, list(day_vars.values()))
            m.Add(last >= first)
            for d, day in day_vars.items():
                m.Add(first <= d).OnlyEnforceIf(day)
                m.Add(last >= d).OnlyEnforceIf(day)
            # Minimisation pulls first/last tight onto the real first/last day.
            week.append(prefs.gap_day_weight * (last - first + any_day - sum(day_vars.values())))

        if prefs.busiest_day_weight:
            most = max(sum(e - s for _, s, e in meetings) for _, meetings in shape)
            busiest = m.NewIntVar(0, most, f"busiest_{n}")
            for load in busy.values():
                m.Add(busiest >= load)
            week.append(prefs.busiest_day_weight * busiest)

        # Sessions with a PE class, beyond the first: sum(half) - any.
        halves: dict[tuple[int, bool], set[str]] = {}
        for d, meetings in shape:
            for cid, s, _ in meetings:
                if cid in pe_ids:
                    halves.setdefault((d, s < NOON), set()).add(cid)
        if prefs.pe_weight and len(halves) > 1:
            half_vars = [_any(m, cv, ids, f"pe_{n}_{d}_{am}") for (d, am), ids in halves.items()]
            any_pe = _any(m, cv, set().union(*halves.values()), f"pe_{n}")
            week.append(prefs.pe_weight * (sum(half_vars) - any_pe))

        terms.append(count * sum(week))

    objective = sum(terms)
    m.Minimize(objective)
    return objective


def _any(m: cp_model.CpModel, cv: dict[str, cp_model.IntVar], ids, name: str) -> cp_model.IntVar:
    """1 exactly when one of these sections is selected."""
    var = m.NewBoolVar(name)
    m.AddMaxEquality(var, [cv[cid] for cid in sorted(ids)])
    return var


def _day_terms(m: cp_model.CpModel, cv: dict[str, cp_model.IntVar], meetings, day, busy,
               prefs: Preferences, name: str) -> list:
    """scoring.day_penalty for one weekday of one week shape. `meetings` are
    the (section ID, start, end) that may happen then, `day` is 1 when one of
    them does, `busy` the minutes of class the selected ones add up to.

    No two selected meetings of one week overlap, so the meetings starting (or
    ending) at one time add up to at most 1: sums of them say whether a class
    starts (ends) then, with no variable of their own.
    """
    terms = []
    am = [mt for mt in meetings if mt[1] < NOON]
    pm = [mt for mt in meetings if mt[1] >= NOON]
    starting: dict[int, list[str]] = {}
    ending: dict[int, list[str]] = {}
    for cid, s, e in meetings:
        starting.setdefault(s, []).append(cid)
        ending.setdefault(e, []).append(cid)

    def sum_of(ids):
        return sum(cv[cid] for cid in ids)

    if am and pm and prefs.full_day_weight:
        both = m.NewBoolVar(f"both_{name}")
        m.Add(both >= _any(m, cv, {c for c, _, _ in am}, f"am_{name}")
              + _any(m, cv, {c for c, _, _ in pm}, f"pm_{name}") - 1)
        terms.append(prefs.full_day_weight * both)

    if am and pm and prefs.lunch_weight:
        # Short lunch <=> a morning class ends less than lunch_minutes before an
        # afternoon one starts. Over the distinct end and start times.
        am_ends = {e: [c for c, _, e2 in am if e2 == e] for e in {e for _, _, e in am}}
        pm_starts = {s: [c for c, s2, _ in pm if s2 == s] for s in {s for _, s, _ in pm}}
        bad = [(e, s) for e in am_ends for s in pm_starts if s - e < prefs.lunch_minutes]
        if bad:
            short = m.NewBoolVar(f"short_lunch_{name}")
            for e, s in bad:
                m.Add(short >= sum_of(am_ends[e]) + sum_of(pm_starts[s]) - 1)
            terms.append(prefs.lunch_weight * short)

    if prefs.idle_weight and len(starting) > 1:
        # scoring.idle_hours: per start time and hour k, 1 if a class starts
        # then and none ends in the k hours before. Waits that are told apart
        # by the same classes share one variable.
        waits: dict[tuple, int] = {}
        for s, ids in starting.items():
            for k in range(1, prefs.idle_hours_cap + 1):
                begin = scoring.idle_window(s, k, prefs)
                before = tuple(sorted(c for e, cs in ending.items() if begin < e <= s for c in cs))
                waits[(s, before)] = waits.get((s, before), 0) + 1
        hours = []
        for i, ((s, before), count) in enumerate(waits.items()):
            wait = m.NewBoolVar(f"wait_{name}_{i}")
            m.Add(wait >= sum_of(starting[s]) - sum_of(before))
            hours.append(count * wait)
        terms.append(prefs.idle_weight * (sum(hours) - prefs.idle_hours_cap * day))

    if prefs.long_session_weight:
        for s, part in (("am", am), ("pm", pm)):
            most = sum(e - st for _, st, e in part)
            if most > prefs.long_session_minutes:
                over = m.NewIntVar(0, most - prefs.long_session_minutes, f"long_{s}_{name}")
                m.Add(over >= sum((e - st) * cv[cid] for cid, st, e in part) - prefs.long_session_minutes)
                terms.append(prefs.long_session_weight * over)
    return terms


# Budgets in CP-SAT's deterministic time (about seconds, the same on every
# machine), so a request always gets the same schedule.
SKETCH_BUDGET = 1.0         # for a schedule by the rules about days and times
WHOLE_BUDGET = 2.0          # to solve the whole model at once
NEIGHBOURHOOD_BUDGET = 0.5  # for each neighbourhood after that
NEIGHBOURHOOD_SIZES = (2,)  # courses set free at once
SEARCH_BUDGET = 3.0         # for all neighbourhoods together


def _run(sm: ScheduleModel, max_time: float | None, budget: float | None = None
         ) -> tuple[cp_model.CpSolver, int]:
    solver = cp_model.CpSolver()
    # Single worker keeps results reproducible.
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 0
    if max_time is not None:
        solver.parameters.max_time_in_seconds = max_time
    if budget is not None:
        solver.parameters.max_deterministic_time = budget
    status = solver.Solve(sm.model)
    logger.debug(f"Solver status {solver.StatusName(status)} in {solver.WallTime():.2f}s")
    return solver, status


def _hint(sm: ScheduleModel, values: dict[str, int]) -> None:
    sm.model.ClearHints()
    for cid, var in sm.class_vars.items():
        sm.model.AddHint(var, values[cid])


def _improve(sm: ScheduleModel, prefs: Preferences, chosen: set[str], objective: float, taken: int,
             max_time: float | None) -> tuple[set[str], bool]:
    """Large neighbourhood search, for models too big to solve at once: keeps
    every course but two as they are and finds the best classes for those two,
    for each pair of courses in turn; then the same for three courses at once.
    Each neighbourhood is a small model of its own, where the other courses
    keep only their chosen classes. It stops when none can do better, or
    after SEARCH_BUDGET. Returns the classes, and False if it ran out of
    wall-clock time instead (an overloaded server)."""
    found = (cp_model.OPTIMAL, cp_model.FEASIBLE)
    courses = sm.courses
    n = len(courses)
    sizes = [[nb for nb in itertools.combinations(range(n), size)] for size in NEIGHBOURHOOD_SIZES if size < n]
    deadline = None if max_time is None else time.monotonic() + max_time
    changed = [0] * n  # step at which each course last got new classes
    solved: dict[tuple[int, ...], int] = {}  # step at which each neighbourhood was last solved

    def stale(nb):
        """Not solved yet, or a course around it has changed since."""
        return nb not in solved or any(changed[k] > solved[nb] for k in range(n) if k not in nb)

    def next_stale():
        # The smallest first: a bigger one only once no smaller one can do better.
        return next((nb for group in sizes for nb in group if stale(nb)), None)

    step, spent = 0, 0.0
    while (nb := next_stale()) is not None:
        if spent >= SEARCH_BUDGET:
            break  # as good as it gets within the budget: the same on every machine
        if deadline is not None and time.monotonic() > deadline:
            return chosen, False
        step += 1
        part = [c if k in nb else replace(c, sections=tuple(s for s in c.sections if s.class_id in chosen))
                for k, c in enumerate(courses)]
        small = _small_model(sm, part, prefs, taken, chosen)
        left = None if deadline is None else max(0.1, deadline - time.monotonic())
        solver, status = _run(small, left, NEIGHBOURHOOD_BUDGET)
        spent += solver.ResponseProto().deterministic_time
        solved[nb] = step
        if status in found and solver.ObjectiveValue() < objective:
            new = {cid for cid, var in small.class_vars.items() if solver.Value(var)}
            for k in nb:
                ids = {sec.class_id for sec in courses[k].sections}
                if ids & new != ids & chosen:
                    changed[k] = step
            chosen, objective = new, solver.ObjectiveValue()
    return chosen, True


def _small_model(sm: ScheduleModel, courses: list[SelectedCourse], prefs: Preferences, taken: int,
                 chosen: set[str] | None = None) -> ScheduleModel:
    """A model of these courses (sm's, maybe narrowed down), with as many
    optional courses as `taken`, starting from the classes in `chosen`."""
    small = build_model(courses, sm.constraints)
    if small.optional_taken:
        small.model.Add(sum(small.optional_taken) >= taken)
    if chosen is not None:
        for cid, var in small.class_vars.items():
            small.model.AddHint(var, cid in chosen)
    add_penalty_objective(small, prefs)
    return small


def _sketch(sm: ScheduleModel, prefs: Preferences, taken: int, max_time: float | None) -> set[str] | None:
    """The classes of the best schedule by the rules about days and times
    alone, or None if those are all the rules or it found none within SKETCH_BUDGET."""
    rules = replace(prefs, full_day_weight=0, busiest_day_weight=0, lunch_weight=0, idle_weight=0,
                    long_session_weight=0, pe_weight=0)
    if rules == prefs:
        return None
    rough = _small_model(sm, sm.courses, rules, taken)
    solver, status = _run(rough, max_time, SKETCH_BUDGET)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    return {cid for cid, var in rough.class_vars.items() if solver.Value(var)}


def find_best(sm: ScheduleModel, prefs: Preferences, max_time: float | None = None) -> SolveResult:
    """The schedule with the most optional courses and, among those, the lowest
    penalty. Mutates sm.model - build a fresh model per run.

    Small requests are solved exactly. When the whole model can't be solved
    within WHOLE_BUDGET, the best schedule found so far is improved two courses
    at a time (_improve): no change of two courses' classes makes it nicer."""
    found = (cp_model.OPTIMAL, cp_model.FEASIBLE)
    result = SolveResult()
    proven = True

    # Round 1: how many optional courses fit. Left to the penalty alone, none
    # would be added, since every extra class costs something.
    taken = 0
    if sm.optional_taken:
        sm.model.Maximize(sum(sm.optional_taken))
        solver, status = _run(sm, max_time)
        if status not in found:
            return result
        proven = status == cp_model.OPTIMAL
        taken = sum(solver.Value(t) for t in sm.optional_taken)
        sm.model.Add(sum(sm.optional_taken) >= taken)
        # Somewhere to start round 2 from.
        _hint(sm, {cid: solver.Value(var) for cid, var in sm.class_vars.items()})

    # Round 2: the nicest timetable with that many. CP-SAT solves the rules
    # about days and times well, but not the shape of each day (lunch, idle
    # time...): a schedule by the first is where it starts from.
    rough = _sketch(sm, prefs, taken, max_time)
    if rough is not None:
        _hint(sm, {cid: int(cid in rough) for cid in sm.class_vars})
    add_penalty_objective(sm, prefs)
    solver, status = _run(sm, max_time, WHOLE_BUDGET)
    if status not in found:
        solver, status = _run(sm, max_time)  # not even one schedule yet: no budget
        if status not in found:
            return result
    chosen = {cid for cid, var in sm.class_vars.items() if solver.Value(var)}
    if status != cp_model.OPTIMAL and sm.courses:
        # Too big to solve at once: better two courses at a time.
        chosen, done = _improve(sm, prefs, chosen, solver.ObjectiveValue(), taken, max_time)
        proven = proven and done
    if not proven:
        result.warnings.append(Issue("time_limit"))
    result.schedule = Schedule(tuple(cid for cid in sm.class_vars if cid in chosen))
    return result


def _infeasible_with(sm: ScheduleModel, lits: list[int], max_time: float | None):
    model = sm.model
    model.ClearAssumptions()
    model.AddAssumptions([sm.assumption_vars[i] for i in lits])
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1  # cores are only reported single-threaded
    if max_time is not None:
        solver.parameters.max_time_in_seconds = max_time
    status = solver.Solve(model)
    return status == cp_model.INFEASIBLE, solver


def explain_infeasibility(
    courses: list[SelectedCourse], constraints: Constraints, max_time: float | None = 10,
) -> list[Conflict]:
    """A minimal set of the user's choices that can't all hold at once: drop
    any one of them and (as far as these choices go) a schedule exists.
    Empty if the request is actually feasible or the check timed out."""
    sm = build_model(courses, constraints, diagnose=True)
    lits = list(sm.assumptions)
    infeasible, solver = _infeasible_with(sm, lits, max_time)
    if not infeasible:
        return []
    core = [lit for lit in solver.SufficientAssumptionsForInfeasibility() if lit in sm.assumptions]

    # The reported core isn't necessarily minimal: try dropping each member.
    i = 0
    while i < len(core):
        trial = core[:i] + core[i + 1:]
        if trial and _infeasible_with(sm, trial, max_time)[0]:
            core = trial
        else:
            i += 1
    return [sm.assumptions[lit] for lit in core]


def _ignoring_credits(
    courses: list[SelectedCourse], constraints: Constraints, prefs: Preferences, max_time: float | None,
) -> SolveResult:
    # Too few credits: as many as the maximum allows.
    loose = replace(constraints, min_credits=0)
    result = find_best(build_model(courses, loose), prefs, max_time)
    if result.schedule is None:
        # Too many: the required courses alone are over the maximum, and every
        # optional course would only add to it.
        required = [c for c in courses if c.required]
        result = find_best(build_model(required, replace(loose, max_credits=10**6)), prefs, max_time)
    return result


def solve(
    courses: list[SelectedCourse],
    constraints: Constraints,
    prefs: Preferences = Preferences(),
    max_time: float | None = None,
    soft_credits: bool = False,
) -> SolveResult:
    """One-call entry point for the CLI and the web app. `max_time` is seconds
    per solver round. When nothing is feasible, result.conflicts explains which
    choices clash. With soft_credits, a schedule that only misses the credit
    range is returned instead, and the caller reports the credits."""
    result = find_best(build_model(courses, constraints), prefs, max_time)
    if result.schedule is None and soft_credits:
        result = _ignoring_credits(courses, constraints, prefs, max_time)
        constraints = replace(constraints, min_credits=0, max_credits=10**6)  # not what failed
    if result.schedule is None:
        result.conflicts = explain_infeasibility(courses, constraints, max_time)
    return result
