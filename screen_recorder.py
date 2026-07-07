"""
screen_recorder.py

Background screen recorder used to capture a video of each individual
file-import batch that the automation performs.

On disk this produces:

    Records/
      2026-07-07/
        22Jun2026/
          recording_11-05-02.mp4      <- video for the "22Jun2026" import batch
        23Jun2026/
          recording_11-08-47.mp4      <- video for the "23Jun2026" import batch
      2026-07-08/
        ...

The top-level folder ("2026-07-07") is the date the automation actually
ran (execution day), same as the logs/ folder. Inside that, each import
batch gets its own sub-folder named after the JSON's "target_folder"
value (e.g. "22Jun2026", "23Jun2026"), so if the JSON lists N files to
import, you automatically get N separate videos under that day's
Records folder - no manual wiring needed per run.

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

        If a recording is already running, it is stopped/saved first so
        recordings never bleed into each other across batches.
        """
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