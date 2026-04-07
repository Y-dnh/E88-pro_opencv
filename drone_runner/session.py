"""End-to-end session orchestration."""

from __future__ import annotations

import select
import socket
import threading
import time

from .control import control_keepalive_loop, create_udp_control_socket, open_tcp_control, send_open_rts, send_switch_camera
from .decoder import decode_jpeg_frame
from .logging_utils import log
from .models import SessionContext, SessionStats, VideoFrameBuffer
from .transport import append_segment, drop_stale_buffers, iter_jieli_segments
from .viewer import FrameViewer


class VideoSessionRunner:
    """Coordinate startup, transport assembly, decode, and preview."""

    def __init__(self, context: SessionContext) -> None:
        self._context = context
        self._stop_event = threading.Event()
        self._frame_buffers: dict[int, VideoFrameBuffer] = {}
        self._stats = SessionStats()
        self._viewer = FrameViewer(context.config.viewer, (context.screen_width, context.screen_height))

    def run(self) -> None:
        """Run the full streaming session."""
        config = self._context.config
        control_sock = create_udp_control_socket(config, self._context.local_ip)

        try:
            for burst_index in range(config.runtime.open_rts_startup_burst_count):
                send_open_rts(
                    control_sock,
                    config,
                    f"Startup openRts {burst_index + 1}/{config.runtime.open_rts_startup_burst_count}",
                )
                time.sleep(config.runtime.open_rts_startup_burst_delay_sec)

            keepalive_thread = threading.Thread(
                target=control_keepalive_loop,
                args=(self._stop_event, control_sock, config),
                daemon=True,
            )
            keepalive_thread.start()

            tcp_sock = open_tcp_control(config, self._context.local_ip)
            try:
                log(
                    f"Waiting for UDP video on {self._context.local_ip}:{config.device.udp_video_port}. "
                    f"Requested format={config.stream.format}, w={config.stream.width}, "
                    f"h={config.stream.height}, fps={config.stream.fps}. Press 'q' to quit."
                )
                self._receive_video(control_sock, tcp_sock)
            finally:
                tcp_sock.close()
        except KeyboardInterrupt:
            log("Interrupted by user.")
        finally:
            self._stop_event.set()
            control_sock.close()

    def _receive_video(self, control_sock: socket.socket, tcp_sock: socket.socket) -> None:
        """Receive UDP video packets and assemble Jieli frames."""
        config = self._context.config
        
        video_sock_front = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        video_sock_front.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        video_sock_front.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
        video_sock_front.setblocking(False)
        video_sock_front.bind(("0.0.0.0", config.device.udp_video_port))

        video_sock_rear = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        video_sock_rear.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        video_sock_rear.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
        video_sock_rear.setblocking(False)
        video_sock_rear.bind(("0.0.0.0", config.device.udp_video_port + 1))
        
        sockets = [video_sock_front, video_sock_rear]

        log(
            f"Video listeners bound on {config.device.udp_video_port} (Front) and "
            f"{config.device.udp_video_port + 1} (Rear) "
            f"(resolved local_ip={self._context.local_ip})"
        )

        last_idle_log_at = 0.0
        self._viewer.open()

        try:
            while not self._stop_event.is_set():
                ready, _, _ = select.select(sockets, [], [], config.runtime.video_select_timeout_sec)
                if not ready:
                    now = time.time()
                    if now - last_idle_log_at >= 5.0:
                        log(f"No packets on UDP video ports {config.device.udp_video_port}/{config.device.udp_video_port + 1}.")
                        last_idle_log_at = now
                    continue

                for sock in ready:
                    packet, _addr = sock.recvfrom(65535)
                    for segment in iter_jieli_segments(packet):
                        # The native receiver masks the high bit when classifying the
                        # segment payload family, so treat type 0x82 as video too.
                        if (segment.frame_type & 0x7F) != 2:
                            continue

                        completed_jpeg = append_segment(self._frame_buffers, segment)
                        if completed_jpeg is None:
                            continue

                        decode_result = decode_jpeg_frame(
                            completed_jpeg,
                            rotate_90_clockwise=config.viewer.rotate_90_clockwise,
                        )

                        if decode_result.frame_bgr is not None:
                            self._stats.frames_ok += 1
                            self._viewer.show(decode_result.frame_bgr)
                            if self._stats.frames_ok % 30 == 0:
                                log(
                                    f"Assembled Frame {segment.frame_index}: "
                                    f"{segment.total_frame_size} bytes | OK={self._stats.frames_ok}"
                                )
                        else:
                            self._stats.frames_bad += 1
                            log(
                                f"Failed to decode assembled Frame {segment.frame_index} "
                                f"({segment.total_frame_size} bytes): {decode_result.error}"
                            )

                drop_stale_buffers(self._frame_buffers, config.runtime.stale_frame_timeout_sec)
                
                key = self._viewer.get_key()
                if key == "q":
                    self._stop_event.set()
                    return
                elif key == "f":
                    send_switch_camera(control_sock, tcp_sock, config, "front")
                elif key == "r":
                    send_switch_camera(control_sock, tcp_sock, config, "rear")
        finally:
            video_sock_front.close()
            video_sock_rear.close()
            self._viewer.close()
            log(f"Summary: ok={self._stats.frames_ok}, bad={self._stats.frames_bad}")
