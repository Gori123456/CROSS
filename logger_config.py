"""
logger_config.py

Centralized logger setup for the automation project.

Log layout on disk:

    logs/
      2026-07-07/
        execution_09-15-32.log     <- 1st run today
        execution_14-02-10.log     <- 2nd run today
      2026-07-08/
        execution_08-45-01.log     <- 1st run tomorrow

- A new "day folder" (YYYY-MM-DD) is created automatically the first time
  the automation runs on a given date.
- Every time the automation is executed, a new timestamped log file is
  created inside *that day's* folder, so multiple runs on the same day
  are kept side by side instead of overwriting each other.
"""

import logging
import os
from datetime import datetime

# Root folder where all logs live (relative to this file's location)
BASE_LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")


def setup_logger(name: str = "automation") -> logging.Logger:
    """
    Creates (or returns, if already configured) a logger that writes to:
        logs/<YYYY-MM-DD>/execution_<HH-MM-SS>.log
    and also echoes messages to the console.

    Safe to call multiple times across modules (e.g. once in
    login_automation.py and once in administration_page.py) - the same
    underlying logger/file handler will be reused instead of creating
    duplicate handlers or duplicate log files for a single run.
    """
    logger = logging.getLogger(name)

    # Already configured (e.g. called earlier in the same run) -> reuse it
    if logger.handlers:
        return logger

    logger.setLevel(logging.DEBUG)

    now = datetime.now()
    day_folder = os.path.join(BASE_LOG_DIR, now.strftime("%Y-%m-%d"))
    os.makedirs(day_folder, exist_ok=True)

    log_filename = f"execution_{now.strftime('%H-%M-%S')}.log"
    log_path = os.path.join(day_folder, log_filename)

    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # File handler - one file per execution, stored in the day's folder
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)

    # Console handler - so terminal output looks the same as before
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.DEBUG)
    console_handler.setFormatter(formatter)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)

    logger.info(f"Logger initialized. Log file for this execution: {log_path}")

    return logger