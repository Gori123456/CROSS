"""
screenshot_util.py

Captures a single full-screen screenshot, used right after each "click_ok"
import confirmation so a still image of the completed batch can be saved
alongside its recording and attached to the batch report email.

Saved under:

    Output/
      <execution_day YYYY-MM-DD>/
        <same batch folder name used for the Records/ recording>/
          screenshot_<HH-MM-SS>.png

Uses the same mss + cv2 + numpy stack as screen_recorder.py, so no new
third-party dependency is introduced.
"""

import os

import cv2
import numpy as np
import mss

from logger_config import setup_logger

logger = setup_logger()


def capture_screenshot(output_path: str) -> str:
    """
    Grabs one frame of the primary monitor and saves it as a PNG at
    `output_path` (parent directories are created if needed).

    Returns `output_path` for convenience.
    """
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    with mss.mss() as sct:
        monitor = sct.monitors[1]  # primary monitor, full screen
        frame = np.array(sct.grab(monitor))
        frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
        cv2.imwrite(output_path, frame)

    logger.info(f"Screenshot saved: {output_path}")
    return output_path