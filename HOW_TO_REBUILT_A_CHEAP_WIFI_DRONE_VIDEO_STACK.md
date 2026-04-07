# HF UFO / RXDrone Video Stack: Engineering Case Study

This document describes the reverse engineering and reconstruction of the live video pipeline used by a low-cost **HF UFO / RXDrone-family** Wi-Fi drone. The goal was to build a stable desktop receiver that reproduces the effective behavior of the Android application.

The final result is the Python/OpenCV project in this folder, backed by a verified control-plane implementation and a transport-layer frame reassembly path that matches the behavior of the native Android library.

---

## 1. Executive Summary

### Objective

Build a desktop video receiver for the drone that:

- connects directly over the drone's Wi-Fi network
- reproduces the Android app startup sequence
- receives the live front-camera stream
- decodes frames reliably on a PC
- avoids the corruption and tearing observed in the early desktop prototypes

### Initial False Assumption

The early working assumption was:

- one UDP datagram approximately equals one JPEG frame
- decoding issues are caused by offsets, trailing bytes, or decoder tolerance

That assumption was incorrect.

### Final Root Cause

The Android application does **not** decode raw UDP packet payloads directly. A native layer inside `libjl_player.so` first:

- parses a proprietary 20-byte Jieli transport header
- groups multiple fragments by `frame_index`
- accumulates payload until `received_size == total_frame_size`
- discards or resets incomplete/out-of-order state
- only then delivers a complete JPEG frame to Java

The desktop receiver originally skipped that layer and therefore tried to decode **transport fragments** as if they were **finished images**.

### Final Fix

Replicate the native reassembly logic in Python:

- iterate over all Jieli segments inside each UDP datagram
- parse `payload_size`, `frame_index`, and `total_frame_size`
- assemble fragments into a frame buffer
- decode only when the full frame is complete
- drop stale incomplete buffers

That change eliminated the major artifact patterns seen in the early desktop implementation.

---

## 2. Device And Network Model

The target device is a drone from the HF UFO / RXDrone family. The relevant networking characteristics are:

- the drone exposes its own Wi-Fi access point
- the client connects directly to that access point
- the drone typically lives at `192.168.80.1`
- the client receives an address in `192.168.80.x`
- the live video path is local and does not require cloud services

Typical addressing during capture sessions:

- drone IP: `192.168.80.1`
- client IP: `192.168.80.2` or `192.168.80.3`

This architecture makes a desktop receiver feasible, but only if the desktop implementation reproduces both:

- the control-plane sequence
- the native transport behavior

---

## 3. Scope Of Investigation

The investigation covered five layers:

1. **APK reverse engineering**
   - decompiled Java/Kotlin classes
   - discovery of control and media ports
   - reconstruction of the startup sequence

2. **Network-level observation**
   - Wireshark packet inspection
   - validation of port activity
   - frame and packet size patterns

3. **Runtime instrumentation**
   - Frida hooks on Java callbacks
   - comparison between wire-level payloads and Java-visible frames

4. **Native library analysis**
   - Ghidra inspection of `libjl_player.so`
   - discovery of the receive/assembly path

5. **Python implementation**
   - reconstruction of the full control path
   - reconstruction of the transport reassembly path

---

## 4. Investigation Methodology

### 4.1 APK Reverse Engineering

The first major step was to inspect the APK using JADX and identify the classes responsible for:

- control transport
- stream startup
- player initialization
- frame delivery to the UI

The most relevant classes were:

- `com.Util.UDPClientGPS`
- `com.Util.UDPClientVideo`
- `com.jieli.lib.dv.control.DeviceClient`
- `com.jieli.lib.dv.control.command.TcpClientImpl`
- `com.jieli.lib.dv.control.command.AbstractDeviceSocket`
- `com.xaufohf.rxdrone.HDManualCtrlActivity`
- `com.jieli.lib.dv.control.player.protocol.UDPRTStreamImpl`

These classes established that the Android app uses:

- a UDP wake/control path
- a TCP command path
- a native media receiver below Java

### 4.2 Packet Capture

Wireshark was used to confirm that the drone sends active traffic on:

- `3456` for UDP control
- `3333` for TCP control
- `2224` for front-camera video

This phase also showed repeated packet sizes in the 1400-byte range, which strongly suggested fragmentation.

### 4.3 Frida Instrumentation

Frida hooks were added to the Java callback path to capture what the app receives in `onFrameReceived(...)`.

This was the critical boundary check:

- wire-level UDP data looked fragmented
- Java-side buffers looked frame-sized and coherent

That proved the existence of a missing processing layer between raw transport and Java.

### 4.4 Native Analysis

`libjl_player.so` was loaded into Ghidra to inspect the JNI registration path and the internal UDP receiver logic.

