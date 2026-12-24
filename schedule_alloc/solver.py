"""CP-SAT model and the search for the one best schedule."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace

from ortools.sat.python import cp_model

from .models import (
    BT, LT, LT_BT, MINUTES_PER_WEEK, Conflict, Constraints, Issue, Preferences, Schedule,
    SelectedCourse, Section, SolveResult,
)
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

    return ScheduleModel(model, class_vars, sections_by_id, optional_taken, assumptions, assumption_vars)


def add_penalty_objective(sm: ScheduleModel, prefs: Preferences) -> cp_model.LinearExpr:
    """Encodes scoring.penalty() as a linear objective and minimizes it.

    Like scoring.penalty it works per week, summed over weeks:
    - early/late: a fixed cost per selected section (per meeting, per week it runs)
    - days:       day_{w,d} <=> some selected section meets on weekday d in week w
    - gaps:       per week, empty weekdays between its first and last campus day
                  = last - first + 1 - (number of campus days), 0 if none
    Weeks in which exactly the same sections meet on the same days are
    identical, so they share variables and are weighted by how often they occur.
    """
    m = sm.model
    terms = []
    # week -> {weekday -> section IDs meeting then}
    week_days: dict[int, dict[int, set[str]]] = {}

    for cid, var in sm.class_vars.items():
        cost = 0
        for iv in sm.sections_by_id[cid].intervals:
            per_meeting = 0
            if iv.day_start < prefs.early_morning_threshold:
                per_meeting += prefs.early_morning_weight
            if iv.day_end > prefs.late_afternoon_threshold:
                per_meeting += prefs.late_afternoon_weight
            cost += per_meeting * len(iv.weeks)
            for w in iv.weeks:
                week_days.setdefault(w, {}).setdefault(iv.dotw, set()).add(cid)
        if cost:
            terms.append(cost * var)

    # Group identical weeks.
    shapes: dict[tuple, int] = {}
    for days in week_days.values():
        shape = tuple(sorted((d, tuple(sorted(ids))) for d, ids in days.items()))
        shapes[shape] = shapes.get(shape, 0) + 1

    for n, (shape, count) in enumerate(shapes.items()):
        day_vars = {}
        for d, ids in shape:
            day = m.NewBoolVar(f"day_{n}_{d}")
            # exact OR, so gaps can't be gamed by switching on an empty day
            m.AddMaxEquality(day, [sm.class_vars[cid] for cid in ids])
            day_vars[d] = day
        terms.append(count * prefs.unique_day_weight * sum(day_vars.values()))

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
            terms.append(count * prefs.gap_day_weight
                         * (last - first + any_day - sum(day_vars.values())))

    objective = sum(terms)
    m.Minimize(objective)
    return objective


def _run(sm: ScheduleModel, max_time: float | None) -> tuple[cp_model.CpSolver, int]:
    solver = cp_model.CpSolver()
    # Single worker keeps results reproducible; these models solve in well
    # under a second.
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 0
    if max_time is not None:
        solver.parameters.max_time_in_seconds = max_time
    status = solver.Solve(sm.model)
    logger.debug(f"Solver status {solver.StatusName(status)} in {solver.WallTime():.2f}s")
    return solver, status


def find_best(sm: ScheduleModel, prefs: Preferences, max_time: float | None = None) -> SolveResult:
    """The schedule with the most optional courses and, among those, the lowest
    penalty. Mutates sm.model - build a fresh model per run."""
    found = (cp_model.OPTIMAL, cp_model.FEASIBLE)
    result = SolveResult()
    proven = True

    # Round 1: how many optional courses fit. Left to the penalty alone, none
    # would be added, since every extra class costs something.
    if sm.optional_taken:
        taken = sum(sm.optional_taken)
        sm.model.Maximize(taken)
        solver, status = _run(sm, max_time)
        if status not in found:
            return result
        proven = status == cp_model.OPTIMAL
        sm.model.Add(taken >= solver.Value(taken))
        # Somewhere to fall back on if round 2 runs out of time.
        for var in sm.class_vars.values():
            sm.model.AddHint(var, solver.Value(var))

    # Round 2: the nicest timetable with that many.
    add_penalty_objective(sm, prefs)
    solver, status = _run(sm, max_time)
    if status not in found:
        return result
    if not (proven and status == cp_model.OPTIMAL):
        result.warnings.append(Issue("time_limit"))
    result.schedule = Schedule(tuple(cid for cid, v in sm.class_vars.items() if solver.Value(v)))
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
