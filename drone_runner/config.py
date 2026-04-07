"""Configuration loading and validation."""

from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any

from .models import AppConfig, DeviceConfig, NetworkConfig, RuntimeConfig, StreamConfig, ViewerConfig


VALID_LOCAL_IP_MODES: set[str] = {"auto", "manual", "auto_with_override"}


def _as_dict(value: Any, field_name: str) -> dict[str, Any]:
    """Validate that a value is a mapping."""
    if not isinstance(value, dict):
        raise ValueError(f"Expected '{field_name}' to be an object.")
    return value


def _require_str(data: dict[str, Any], key: str) -> str:
    """Read a required string field."""
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected '{key}' to be a non-empty string.")
    return value.strip()


def _optional_str(data: dict[str, Any], key: str) -> str:
    """Read an optional string field."""
    value = data.get(key, "")
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"Expected '{key}' to be a string.")
    return value.strip()


def _require_int(data: dict[str, Any], key: str) -> int:
    """Read a required integer field."""
    value = data.get(key)
    if not isinstance(value, int):
        raise ValueError(f"Expected '{key}' to be an integer.")
    return value


def _require_number(data: dict[str, Any], key: str) -> float:
    """Read a required numeric field."""
    value = data.get(key)
    if not isinstance(value, (int, float)):
        raise ValueError(f"Expected '{key}' to be numeric.")
    return float(value)


def _require_bool(data: dict[str, Any], key: str) -> bool:
    """Read a required boolean field."""
    value = data.get(key)
    if not isinstance(value, bool):
        raise ValueError(f"Expected '{key}' to be a boolean.")
    return value


def load_config(config_path: Path) -> AppConfig:
    """Load and validate application configuration from JSON."""
    raw = json.loads(config_path.read_text(encoding="utf-8"))

    device_raw = _as_dict(raw.get("device"), "device")
    network_raw = _as_dict(raw.get("network"), "network")
    stream_raw = _as_dict(raw.get("stream"), "stream")
    runtime_raw = _as_dict(raw.get("runtime"), "runtime")
    viewer_raw = _as_dict(raw.get("viewer"), "viewer")

    device = DeviceConfig(
        drone_ip=_require_str(device_raw, "drone_ip"),
        udp_control_port=_require_int(device_raw, "udp_control_port"),
        tcp_control_port=_require_int(device_raw, "tcp_control_port"),
        udp_video_port=_require_int(device_raw, "udp_video_port"),
    )

    local_ip_mode = _require_str(network_raw, "local_ip_mode")
    if local_ip_mode not in VALID_LOCAL_IP_MODES:
        raise ValueError(f"Expected 'local_ip_mode' to be one of {sorted(VALID_LOCAL_IP_MODES)}.")
    network = NetworkConfig(
        local_ip=_optional_str(network_raw, "local_ip"),
        local_ip_mode=local_ip_mode,
    )

    stream = StreamConfig(
        format=_require_int(stream_raw, "format"),
        width=_require_int(stream_raw, "width"),
        height=_require_int(stream_raw, "height"),
        fps=_require_int(stream_raw, "fps"),
    )

    runtime = RuntimeConfig(
        socket_timeout_sec=_require_number(runtime_raw, "socket_timeout_sec"),
        video_select_timeout_sec=_require_number(runtime_raw, "video_select_timeout_sec"),
        tcp_connect_retries=_require_int(runtime_raw, "tcp_connect_retries"),
        tcp_connect_retry_delay_sec=_require_number(runtime_raw, "tcp_connect_retry_delay_sec"),
        open_rts_startup_burst_count=_require_int(runtime_raw, "open_rts_startup_burst_count"),
        open_rts_startup_burst_delay_sec=_require_number(runtime_raw, "open_rts_startup_burst_delay_sec"),
        open_rts_idle_refresh_sec=_require_number(runtime_raw, "open_rts_idle_refresh_sec"),
        stale_frame_timeout_sec=_require_number(runtime_raw, "stale_frame_timeout_sec"),
    )

    viewer = ViewerConfig(
        window_title=_require_str(viewer_raw, "window_title"),
        fullscreen=_require_bool(viewer_raw, "fullscreen"),
        rotate_90_clockwise=_require_bool(viewer_raw, "rotate_90_clockwise"),
        show_fps=_require_bool(viewer_raw, "show_fps"),
    )

    return AppConfig(
        device=device,
        network=network,
        stream=stream,
        runtime=runtime,
        viewer=viewer,
    )


def probe_local_ip_for_target(target_ip: str, target_port: int) -> str:
    """Discover which local source IP the OS would select for the target route."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect((target_ip, target_port))
        return probe.getsockname()[0]
    finally:
        probe.close()


def resolve_local_ip(config: AppConfig) -> str:
    """Resolve the effective local IP according to the configured strategy."""
    mode = config.network.local_ip_mode
    configured_ip = config.network.local_ip

    if mode == "manual":
        if not configured_ip:
            raise ValueError("local_ip_mode=manual requires network.local_ip.")
        return configured_ip

    if mode == "auto_with_override" and configured_ip:
        return configured_ip

    return probe_local_ip_for_target(config.device.drone_ip, config.device.tcp_control_port)