This phase produced the decisive result: the app performs transport-layer reassembly in native code before forwarding frames to Java.

---

## 5. Control Plane Reconstruction

The control plane is a two-stage process.

### 5.1 UDP Wake Packet

The Android app sends the following packet through the `openRts()` path:

```text
CC 5A 01 82 02 36 B7
```

This packet is sent to:

```text
192.168.80.1:3456
```

The packet acts as a low-level stream activation request.

### 5.2 TCP Command Negotiation

The app then opens a TCP connection to:

```text
192.168.80.1:3333
```

Over that connection it sends framed `CTP:` commands, including:

- `VIDEO_PARAM`
- `OPEN_RT_STREAM`

These commands configure and open the actual runtime stream.

### 5.3 Effective Startup Sequence

The verified startup order is:

1. connect to the drone Wi-Fi AP
2. send UDP `openRts()` to `192.168.80.1:3456`
3. connect to TCP `192.168.80.1:3333`
4. send `VIDEO_PARAM`
5. send `OPEN_RT_STREAM`
6. listen for UDP video on `2224`

This behavior is reproduced by the project in this folder.

---

## 6. Why The Early Desktop Receiver Failed

The earliest PC-side receiver produced broken output because it used the wrong transport model.

It effectively did this:

- receive a UDP packet
- try to locate a JPEG start marker
- optionally trim to `FF D9`
- immediately pass the bytes to a desktop decoder

That approach can produce occasional partial success, but it is incompatible with a stream where:

- one frame may span multiple fragments
- one datagram may contain multiple transport segments
- Java only sees frames after native assembly

The result was predictable:

- horizontal tearing
- decoder failures
- incomplete images
- inconsistent frame sizes

The most representative view of that stage is captured here:

![Artifacts overview](./article_assets/artifacts_overview.png)

This image is useful not as proof of a decoder problem, but as proof that the desktop pipeline was consuming the stream at the wrong abstraction level.

---

## 7. The JPEG Padding Theory And Why It Was Not Enough

During the investigation, there was strong evidence that trailing bytes after `FF D9` existed in some buffers. That made the following theory look plausible:

- the stream is mostly correct
- the frame is already complete
- trailing zeros or junk bytes are confusing the decoder

This led to multiple experiments:

- trim to the last `FF D9`
- try offsets `0`, `4`, and `20`
- compare Pillow and OpenCV
- compare decoder behavior on apparently identical data

Those experiments were useful for instrumentation and narrowing the problem space. They did **not** explain the core mismatch between:

- the fragmented data seen at the wire
- the full JPEG frame seen at the Java callback

The decoder comparison below was helpful because it proved that decoder tolerance mattered, but it still did not explain why Java saw a fundamentally different byte object:

![Decoder comparison](./article_assets/decoder_compare_overview.png)

The correct conclusion was:

- decoder behavior affects robustness
- trailing data may exist
- but neither point explains the major corruption pattern by itself

The real missing piece was frame assembly.

---

## 8. Frida Boundary Check: Raw Transport vs Java Frame

The decisive contradiction emerged when PC-side logs showed multiple payload fragments belonging to the same logical frame:

```text
Frame #101 | len=1440 | frame_index=55 | declared_size=8192
Frame #102 | len=1440 | frame_index=55 | declared_size=8192
Frame #103 | len=512  | frame_index=55 | declared_size=8192
```

At the same time, the Java callback showed a complete frame:

```text
[onFrameReceived] type=2 | size=8192 | head=FF D8 FF E0 00 11 4A 46
```

This ruled out the simplistic model completely.

Java was not receiving “one packet with bad padding.”

Java was receiving a **fully assembled frame buffer** that had already passed through a native processing stage.

Once this was established, the next step was unavoidable: inspect the native library.

---

## 9. Native Library Findings (`libjl_player.so`)

### 9.1 JNI Registration Path

Inside `JNI_OnLoad(...)`, the library registers the UDP/TCP runtime components that sit behind the Java player layer.

This was the first clear structural sign that:

- Java owns the UI-level callback surface
- native code owns the transport and receive path

### 9.2 Receiver Buffering

The native receive path allocates into large working buffers, which is already inconsistent with a naïve one-packet-one-frame JPEG model.

### 9.3 `udp_receiver_runnable`

The key function parses metadata from a 20-byte transport header and maintains state across fragments.

Its effective behavior is:

1. validate incoming packet length
2. parse segment metadata
3. detect a new frame via `frame_index`
4. reset receive state when a new frame begins
5. copy segment payload into a larger frame buffer
6. call back into Java only when the buffer is complete

This is the actual missing desktop logic.

---

## 10. The Jieli 20-Byte Segment Header

The final transport model is built around a proprietary 20-byte header that appears before each segment.

