# E88 Pro OpenCV Python

This project is a standalone Python receiver for the HF UFO / RXDrone family of low-cost Wi-Fi drones. It reproduces the working control-plane and video transport behavior that was reverse engineered from the Android application and the native `libjl_player.so` library.

## What This Drone Does

The drone exposes its own Wi-Fi access point. Once a client joins that network, the application talks directly to the device at a fixed LAN address and starts the live stream using a mixed control/data transport:

- UDP wakeup on port `3456`
- TCP control on port `3333`
- UDP video on port `2224`

The important detail is that the device does not send one display-ready JPEG per UDP packet. Instead, it sends a custom fragmented JPEG stream. The Android app relies on native code to reassemble those fragments before decoding and displaying frames.

This project implements the same transport idea in Python.

## Architecture Overview

The runtime flow is:

1. Connect to the drone Wi-Fi network.
2. Send UDP `openRts` wakeup packets to the drone.
3. Open a TCP control session and send CTP commands.
4. Listen for UDP video packets.
5. Parse Jieli transport segments inside each UDP datagram.
6. Reassemble all fragments that share the same `frame_index`.
7. Decode the completed JPEG with OpenCV.
8. Display the live preview.

## Jieli Packet Structure

Each transport segment starts with a 20-byte header:

| Bytes | Field | Description |
| --- | --- | --- |
| `[0]` | `frame_type` | Logical data type, where `2` is video |
| `[1]` | flags | Service flags |
| `[2-3]` | `payload_size` | Payload size for this fragment, little-endian |
| `[4-7]` | `frame_index` | Logical frame identifier, little-endian |
| `[8-11]` | `total_frame_size` | Completed JPEG size, little-endian |
| `[12-15]` | timestamp | Device-side timestamp |
| `[16-19]` | reserved | Reserved bytes |

One UDP packet may contain multiple Jieli segments back to back. The receiver must iterate through all of them.

## Project Structure

- `video_runner.py`
  Main entrypoint.
- `config.json`
  Runtime configuration.
- `TECHNICAL_OVERVIEW.md`
  Focused protocol and reverse-engineering summary.
- `example.mp4`
  Reference video artifact for expected output style.
- `drone_runner/`
  - `config.py`
  - `models.py`
  - `logging_utils.py`
  - `control.py`
  - `transport.py`
  - `decoder.py`
  - `viewer.py`
  - `session.py`

## Configuration

All runtime settings live in `config.json`.

### `device`

- `drone_ip`
- `udp_control_port`
- `tcp_control_port`
- `udp_video_port`

### `network`

- `local_ip`
- `local_ip_mode`

`local_ip_mode` supports:

- `manual`
  Use `local_ip` exactly as provided.
- `auto`
  Ignore `local_ip` and discover the route-selected local IP automatically.
- `auto_with_override`
  Use `local_ip` if present, otherwise auto-detect.

### `stream`

- `format`
- `width`
- `height`
- `fps`

### `runtime`

- socket timeouts
- TCP retry settings
- UDP wakeup burst timing
- stale buffer timeout

### `viewer`

- window title
- fullscreen mode
- clockwise 90-degree rotation
- FPS overlay

## How To Run

1. Connect your machine to the drone Wi-Fi network.
2. Adjust `config.json` if needed.
3. Start the receiver:

```bash
python video_runner.py
```

The app will:

- resolve the local IP
- send the UDP wakeup bursts
- open the TCP control session
- request the stream
- receive and reassemble JPEG frames
- open the live preview window

## How To Stop

Press `q` while the preview window is focused.

The session will close sockets, stop the keepalive loop, and destroy OpenCV windows cleanly.

## `example.mp4`

`example.mp4` is included as a reference artifact for the expected video output style and general stream result after correct fragment reassembly.

Direct file link:

- [example.mp4](/D:/middle/drone/E88_pro_opencv_python/example.mp4)

What this example is meant to show:

- the expected live-view orientation after the configured rotation path
- the visual quality of the stream after proper Jieli fragment reassembly
- the kind of output this project should produce when the drone session is working correctly

Suggested usage:

- open the file before running the live receiver if you want a quick visual reference
- compare the current live preview against this file when debugging transport or viewer issues

## Notes

- This project intentionally uses the final Jieli fragment reassembly model.
- It does not rely on the older one-packet-one-frame JPEG extraction experiments.
- OpenCV is used both for JPEG decode and for preview rendering.
