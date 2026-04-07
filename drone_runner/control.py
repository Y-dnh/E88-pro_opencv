"""UDP wakeup and TCP control-plane helpers."""

from __future__ import annotations

import json
import socket
import struct
import threading
import time

from .logging_utils import log
from .models import AppConfig


CONTROL_OPEN_RTS: bytes = bytes((0xCC, 0x5A, 0x01, 0x82, 0x02, 0x36, 0xB7))
CONTROL_FRONT_CAM: bytes = bytes((0xCC, 0x5A, 0x01, 0x82, 0x02, 0x38, 0xB9))
CONTROL_REAR_CAM: bytes = bytes((0xCC, 0x5A, 0x01, 0x82, 0x02, 0x39, 0xB8))
CTP_SIGNATURE: bytes = b"CTP:"
TOPIC_VIDEO_PARAM: str = "VIDEO_PARAM"
TOPIC_OPEN_RT_STREAM: str = "OPEN_RT_STREAM"


def build_ctp_packet(topic: str, payload: dict[str, object]) -> bytes:
    """Build one CTP packet exactly like the APK's TCP control messages."""
    topic_bytes = topic.encode("ascii")
    body_bytes = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return b"".join(
        (
            CTP_SIGNATURE,
            struct.pack("<H", len(topic_bytes)),
            topic_bytes,
            struct.pack("<I", len(body_bytes)),
            body_bytes,
        )
    )


def recv_ctp_replies(sock: socket.socket, context: str) -> list[str]:
    """Read all currently available CTP replies and return JSON bodies."""
    replies: list[str] = []
    buffer = bytearray()
    previous_timeout = sock.gettimeout()
    sock.settimeout(0.35)
    try:
        while True:
            try:
                chunk = sock.recv(4096)
            except socket.timeout:
                break

            if not chunk:
                break
            buffer.extend(chunk)

            while True:
                if len(buffer) < 10 or buffer[:4] != CTP_SIGNATURE:
                    break

                topic_len = struct.unpack("<H", buffer[4:6])[0]
                header_len = 6 + topic_len + 4
                if len(buffer) < header_len:
                    break

                body_len = struct.unpack("<I", buffer[6 + topic_len : header_len])[0]
                packet_len = header_len + body_len
                if len(buffer) < packet_len:
                    break

                topic = buffer[6 : 6 + topic_len].decode("ascii", errors="replace")
                body = bytes(buffer[header_len:packet_len]).decode("utf-8", errors="replace")
                replies.append(body)
                log(f"TCP reply after {context}: topic={topic} body={body}")
                del buffer[:packet_len]
    finally:
        sock.settimeout(previous_timeout)

    return replies


def send_ctp(sock: socket.socket, topic: str, params: dict[str, str]) -> list[str]:
    """Send one TCP control command and collect immediate replies."""
    packet = build_ctp_packet(topic, {"op": "PUT", "param": params})
    sock.sendall(packet)
    log(f"Sent CTP {topic} ({len(packet)} bytes): {packet[:64].hex()}")
    return recv_ctp_replies(sock, f"topic={topic}")


def create_udp_control_socket(config: AppConfig, local_ip: str) -> socket.socket:
    """Create the UDP control sender socket."""
    control_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    control_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        control_sock.bind((local_ip, config.device.udp_control_port))
    except OSError as exc:
        log(
            f"UDP control bind on {local_ip}:{config.device.udp_control_port} failed: "
            f"{exc}; falling back to ephemeral sender."
        )
        control_sock.bind(("0.0.0.0", 0))
    log(f"UDP control socket bound on {control_sock.getsockname()}")
    return control_sock


def send_open_rts(control_sock: socket.socket, config: AppConfig, label: str) -> None:
    """Send the UDP openRts packet that wakes the video subsystem."""
    control_sock.sendto(CONTROL_OPEN_RTS, (config.device.drone_ip, config.device.udp_control_port))
    log(
        f"{label} to {config.device.drone_ip}:{config.device.udp_control_port} "
        f"({len(CONTROL_OPEN_RTS)} bytes)"
    )


def send_switch_camera(
    control_sock: socket.socket, 
    tcp_sock: socket.socket,
    config: AppConfig, 
    camera: str
) -> None:
    """Send the UDP and TCP commands to switch between front and rear cameras (PIP)."""
    params = {
        "format": str(config.stream.format),
        "w": str(config.stream.width),
        "h": str(config.stream.height),
        "fps": str(config.stream.fps),
    }

    if camera.lower() == "rear" or camera.lower() == "bottom":
        send_ctp(tcp_sock, "CLOSE_RT_STREAM", {"status": "1"})
        time.sleep(0.1)
        send_ctp(tcp_sock, "OPEN_PULL_RT_STREAM", params)
        packet = CONTROL_REAR_CAM
        label = "Switched to REAR/BOTTOM camera"
    else:
        send_ctp(tcp_sock, "CLOSE_PULL_RT_STREAM", {"status": "1"})
        time.sleep(0.1)
        send_ctp(tcp_sock, "OPEN_RT_STREAM", params)
        packet = CONTROL_FRONT_CAM
        label = "Switched to FRONT camera"
        
    control_sock.sendto(packet, (config.device.drone_ip, config.device.udp_control_port))
    log(f"{label} (TCP+UDP) to {config.device.drone_ip}")


def control_keepalive_loop(stop_event: threading.Event, control_sock: socket.socket, config: AppConfig) -> None:
    """Refresh UDP openRts periodically so the device keeps streaming."""
    while not stop_event.is_set():
        try:
            send_open_rts(control_sock, config, "Idle refresh openRts")
        except OSError as exc:
            log(f"UDP control refresh failed: {exc}")
            return
        stop_event.wait(config.runtime.open_rts_idle_refresh_sec)


def open_tcp_control(config: AppConfig, local_ip: str) -> socket.socket:
    """Open the TCP control socket and negotiate the requested stream settings."""
    last_error: Exception | None = None

    for attempt in range(1, config.runtime.tcp_connect_retries + 1):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(config.runtime.socket_timeout_sec)
        started_at = time.perf_counter()
        try:
            sock.bind((local_ip, 0))
            log(
                f"TCP connect attempt {attempt}/{config.runtime.tcp_connect_retries} to "
                f"{config.device.drone_ip}:{config.device.tcp_control_port}, bind_ip={local_ip}"
            )
            sock.connect((config.device.drone_ip, config.device.tcp_control_port))
            elapsed = time.perf_counter() - started_at
            log(f"TCP control connected in {elapsed:.3f}s from local {sock.getsockname()}")

            params = {
                "format": str(config.stream.format),
                "w": str(config.stream.width),
                "h": str(config.stream.height),
                "fps": str(config.stream.fps),
            }
            send_ctp(sock, TOPIC_VIDEO_PARAM, params)
            time.sleep(0.2)
            send_ctp(sock, TOPIC_OPEN_RT_STREAM, params)
            return sock
        except OSError as exc:
            elapsed = time.perf_counter() - started_at
            last_error = exc
            log(f"TCP connect attempt {attempt} failed after {elapsed:.3f}s: {exc}")
            sock.close()
            if attempt < config.runtime.tcp_connect_retries:
                time.sleep(config.runtime.tcp_connect_retry_delay_sec)

    raise TimeoutError(
        f"Failed to connect TCP control to {config.device.drone_ip}:{config.device.tcp_control_port}: {last_error}"
    )