| Bytes | Type | Field | Description |
|---|---|---|---|
| `[0]` | `uint8` | `frame_type` | Segment type (`2` is video after masking) |
| `[1]` | `uint8` | flags | Service flags |
| `[2-3]` | `uint16 LE` | `payload_size` | JPEG payload size in this segment |
| `[4-7]` | `uint32 LE` | `frame_index` | Shared frame ID across all fragments of one frame |
| `[8-11]` | `uint32 LE` | `total_frame_size` | Final assembled JPEG size |
| `[12-15]` | `uint32 LE` | timestamp | Device-side timing metadata |
| `[16-19]` | `uint32` | reserved | Reserved / alignment |

### Critical Implication 1

One logical frame may be split across multiple transport segments.

### Critical Implication 2

One UDP datagram may contain multiple Jieli segments back-to-back.

Therefore the receiver must parse a full datagram as a sequence of segments:

```python
offset = 0
while offset + 20 <= len(packet):
    payload_len = ...
    ...
    offset += 20 + payload_len
```

Stopping after the first payload is incorrect.

---

## 11. Final Desktop Implementation Strategy

The correct desktop implementation uses a frame buffer keyed by `frame_index`.

### Required Behavior

- parse all segments in a datagram
- filter to video segments using `(frame_type & 0x7F) == 2`
- allocate a frame buffer when a new `frame_index` is first seen
- append each segment at the current `received_size`
- decode only after `received_size >= total_frame_size`
- drop stale incomplete frame buffers after timeout

### Simplified Core Logic

```python
frame_buffers: dict[int, VideoFrameBuffer] = {}

offset = 0
while offset + 20 <= len(packet):
    payload_len = struct.unpack("<H", packet[offset + 2:offset + 4])[0]
    frame_index = struct.unpack("<I", packet[offset + 4:offset + 8])[0]
    total_size = struct.unpack("<I", packet[offset + 8:offset + 12])[0]
    payload = packet[offset + 20: offset + 20 + payload_len]

    if frame_index not in frame_buffers:
        frame_buffers[frame_index] = VideoFrameBuffer(
            total_size=total_size,
            data=bytearray(total_size),
            received_size=0,
            last_update=time.time(),
        )

    buffer = frame_buffers[frame_index]
    buffer.data[buffer.received_size:buffer.received_size + len(payload)] = payload
    buffer.received_size += len(payload)
    buffer.last_update = time.time()

    if buffer.received_size >= buffer.total_size:
        frame = cv2.imdecode(np.frombuffer(bytes(buffer.data), np.uint8), cv2.IMREAD_COLOR)
        if frame is not None:
            cv2.imshow("Drone Live View", frame)
        del frame_buffers[frame_index]

    offset += 20 + payload_len
```

This implementation is what turned the desktop receiver into a stable engineering solution rather than a packet-level experiment.

---

## 12. Validation And Evidence

The final conclusion is supported by all of the following:

### APK Findings

- discovered UDP wake packet
- discovered TCP control port `3333`
- discovered runtime stream activation flow
- identified `2224` as the relevant front-camera path

### Runtime Instrumentation

- Java receives coherent frame-sized buffers
- Java does not receive the same fragmented payloads seen on the wire

### Native Library Analysis

- native receive path parses metadata below Java
- native layer accumulates payload by `frame_index`
- Java callback is gated by full frame assembly

### Desktop Behavior

- corruption disappears when the Python receiver adopts fragment assembly
- the old one-packet-one-frame model fails

These observations are mutually consistent and support a single explanation: the stream is a proprietary segmented JPEG transport, not a naïve raw MJPEG datagram feed.

---

## 13. Project Deliverable

The engineering outcome of this work is the desktop receiver project in this folder:

- [video_runner.py](./video_runner.py)
- [config.json](./config.json)

Reference output:

- [example.mp4](./example.mp4)

This project is not based on guesswork about JPEG markers alone. It is based on the reconstructed transport and control behavior of the Android stack.

---

## 14. Final Conclusions

The key engineering conclusions are:

1. The drone uses a **multi-stage startup sequence**, not a passive video socket.
2. The control plane consists of:
   - UDP wake traffic on `3456`
   - TCP command traffic on `3333`
3. The front-camera video path uses UDP `2224`.
4. The video transport is **fragmented** and uses a proprietary 20-byte Jieli segment header.
5. The Android app relies on a **native reassembly layer** in `libjl_player.so`.
6. The primary failure of the early desktop receiver was architectural, not purely decoder-related.
7. The correct desktop fix is to reproduce the native fragment-assembly behavior in Python before decoding.

In short:

> The stable desktop receiver was achieved not by making desktop JPEG decoding more tolerant, but by implementing the same transport assumptions the Android native stack already used.

