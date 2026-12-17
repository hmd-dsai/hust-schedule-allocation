"""Thin command-line wrapper over the core, for local testing and debugging.

    python -m schedule_alloc [--config config.json] [--semester 20262 | --data ...] [--course ...]

Writes schedules.md, schedules.html and solver.log into paths.output_dir.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import date

from . import catalog, render, selection, solver, timetable
from .models import Constraints, Preferences, SolverSettings
from .validation import describe

logger = logging.getLogger("schedule_alloc")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _anchor(path: str, base_dir: str) -> str:
    return path if os.path.isabs(path) else os.path.join(base_dir, path)


def _parse_args(argv):
    p = argparse.ArgumentParser(prog="python -m schedule_alloc", description="HUST Schedule Allocator")
    p.add_argument("--config", default=os.path.join(PROJECT_ROOT, "config.json"),
                   help="Config file (default: config.json in the repo root)")
    p.add_argument("--semester", help="Use a published timetable from data/<semester>/ "
                   "(sets the timetable and week dates; overrides config 'semester')")
    p.add_argument("--data", help="Override paths.data (timetable .xlsx/.csv)")
    p.add_argument("--course", help="Override paths.course (course request JSON)")
    p.add_argument("--min_credits", type=int)
    p.add_argument("--max_credits", type=int)
    p.add_argument("--start_date", help="Override visual.week_1_start (YYYY-MM-DD)")
    p.add_argument("-v", "--verbose", action="store_true", help="DEBUG logging on the console")
    return p.parse_args(argv)


def load_config(args) -> dict:
    """Reads config.json; relative paths in it resolve against its own folder,
    CLI-flag paths against the current directory."""
    if not os.path.exists(args.config):
        raise FileNotFoundError(f"Configuration file not found: {args.config}")
    with open(args.config, encoding="utf-8") as f:
        try:
            cfg = json.load(f)
        except json.JSONDecodeError as e:
            raise ValueError(f"Config file '{args.config}' is not valid JSON: {e}") from e

    if args.semester:
        cfg["semester"] = args.semester
    required = ("course", "output_dir") if cfg.get("semester") else ("data", "course", "output_dir")
    for key in required:
        if key not in cfg.get("paths", {}):
            raise ValueError(f"Config file '{args.config}' is missing 'paths.{key}'.")

    base = os.path.dirname(os.path.abspath(args.config))
    paths = {k: _anchor(v, base) for k, v in cfg["paths"].items()}
    if cfg.get("semester"):
        # A published semester supplies the timetable and the week-date anchor;
        # explicit --data / --start_date still win.
        info = catalog.get_semester(str(cfg["semester"]))
        paths["data"] = info.timetable_path
        cfg.setdefault("visual", {})["week_1_start"] = info.week_1_start.isoformat()
    if args.data:
        paths["data"] = args.data
        cfg.pop("semester", None)  # an explicit file may be for any semester
    if args.course:
        paths["course"] = args.course
    cfg["paths"] = paths

    cons = cfg.setdefault("constraints", {})
    if args.min_credits is not None:
        cons["min_credits"] = args.min_credits
    if args.max_credits is not None:
        cons["max_credits"] = args.max_credits
    if args.start_date:
        cfg.setdefault("visual", {})["week_1_start"] = args.start_date
    return cfg


def _setup_logging(output_dir: str, verbose: bool) -> None:
    os.makedirs(output_dir, exist_ok=True)
    fmt = logging.Formatter("%(levelname)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    console = logging.StreamHandler()
    console.setLevel(logging.DEBUG if verbose else logging.INFO)
    console.setFormatter(fmt)
    file = logging.FileHandler(os.path.join(output_dir, "solver.log"), mode="w", encoding="utf-8")
    file.setLevel(logging.DEBUG)
    file.setFormatter(fmt)
    root.addHandler(console)
    root.addHandler(file)


def _describe(c, constraints: Constraints) -> str:
    if c.kind == "required":
        return f"required course {c.course_id}"
    if c.kind == "pinned":
        return f"pinned classes of {c.course_id}"
    if c.kind == "blocked":
        return (f"blocked time Thứ {c.slot.dotw} {render.mins_to_time(c.slot.start)}-"
                f"{render.mins_to_time(c.slot.end)}")
    if c.kind == "min_credits":
        return f"min_credits = {constraints.min_credits}"
    if c.kind == "max_credits":
        return f"max_credits = {constraints.max_credits}"
    return c.kind


def main(argv=None) -> int:
    args = _parse_args(argv)
    cfg = load_config(args)
    out_dir = cfg["paths"]["output_dir"]
    _setup_logging(out_dir, args.verbose)

    s = cfg.get("solver", {})
    constraints = Constraints(**cfg.get("constraints", {}))
    prefs = Preferences(**cfg.get("penalties", {}))
    for old in ("solution_limit", "diversity_threshold"):
        if old in s:
            logger.warning(f"config solver.{old} is no longer used (see solver.diversity_ratio).")
    settings = SolverSettings(
        target_count=s.get("export_top_n", 10),
        diversity_ratio=s.get("diversity_ratio", 0.3),
    )
    start = cfg.get("visual", {}).get("week_1_start")
    week_1_start = date.fromisoformat(start) if start else None

    try:
        tt = timetable.load(cfg["paths"]["data"], expect_semester=cfg.get("semester") and str(cfg["semester"]))
        courses, warnings = selection.select(tt, selection.load_requests(cfg["paths"]["course"]))
        result = solver.solve(courses, constraints, prefs, settings)
    except (ValueError, FileNotFoundError) as e:
        logger.error(str(e))
        return 1

    for w in [describe(i) for i in warnings] + result.warnings:
        logger.warning(w)
    if not result.schedules:
        logger.error("No schedule satisfies all the constraints.")
        if result.conflicts:
            logger.error("These can't all hold at once - drop or relax at least one:")
            for c in result.conflicts:
                logger.error("  - " + _describe(c, constraints))
        return 1

    with open(os.path.join(out_dir, "schedules.md"), "w", encoding="utf-8") as f:
        f.write(render.to_markdown(result.schedules, courses, tt.semester))
    with open(os.path.join(out_dir, "schedules.html"), "w", encoding="utf-8") as f:
        f.write(render.to_html(result.schedules, courses, tt.semester, week_1_start))
    logger.info(f"Wrote {len(result.schedules)} schedule(s) to {out_dir}/schedules.(md|html)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
