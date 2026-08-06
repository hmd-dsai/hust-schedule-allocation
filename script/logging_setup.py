import logging
import os


def setup_logging(output_dir: str, timestamp: str, verbose: bool = False) -> str:
    """Configures the root logger once, at process start, and creates this run's
    archive folder (output_dir/run_<timestamp>/) - the caller should write this
    run's schedules.md/schedules.html into that same folder, so every artifact
    from one run lives together instead of accumulating as loose files directly
    in output_dir.

    Console handler: INFO by default, DEBUG if verbose=True.
    File handler: always DEBUG (the log file is the durable, complete record
    of a run, independent of what the user chose to see live on the console).

    Returns the per-run directory path.
    """
    run_dir = os.path.join(output_dir, f"run-{timestamp}")
    os.makedirs(run_dir, exist_ok=True)
    log_path = os.path.join(run_dir, "solver.log")

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)

    formatter = logging.Formatter("%(levelname)s: %(message)s")

    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.DEBUG if verbose else logging.INFO)
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)

    return run_dir
