"""CP-SAT model and the iterative diverse-schedule search."""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field

from ortools.sat.python import cp_model

from . import scoring
from .models import (
    BT, LT, LT_BT, MINUTES_PER_WEEK, Constraints, Preferences, Schedule,
    SelectedCourse, Section, SolverSettings, SolveResult,
)

logger = logging.getLogger(__name__)

# Integer scale for each decision group's inverse-flexibility (1/N) weight.
DIVERSITY_WEIGHT_SCALE = 1000


class InfeasibleInput(ValueError):
    """The request can't be modelled at all (as opposed to having no solution)."""


TimePattern = frozenset  # of (dotw, day_start, day_end)


@dataclass
class DecisionGroup:
    """One independent choice within a course - its LT/BT pick, or its TN pick -
    with the candidate sections bucketed by weekly time pattern. Sections that
    meet at exactly the same weekly slots look identical on a timetable, so
    for diversity purposes they are one option."""
    course_id: str
    weight: int                                   # DIVERSITY_WEIGHT_SCALE // len(patterns)
    patterns: dict[TimePattern, list[str]] = field(default_factory=dict)  # -> class IDs


@dataclass
class ScheduleModel:
    model: cp_model.CpModel
    class_vars: dict[str, cp_model.IntVar]   # creation order = output order
    groups: list[DecisionGroup]
    sections_by_id: dict[str, Section]

    @property
    def max_distance(self) -> int:
        """Largest diversity distance two schedules could have, ignoring clashes:
        every flexible group swaps pattern (one out + one in = 2 x weight)."""
        return sum(2 * g.weight for g in self.groups if len(g.patterns) > 1)


def _time_pattern(sec: Section, lt_by_id: dict[str, Section]) -> TimePattern:
    """Weekly slots a pick occupies: the section itself plus, for a BT, its LT."""
    intervals = list(sec.intervals)
    if sec.type == BT and sec.attached_class_id in lt_by_id:
        intervals += lt_by_id[sec.attached_class_id].intervals
    return frozenset((iv.dotw, iv.day_start, iv.day_end) for iv in intervals)


