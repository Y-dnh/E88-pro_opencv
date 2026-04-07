"""Application entrypoint for the modular HF UFO / RXDrone runner."""

from __future__ import annotations

from pathlib import Path

from drone_runner.config import load_config, resolve_local_ip
from drone_runner.logging_utils import log
from drone_runner.models import SessionContext
from drone_runner.session import VideoSessionRunner
from drone_runner.viewer import get_screen_resolution


def main() -> None:
    """Load config, resolve runtime context, and start the video session."""
    project_dir = Path(__file__).resolve().parent
    config = load_config(project_dir / "config.json")
    local_ip = resolve_local_ip(config)
    screen_width, screen_height = get_screen_resolution()

    log(f"Effective local IP: {local_ip}")
    runner = VideoSessionRunner(
        SessionContext(
            config=config,
            local_ip=local_ip,
            screen_width=screen_width,
            screen_height=screen_height,
        )
    )
    runner.run()


if __name__ == "__main__":
    main()
