import logging
import os


def setup_logging(output_dir: str, timestamp: str, verbose: bool = False) -> str:
    """Configures the root logger once, at process start.

    Console handler: INFO by default, DEBUG if verbose=True.
    File handler: always DEBUG (the log file is the durable, complete record
    of a run, independent of what the user chose to see live on the console).

    Returns the path to the log file.
    """
    os.makedirs(output_dir, exist_ok=True)
    log_path = os.path.join(output_dir, f"run-{timestamp}.log")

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

    return log_path
