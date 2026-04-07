"""OpenCV preview rendering."""

from __future__ import annotations

import ctypes
import time

import cv2
import numpy as np

from .models import ViewerConfig


def get_screen_resolution() -> tuple[int, int]:
    """Return the current screen resolution with a safe fallback."""
    try:
        user32 = ctypes.windll.user32
        return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    except Exception:
        return 1920, 1080


class FrameViewer:
    """Stateful OpenCV viewer with FPS overlay and fullscreen support."""

    def __init__(self, config: ViewerConfig, screen_size: tuple[int, int]) -> None:
        self._config = config
        self._screen_width, self._screen_height = screen_size
        self._fps_history: list[float] = []

    def open(self) -> None:
        """Create the OpenCV display window."""
        cv2.namedWindow(self._config.window_title, cv2.WINDOW_NORMAL)
        if self._config.fullscreen:
            cv2.setWindowProperty(self._config.window_title, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)

    def show(self, frame_bgr: np.ndarray) -> None:
        """Render one frame, optionally with FPS overlay."""
        now_t = time.time()
        self._fps_history.append(now_t)
        while self._fps_history and self._fps_history[0] < now_t - 1.0:
            self._fps_history.pop(0)

        canvas = self._build_canvas(frame_bgr)
        if self._config.show_fps:
            fps_text = f"FPS: {len(self._fps_history)}"
            cv2.putText(canvas, fps_text, (40, 80), cv2.FONT_HERSHEY_SIMPLEX, 2.0, (0, 255, 0), 4)
        help_text = "[F] Front Cam  |  [R] Bottom Cam  |  [Q] Quit"
        cv2.putText(canvas, help_text, (40, self._screen_height - 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 200, 255), 3)
        cv2.imshow(self._config.window_title, canvas)

    def get_key(self) -> str | None:
        """Return the pressed key as a string or None."""
        key = cv2.waitKey(1) & 0xFF
        if key != 255:
            return chr(key).lower()
        return None

    def close(self) -> None:
        """Destroy OpenCV windows."""
        cv2.destroyAllWindows()

    def _build_canvas(self, frame_bgr: np.ndarray) -> np.ndarray:
        """Resize the frame to screen size while preserving aspect ratio."""
        height, width = frame_bgr.shape[:2]
        scale = min(self._screen_width / width, self._screen_height / height)
        new_width = int(width * scale)
        new_height = int(height * scale)

        resized = cv2.resize(frame_bgr, (new_width, new_height), interpolation=cv2.INTER_LANCZOS4)
        canvas = np.zeros((self._screen_height, self._screen_width, 3), dtype=np.uint8)
        y_offset = (self._screen_height - new_height) // 2
        x_offset = (self._screen_width - new_width) // 2
        canvas[y_offset : y_offset + new_height, x_offset : x_offset + new_width] = resized
        return canvas
