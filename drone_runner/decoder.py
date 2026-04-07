"""JPEG decode helpers."""

from __future__ import annotations

import cv2
import numpy as np

from .models import DecodeResult


def decode_jpeg_frame(jpeg_bytes: bytes, rotate_90_clockwise: bool) -> DecodeResult:
    """Decode one assembled JPEG into a BGR frame."""
    try:
        buffer = np.frombuffer(jpeg_bytes, np.uint8)
        frame = cv2.imdecode(buffer, cv2.IMREAD_COLOR)
    except Exception as exc:
        return DecodeResult(frame_bgr=None, error=f"cv2.imdecode failed: {exc}")

    if frame is None:
        return DecodeResult(frame_bgr=None, error="cv2.imdecode returned None")

    if rotate_90_clockwise:
        frame = cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)

    return DecodeResult(frame_bgr=frame, error=None)

