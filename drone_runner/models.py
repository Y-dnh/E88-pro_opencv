"""Typed models shared across the drone runner package."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class DeviceConfig:
    """Device network endpoint configuration."""

    drone_ip: str
    udp_control_port: int
    tcp_control_port: int
    udp_video_port: int


@dataclass(frozen=True)
class NetworkConfig:
    """Local network binding strategy."""

    local_ip: str
    local_ip_mode: str


@dataclass(frozen=True)
class StreamConfig:
    """Requested stream parameters passed over CTP."""

    format: int
    width: int
    height: int
    fps: int


@dataclass(frozen=True)
class RuntimeConfig:
    """Socket timing and retry settings."""

    socket_timeout_sec: float
    video_select_timeout_sec: float
    tcp_connect_retries: int
    tcp_connect_retry_delay_sec: float
    open_rts_startup_burst_count: int
    open_rts_startup_burst_delay_sec: float
    open_rts_idle_refresh_sec: float
    stale_frame_timeout_sec: float


@dataclass(frozen=True)
class ViewerConfig:
    """Viewer behavior configuration."""

    window_title: str
    fullscreen: bool
    rotate_90_clockwise: bool
    show_fps: bool


@dataclass(frozen=True)
class AppConfig:
    """Full application configuration loaded from config.json."""

    device: DeviceConfig
    network: NetworkConfig
    stream: StreamConfig
    runtime: RuntimeConfig
    viewer: ViewerConfig


@dataclass(frozen=True)
class JieliSegment:
    """One parsed Jieli transport segment."""

    frame_type: int
    payload_len: int
    frame_index: int
    total_frame_size: int
    timestamp: int
    reserved: int
    payload: bytes
    segment_offset: int


@dataclass
class VideoFrameBuffer:
    """Assembly buffer for one logical JPEG frame."""

    total_size: int
    data: bytearray
    received_size: int
    last_update: float


@dataclass
class SessionStats:
    """Runtime counters for the active video session."""

    frames_ok: int = 0
    frames_bad: int = 0


@dataclass
class SessionContext:
    """Resolved runtime context for one runner session."""

    config: AppConfig
    local_ip: str
    screen_width: int
    screen_height: int


@dataclass(frozen=True)
class DecodeResult:
    """Decode result for one fully assembled JPEG."""

    frame_bgr: Optional[object]
    error: Optional[str]