def _decision_group(course_id: str, picks: list[Section], lt_by_id) -> DecisionGroup | None:
    if not picks:
        return None
    patterns: dict[TimePattern, list[str]] = {}
    for sec in picks:
        patterns.setdefault(_time_pattern(sec, lt_by_id), []).append(sec.class_id)
    return DecisionGroup(course_id, DIVERSITY_WEIGHT_SCALE // len(patterns), patterns)


def build_model(courses: list[SelectedCourse], constraints: Constraints) -> ScheduleModel:
    if constraints.min_credits > constraints.max_credits:
        raise InfeasibleInput(
            f"min_credits ({constraints.min_credits}) exceeds "
            f"max_credits ({constraints.max_credits})."
        )

    model = cp_model.CpModel()
    class_vars: dict[str, cp_model.IntVar] = {}
    sections_by_id: dict[str, Section] = {}
    all_intervals = []

    # 1. No two selected sections may overlap in any week.
    for crs in courses:
        for sec in crs.reg_sections + crs.tn_sections:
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

    # 2. Pick one LT+BT or BT per course (exactly one if required); an LT is
    #    selected exactly when one of its BTs is; at most/exactly one TN.
    groups: list[DecisionGroup] = []
    for crs in courses:
        cid = crs.course.course_id
        reg = crs.reg_sections
        ltbt = [s for s in reg if s.type == LT_BT]
        bt = [s for s in reg if s.type == BT]
        lt = [s for s in reg if s.type == LT]

        known = {s.class_id for s in ltbt + bt + lt}
        for s in reg:
            if s.class_id not in known:
                logger.warning(
                    f"Class '{s.class_id}' in course '{cid}' has unrecognized type "
                    f"'{s.type}' (expected LT, BT or LT+BT) - it is left unconstrained."
                )

        primary = [class_vars[s.class_id] for s in ltbt + bt]
        if primary:
            if crs.required:
                model.AddExactlyOne(primary)
            else:
                model.AddAtMostOne(primary)
        elif crs.required and reg:
            raise InfeasibleInput(
                f"Required course '{cid}' only has lecture (LT) sections with no BT or "
                "LT+BT to register for - check the timetable data."
            )

        for lt_sec in lt:
            pointing = [class_vars[s.class_id] for s in bt if s.attached_class_id == lt_sec.class_id]
            if not pointing:
                logger.warning(
                    f"LT class '{lt_sec.class_id}' in course '{cid}' has no BT attached "
                    "to it - it can never be selected."
                )
            model.Add(class_vars[lt_sec.class_id] == sum(pointing))

        if crs.tn_sections:
            tn_vars = [class_vars[s.class_id] for s in crs.tn_sections]
            if crs.required:
                model.AddExactlyOne(tn_vars)
            else:
                model.AddAtMostOne(tn_vars)

        lt_by_id = {s.class_id: s for s in lt}
        for picks in (ltbt + bt, list(crs.tn_sections)):
            group = _decision_group(cid, picks, lt_by_id)
            if group:
                groups.append(group)

    # 3. Credit bounds.
    total_credits = 0
    for crs in courses:
        primary = [class_vars[s.class_id] for s in crs.reg_sections if s.type in (LT_BT, BT)]
        total_credits += sum(primary) * crs.course.credits
    model.Add(total_credits >= constraints.min_credits)
    model.Add(total_credits <= constraints.max_credits)

    return ScheduleModel(model, class_vars, groups, sections_by_id)


def add_penalty_objective(sm: ScheduleModel, prefs: Preferences) -> cp_model.LinearExpr:
    """Encodes scoring.penalty() as a linear objective and minimizes it, so each
    round returns the best schedule rather than the best of an arbitrary sample.

    - early/late: a fixed cost per selected section (sum over its meetings)
    - days:       day_d <=> some selected section meets on weekday d
    - gaps:       empty weekdays between first and last campus day
                  = last - first + 1 - (number of campus days), 0 if none
    """
    m = sm.model
    terms = []
    sections_on_day: dict[int, list[cp_model.IntVar]] = {}

    for cid, var in sm.class_vars.items():
        cost = 0
        for iv in sm.sections_by_id[cid].intervals:
            if iv.day_start < prefs.early_morning_threshold:
                cost += prefs.early_morning_weight
            if iv.day_end > prefs.late_afternoon_threshold:
                cost += prefs.late_afternoon_weight
            sections_on_day.setdefault(iv.dotw, []).append(var)
        if cost:
            terms.append(cost * var)

    days = sorted(sections_on_day)
    day_vars = {}
    for d in days:
        day = m.NewBoolVar(f"day_{d}")
        m.AddMaxEquality(day, sections_on_day[d])  # exact OR, so gaps can't be gamed
        day_vars[d] = day
    terms.append(prefs.unique_day_weight * sum(day_vars.values()))

    if days and prefs.gap_day_weight:
        lo, hi = days[0], days[-1]
        first = m.NewIntVar(lo, hi, "first_day")
        last = m.NewIntVar(lo, hi, "last_day")
        any_day = m.NewBoolVar("any_day")
        m.AddMaxEquality(any_day, list(day_vars.values()))
        m.Add(last >= first)
        for d, day in day_vars.items():
            m.Add(first <= d).OnlyEnforceIf(day)
            m.Add(last >= d).OnlyEnforceIf(day)
        # Minimisation pulls first/last tight onto the real first/last day.
        terms.append(prefs.gap_day_weight * (last - first + any_day - sum(day_vars.values())))

    objective = sum(terms)
    m.Minimize(objective)
    return objective


def _solve_best(sm: ScheduleModel, settings: SolverSettings) -> tuple[tuple[str, ...], bool] | None:
    """Best schedule under the current constraints: (class IDs, proven optimal),
    or None if no schedule is left."""
    solver = cp_model.CpSolver()
    # Single worker keeps results reproducible; these models solve in well
    # under a second.
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 0
    if settings.max_time_per_round is not None:
        solver.parameters.max_time_in_seconds = settings.max_time_per_round
    status = solver.Solve(sm.model)
    logger.debug(f"Solver status {solver.StatusName(status)} in {solver.WallTime():.2f}s")
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    ids = tuple(cid for cid, v in sm.class_vars.items() if solver.Value(v))
    return ids, status == cp_model.OPTIMAL


def diversity_threshold(sm: ScheduleModel, ratio: float) -> int:
    """Distance every new schedule must keep from each one already kept. At
    least 1, so a schedule with the same time slots as a kept one (differing
    only in class ID or room) never counts as new."""
    return max(1, math.ceil(ratio * sm.max_distance))


def _distance_terms(sm: ScheduleModel, kept: Schedule):
    """Linear expression for the weighted distance from `kept`: a group whose
    pattern changes contributes 2 x weight (old pattern off, new one on)."""
    chosen = set(kept.class_ids)
    terms, const = [], 0
    for g in sm.groups:
        for ids in g.patterns.values():
            indicator = sum(sm.class_vars[cid] for cid in ids)  # 0/1: at most one pick per group
            if chosen.intersection(ids):
                terms.append(-g.weight * indicator)
                const += g.weight
            else:
                terms.append(g.weight * indicator)
    return sum(terms) + const


def generate_diverse(
    sm: ScheduleModel, prefs: Preferences, settings: SolverSettings,
) -> SolveResult:
    """Repeatedly: find the lowest-penalty schedule, keep it, then require every
    later schedule to differ from it by at least the diversity threshold (see
    diversity_threshold). Mutates sm.model - build a fresh model per run.
    """
    result = SolveResult()
    add_penalty_objective(sm, prefs)
    threshold = diversity_threshold(sm, settings.diversity_ratio)
    logger.debug(f"Diversity threshold {threshold} of max distance {sm.max_distance}.")

    for iteration in range(settings.target_count):
        found = _solve_best(sm, settings)
        if found is None:
            if result.schedules:
                result.warnings.append(
                    f"Found {len(result.schedules)} of {settings.target_count} schedules: "
                    "no other schedule is different enough from the ones already found."
                )
            break
        ids, optimal = found
        if not optimal:
            result.warnings.append(
                f"Schedule {iteration + 1} hit the time limit; it may not be the best possible."
            )
        kept = Schedule(ids, scoring.penalty(ids, sm.sections_by_id, prefs))
        result.schedules.append(kept)
        sm.model.Add(_distance_terms(sm, kept) >= threshold)
        logger.info(f"Kept schedule {iteration + 1}/{settings.target_count} (penalty {kept.penalty}).")

    result.schedules.sort(key=lambda s: s.penalty)  # stable
    return result


def solve(
    courses: list[SelectedCourse],
    constraints: Constraints,
    prefs: Preferences,
    settings: SolverSettings,
) -> SolveResult:
    """One-call entry point for the CLI and the web app."""
    return generate_diverse(build_model(courses, constraints), prefs, settings)
