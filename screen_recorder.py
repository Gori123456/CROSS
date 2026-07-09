"""
screen_recorder.py

Background screen recorder used to capture a video of each individual
file-import batch that the automation performs.

On disk this produces:

    Records/
      2026-07-07/
        Process_01_22Jun2026_14-32-05_Client Master (CLN_MSTR_.csv)/
          recording_14-32-05.mp4
        Process_01_23Jun2026_14-36-40_Client Master (CLN_MSTR_.csv)/
          recording_14-36-40.mp4
        Process_02_22Jun2026_14-41-10_Client Master (CLN_MSTR_.csv)/
          recording_14-41-10.mp4
      2026-07-08/
        ...

The top-level folder ("2026-07-07") is the date the automation actually
ran (execution day), same as the logs/ folder. Inside that, each import
batch gets its own sub-folder identifying exactly which run produced it:

    <process_name>_<json_date>_<execution_time>_<client_value>

  - process_name:   the JSON process block that was running (e.g. "Process_01")
  - json_date:      the date being imported, taken from the JSON's
                     "target_folder" value (e.g. "22Jun2026")
  - execution_time: HH-MM-SS clock time the batch actually started recording
  - client_value:   the dropdown value selected for that batch (e.g.
                     "Client Master (CLN_MSTR_.csv)")

so every single import batch across every process/run gets its own
uniquely named, unambiguous folder - no overwrites, no manual wiring.

Recording happens on a background daemon thread so it never blocks the
pywinauto automation steps running on the main thread.
"""

import os
import threading
import time
from datetime import datetime

import cv2
import numpy as np
import mss

from logger_config import setup_logger

logger = setup_logger()

# Main "Records" folder, created alongside logs/ at the project root
BASE_RECORDS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Records")

# Characters that Windows does not allow in a folder/file name.
_INVALID_WIN_CHARS = '<>:"/\\|?*'


def _sanitize_folder_name(name: str) -> str:
    """
    Strips characters that are illegal in Windows folder names (e.g. the
    "*" in "CLN_MSTR_*.csv") and trims stray whitespace/dots, so values
    pulled straight out of the JSON (process name, client dropdown value,
    etc.) can be safely used as part of a folder name.
    """
    cleaned = "".join(ch for ch in name if ch not in _INVALID_WIN_CHARS)
    cleaned = cleaned.strip().rstrip(".")
    return cleaned or "unnamed"


def build_batch_folder_name(process_name: str, json_date: str, client_value: str, exec_time: str = None) -> str:
    """
    Builds the composite, uniquely-identifying folder name for one import
    batch's recording:

        <process_name>_<json_date>_<execution_time>_<client_value>

    e.g. "Process_01_22Jun2026_14-32-05_Client Master (CLN_MSTR_.csv)"

    `exec_time` defaults to "now" (HH-MM-SS) if not supplied.
    """
    exec_time = exec_time or datetime.now().strftime("%H-%M-%S")
    parts = [process_name or "Process", json_date or "unspecified_date", exec_time, client_value or "unspecified_client"]
    raw_name = "_".join(parts)
    return _sanitize_folder_name(raw_name)


class ScreenRecorder:
    """
    Lightweight background screen recorder.

    Usage:
        recorder = ScreenRecorder()
        recorder.start("22Jun2026")   # begins capturing to Records/22Jun2026/...
        ... do stuff on screen ...
        recorder.stop()               # finalizes and saves the .mp4
    """

    def __init__(self, fps: int = 8):
        self.fps = fps
        self._thread = None
        self._stop_event = threading.Event()
        self._writer = None
        self._output_path = None
        self._active_batch = None

    def is_active(self) -> bool:
        return self._thread is not None

    def start(self, batch_folder_name: str):
        """
        Starts recording into:
            Records/<execution_day YYYY-MM-DD>/<batch_folder_name>/recording_<HH-MM-SS>.mp4

        `batch_folder_name` is expected to already be the full composite
        name for this batch (e.g. built via build_batch_folder_name), but
        it is sanitized here as well so any illegal Windows path
        characters (like the "*" in a CSV glob pattern) never break
        folder creation.

        If a recording is already running, it is stopped/saved first so
        recordings never bleed into each other across batches.
        """
        batch_folder_name = _sanitize_folder_name(batch_folder_name)

        if self.is_active():
            logger.info(
                f"A recording for batch '{self._active_batch}' is still active; "
                f"finalizing it before starting '{batch_folder_name}'."
            )
            self.stop()

        now = datetime.now()
        day_folder = now.strftime("%Y-%m-%d")
        folder = os.path.join(BASE_RECORDS_DIR, day_folder, batch_folder_name)
        os.makedirs(folder, exist_ok=True)

        timestamp = now.strftime("%H-%M-%S")
        self._output_path = os.path.join(folder, f"recording_{timestamp}.mp4")
        self._active_batch = batch_folder_name

        self._stop_event.clear()
        self._thread = threading.Thread(target=self._record_loop, daemon=True)
        self._thread.start()
        logger.info(f"Screen recording started for import batch '{batch_folder_name}': {self._output_path}")

    def _record_loop(self):
        try:
            with mss.mss() as sct:
                monitor = sct.monitors[1]  # primary monitor, full screen
                width, height = monitor["width"], monitor["height"]

                fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                self._writer = cv2.VideoWriter(self._output_path, fourcc, self.fps, (width, height))

                frame_interval = 1.0 / self.fps
                while not self._stop_event.is_set():
                    loop_start = time.time()

                    frame = np.array(sct.grab(monitor))
                    frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
                    self._writer.write(frame)

                    elapsed = time.time() - loop_start
                    remaining = frame_interval - elapsed
                    if remaining > 0:
                        time.sleep(remaining)
        except Exception as e:
            logger.error(f"Screen recording loop failed for batch '{self._active_batch}': {e}", exc_info=True)
        finally:
            if self._writer is not None:
                self._writer.release()
                self._writer = None

    def stop(self):
        """Stops the active recording (if any) and finalizes the video file."""
        if not self.is_active():
            return

        self._stop_event.set()
        self._thread.join(timeout=15)
        self._thread = None

        logger.info(f"Screen recording stopped and saved for batch '{self._active_batch}': {self._output_path}")
        self._active_batch = None
        self._output_path = None