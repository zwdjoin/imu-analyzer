# Embedded Collector TCP protocol v1

Status: versioned software contract with the backward-compatible C4 capability extension. It has been exercised with local simulated sockets; it has not been exercised on TBOX or a physical IIO device.

The Collector opens an outbound TCP connection to IMU Analyzer. Protocol v1 retains its original C3 handshake and sample frames. Optional ACK and lifecycle-control messages are negotiated using a reserved capability list in `HELLO.device_metadata`; a peer that does not request capabilities receives the original `WELCOME` field set. The Analyzer cannot change ODR, range, scan elements, or any other hardware setting. Reconnection creates a new transport session; batches already accepted by the host writer are ACKed, and a batch without ACK may be retried. This is bounded best-effort delivery, not durable retransmission across Collector process restart.

## Frame header

All integers use network byte order. The fixed 24-byte header is Python `struct` format `!4sBBHIQI`:

| Offset | Size | Field | v1 rule |
| --- | ---: | --- | --- |
| 0 | 4 | Magic | ASCII `IMUC` |
| 4 | 1 | Protocol version | `1` |
| 5 | 1 | Message type | See table below |
| 6 | 2 | Flags | `0`; other values are rejected |
| 8 | 4 | Payload length | Unsigned bytes; maximum 1,048,576 |
| 12 | 8 | Frame sequence | Unsigned 64-bit |
| 20 | 4 | CRC32 | IEEE CRC32 of payload bytes only |

TCP reads may split or combine frames. Receivers read exactly the declared length, reject partial EOF, unsupported versions/flags, invalid CRC and extra payload bytes. Control JSON is UTF-8, finite, duplicate-key-free and at most 65,536 bytes. Binary sample bodies are schema version 1 and are bounded by the frame and per-stream sample limits.

## Message order and control payloads

| Direction | Type | Sequence | Payload |
| --- | --- | ---: | --- |
| Collector → Analyzer | `HELLO` (1) | 0 | JSON device/source/stream/config declaration |
| Analyzer → Collector | `WELCOME` (2) | 0 | JSON protocol version, accepted stream IDs, max samples per stream, and `configuration_disposition: reported_only_no_hardware_write` |
| Analyzer → Collector | `ERROR` (4) | 0 | Generic JSON rejection; does not echo untrusted input |
| Collector → Analyzer | `SAMPLES` (3) | 0, 1, … | Binary sample/gap records |
| Collector → Analyzer | `END` (5) | Next frame sequence | JSON stop reason |
| Analyzer → Collector | `ACK` (6) | Accepted `SAMPLES` sequence | JSON `{"status":"accepted"}` after host writer flush |
| Analyzer → Collector | `COMMAND` (7) | Monotonic command sequence | JSON `command_id` and one allowed `action` |
| Collector → Analyzer | `COMMAND_RESULT` (8) | Same command sequence | JSON command result |

`HELLO` has exactly these fields: `protocol_version`, `device_id`, `software_version`, `source_kind`, `source_declaration`, `source_verification_basis`, `streams`, `requested_configuration`, `effective_configuration`, `device_metadata`. `source_kind` is `simulated`, `measured`, or `unspecified`. A measured claim needs a declaration and verification basis, but the receiver records `collector_peer_authenticated=false`: the values are peer declarations, not authenticated facts. Software fixtures must use `simulated`.

Each stream entry has exactly `id`, `sensor`, `axes`, `unit`, `clock_id`, `timestamp_unit`, `timestamp_kind`, `raw_signed_mask`. Timestamp unit is integer nanoseconds (`ns`); `timestamp_kind` is `sensor` or `host_observation` and names what the clock value actually measures. Supported sensor/axes are `acceleration:[x,y,z]`, `angular_velocity:[x,y,z]`, and `temperature:[value]` (unit `degC`). Every stream has its own source clock and sample sequence; the receiver does not align, interpolate, or replace these timestamps with arrival time.

