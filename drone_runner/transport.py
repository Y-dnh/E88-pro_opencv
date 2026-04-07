"""Jieli transport parsing and frame reassembly."""

from __future__ import annotations

import struct
import time

from .models import JieliSegment, VideoFrameBuffer


JIELI_HEADER_SIZE: int = 20


def iter_jieli_segments(packet: bytes) -> list[JieliSegment]:
    """Parse all Jieli transport segments contained in one UDP packet."""
    segments: list[JieliSegment] = []
    offset = 0
    while offset + JIELI_HEADER_SIZE <= len(packet):
        payload_len = struct.unpack("<H", packet[offset + 2 : offset + 4])[0]
        if offset + JIELI_HEADER_SIZE + payload_len > len(packet):
            break

        segments.append(
            JieliSegment(
                frame_type=packet[offset],
                payload_len=payload_len,
                frame_index=struct.unpack("<I", packet[offset + 4 : offset + 8])[0],
                total_frame_size=struct.unpack("<I", packet[offset + 8 : offset + 12])[0],
                timestamp=struct.unpack("<I", packet[offset + 12 : offset + 16])[0],
                reserved=struct.unpack("<I", packet[offset + 16 : offset + 20])[0],
                payload=packet[offset + JIELI_HEADER_SIZE : offset + JIELI_HEADER_SIZE + payload_len],
                segment_offset=offset,
            )
        )
        offset += JIELI_HEADER_SIZE + payload_len
    return segments


def append_segment(
    frame_buffers: dict[int, VideoFrameBuffer],
    segment: JieliSegment,
) -> bytes | None:
    """Append one segment to its frame buffer and return the completed JPEG if finished."""
    if segment.frame_index not in frame_buffers:
        frame_buffers[segment.frame_index] = VideoFrameBuffer(
            total_size=segment.total_frame_size,
            data=bytearray(segment.total_frame_size),
            received_size=0,
            last_update=time.time(),
        )

    buffer = frame_buffers[segment.frame_index]
    buffer.last_update = time.time()

    start = buffer.received_size
    if start + len(segment.payload) <= buffer.total_size:
        buffer.data[start : start + len(segment.payload)] = segment.payload
        buffer.received_size += len(segment.payload)

    if buffer.received_size >= buffer.total_size and buffer.total_size > 0:
        completed = bytes(buffer.data)
        del frame_buffers[segment.frame_index]
        return completed

    return None


def drop_stale_buffers(frame_buffers: dict[int, VideoFrameBuffer], stale_after_sec: float) -> None:
    """Drop incomplete frame buffers that have not been updated recently."""
    now = time.time()
    for frame_index in list(frame_buffers.keys()):
        if now - frame_buffers[frame_index].last_update > stale_after_sec:
            del frame_buffers[frame_index]
