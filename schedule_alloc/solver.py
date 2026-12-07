"""CP-SAT model and the iterative diverse-schedule search."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from ortools.sat.python import cp_model

from . import scoring
from .models import (
    BT, LT, LT_BT, MINUTES_PER_WEEK, Constraints, Preferences, Schedule,
    SelectedCourse, Section, SolverSettings, SolveResult,
)

logger = logging.getLogger(__name__)

# Integer scale for each course's inverse-flexibility (1/N) diversity weight.
# Only its ratio to SolverSettings.diversity_threshold matters.
DIVERSITY_WEIGHT_SCALE = 1000


class InfeasibleInput(ValueError):
    """The request can't be modelled at all (as opposed to having no solution)."""


@dataclass
class ScheduleModel:
    model: cp_model.CpModel
    class_vars: dict[str, cp_model.IntVar]   # creation order = output order
    class_weights: dict[str, int]            # diversity weight per decision var
    sections_by_id: dict[str, Section]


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
    class_weights: dict[str, int] = {}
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

        # Fewer options -> each swap counts for more toward diversity.
        weighted = ltbt + bt + list(crs.tn_sections)
        if weighted:
            w = DIVERSITY_WEIGHT_SCALE // len(weighted)
            for s in weighted:
                class_weights[s.class_id] = w

    # 3. Credit bounds.
    total_credits = 0
    for crs in courses:
        primary = [class_vars[s.class_id] for s in crs.reg_sections if s.type in (LT_BT, BT)]
        total_credits += sum(primary) * crs.course.credits
    model.Add(total_credits >= constraints.min_credits)
    model.Add(total_credits <= constraints.max_credits)

    return ScheduleModel(model, class_vars, class_weights, sections_by_id)


class _Collector(cp_model.CpSolverSolutionCallback):
    def __init__(self, class_vars, limit):
        super().__init__()
        self._class_vars = class_vars
        self._limit = limit
        self.solutions: list[tuple[str, ...]] = []
        self.limit_hit = False

    def on_solution_callback(self):
        self.solutions.append(tuple(cid for cid, v in self._class_vars.items() if self.Value(v)))
        if len(self.solutions) >= self._limit:
            self.limit_hit = True
            self.StopSearch()


def _enumerate(sm: ScheduleModel, limit: int, max_time: float | None) -> list[tuple[str, ...]]:
    solver = cp_model.CpSolver()
    solver.parameters.enumerate_all_solutions = True
    if max_time is not None:
        solver.parameters.max_time_in_seconds = max_time
    collector = _Collector(sm.class_vars, limit)
    status = solver.Solve(sm.model, collector)
    logger.debug(
        f"Solver status {solver.StatusName(status)}: {len(collector.solutions)} solution(s)"
        + (" (limit reached)" if collector.limit_hit else "")
    )
    return collector.solutions


def generate_diverse(
    sm: ScheduleModel, prefs: Preferences, settings: SolverSettings,
) -> SolveResult:
    """Repeatedly: enumerate up to `solution_limit` schedules, keep the best one,
    then require every later schedule to differ from it by at least
    `diversity_threshold` weighted points. Mutates sm.model (adds those
    constraints) - build a fresh model per run.
    """
    result = SolveResult()

    for iteration in range(settings.target_count):
        solutions = _enumerate(sm, settings.solution_limit, settings.max_time_per_round)
        if not solutions:
            if result.schedules:
                result.warnings.append(
                    f"Found {len(result.schedules)} of {settings.target_count} schedules: "
                    "no other schedule is different enough from the ones already found."
                )
            break

        scored = [Schedule(ids, scoring.penalty(ids, sm.sections_by_id, prefs)) for ids in solutions]
        scored.sort(key=lambda s: s.penalty)  # stable: ties keep solver order
        winner = scored[0]
        result.schedules.append(winner)

        # sum_{i not in S} W_i*V_i - sum_{i in S} W_i*V_i >= D - sum_{i in S} W_i
        w = sm.class_weights
        selected = set(winner.class_ids) & w.keys()
        not_in_s = [w[cid] * sm.class_vars[cid] for cid in w if cid not in selected]
        in_s = [w[cid] * sm.class_vars[cid] for cid in selected]
        sm.model.Add(
            sum(not_in_s) - sum(in_s)
            >= settings.diversity_threshold - sum(w[cid] for cid in selected)
        )
        logger.info(f"Kept schedule {iteration + 1}/{settings.target_count} (penalty {winner.penalty}).")

    result.schedules.sort(key=lambda s: s.penalty)
    return result


def solve(
    courses: list[SelectedCourse],
    constraints: Constraints,
    prefs: Preferences,
    settings: SolverSettings,
) -> SolveResult:
    """One-call entry point for the CLI and the web app."""
    return generate_diverse(build_model(courses, constraints), prefs, settings)