Configuration entries have exactly `name`, `value`, `unit`, `status`, where status is `observed`, `simulated`, or `unknown`. Unknown effective values must be null. Requested and effective settings are kept separately. The Analyzer's WELCOME only negotiates transport framing and sample count; it performs no hardware configuration writes. An optional `collector_capabilities` array is returned only when the Collector advertises `_collector_protocol_capabilities` in HELLO metadata. Supported values are `batch_ack_v1` and `remote_control_v1`; peers with no requested capabilities receive the original C3 WELCOME fields.

For `batch_ack_v1`, the receiver ACKs a frame only after `capture_stream` decodes it, appends it to the capture writer, flushes CSV/raw JSONL/temperature spool, and completes the configured batch callback. A disconnect before ACK can cause retransmission; the receiver uses stream-local sample sequences to diagnose and ignore already-seen samples. This is not an exactly-once or durable spool guarantee. The Collector's bounded queue reports dropped/abandoned batch, byte, sample, and gap counts; sequence discontinuities and capture gaps remain explicit.

For `remote_control_v1`, only `start`, `stop`, `status`, and `device_info` actions are accepted. No configuration-write action exists. The Analyzer receiver API sends these commands over the existing session. Commands share the unauthenticated transport channel and need the same network restrictions as sample frames.

## Binary sample payload

The body starts with `!BBH`: body schema (`1`), number of stream blocks, number of gap records. Each block starts with `!BBH`: stream ID, axis count, sample count (1–256). A block contains 1–256 records for one declared stream.

Each record starts with `!QqB7x`: stream-local sample sequence, signed source timestamp in nanoseconds, per-axis physical-value validity mask, and seven reserved zero padding bytes. For every axis in the declared order, `!Qd` carries the exact 64-bit raw word and a float64 physical value. Raw interpretation uses the stream's corresponding bit in `raw_signed_mask`; an invalid physical value has its mask bit clear and its float slot is ignored. Raw words are never reconstructed from converted values.

Each gap record is `!BBHQqH` followed by 1–256 UTF-8 reason bytes: stream ID (`0` means transport-wide), flags (bit 0 means timestamp is present), reserved zero, sensor-local sequence, signed timestamp nanoseconds (ignored when flag is clear), reason length, reason. A frame may contain up to 256 gaps. Sample sequence discontinuities, frame discontinuities and non-monotonic timestamps are kept as gaps or rejected; missing samples are never fabricated.

## Limits and trust boundary

TCP v1 has no encryption or peer authentication. Use only on a trusted, isolated LAN or a separately protected tunnel. The Analyzer binds only to the address the operator selects (the CLI/UI default is convenient for LAN use); firewall and network isolation are operator responsibilities. Device metadata and configuration reject credential-like field names and are size bounded; credentials are not protocol fields. CRC detects accidental corruption and is not authentication.

One Analyzer capture accepts one Collector identity at a time and can accept a reconnecting session from that same identity/configuration. Frames, queues, control JSON and backoff are bounded. There is no authentication, encryption, multi-client arbitration, durable offline spool, or exactly-once delivery. Receiver diagnostics are saved in capture sidecar metadata; sender status includes connection, reconnect, queue, drop and abandonment counters.

## Current software commands

On the Ubuntu Analyzer host, start a bounded capture before the Collector:

```sh
imu-analyzer capture-collector collector-capture.csv --listen-host 0.0.0.0 --port 9101 --duration 60
```

The GUI has a **Listen for Collector** action with the same unauthenticated trusted-LAN boundary. On the embedded device, `imu-collector stream --config imu-collector.json` uses read-only sysfs polling and host-observation timestamps. The generic CLI does not open physical IIO buffers because buffer ownership cannot be established safely in a generic environment; virtual IIO-to-TCP flow is tested in software. Use only simulated fixtures for software validation. TCP v1 does not authenticate or encrypt peers; keep the listener on an isolated trusted LAN or protected tunnel.
