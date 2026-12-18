# Embedded IMU Collector: design and recovery notes

Date: 2026-12-07
Requirement: `REQ-IMU-045`
Stage: C1/C2/C3/C4 are integrated in PR #38/#39/#40/#41. C4 adds bounded sender queues, reconnect/backoff, batch acknowledgements, a restricted remote lifecycle control channel, receiver integrity diagnostics, and virtual IIO-to-TCP capture. Current main is `760cfb466acc1f37f2d95adad39efbd9d5edf6be`. No TBOX or physical sensor has been accessed by Codex; user-run hardware verification instructions are in `docs/M4_HW_DEPLOYMENT.md`.

## Existing capability fit

| Existing component | Reuse | Limitation for standalone embedded Collector |
|---|---|---|
| `SysfsPollingProvider` | Reuse path mapping, raw-to-physical conversion, requested/effective distinction, independent read clocks and gap semantics. | It accepts explicit absolute paths; it does not discover IIO devices. It is part of the Analyzer Python package and imports NumPy. |
| `IioBufferProvider` / `IioDeviceProvider` | Reuse the established `IioScanLayout`, scale/offset, unit, timestamp, frame bounds and `ProviderBatch` contract on the Ubuntu Analyzer side. | The decoder consumes a caller supplied layout. Device open requires a caller-selected pre-enabled buffer; it does not inspect ownership or safely enable/disable a buffer. The module imports NumPy and is not directly usable as a lightweight standalone runtime. |
| `TcpJsonProvider` / `capture-tcp` | Preserve as the compatibility path for newline-delimited JSON and reuse batch validation, recording, sidecar, reconnect and analysis behavior where the new transport can adapt into the same batch contract. | It has no versioned handshake and no binary frame parser. Replacing its wire format would break existing clients. The new transport must be additive and versioned. |
| `ProviderBatch`, `RecordingAssembler`, streaming capture, CSV/sidecar, GUI and analysis | Keep as the Ubuntu-side data and analysis pipeline; new decoded batches should enter here rather than creating a second recording or analysis system. | The model uses NumPy and is a host application contract, not the embedded deployment ABI. |

Conclusion: the current IIO adapters cannot be imported unchanged as the embedded Collector device layer because they depend on NumPy and the Analyzer object model, and the real IIO provider assumes a pre-enabled caller-selected buffer. Their semantics and tests are reusable. The user selected an independent Python 3.10 standard-library runtime; the Collector package does not import the Analyzer package.

## Target toolchain gate

The user supplied these TBOX facts: aarch64, Linux 5.15.170, QTI Linux robotics platform, Python 3.10.15, glibc 2.35, no GCC/G++/Clang, ldd, or readelf. These select the Python 3.10 standard-library implementation and pure-Python zipapp/source deployment. They are user-reported environment facts, not an independently executed probe or proof of IIO device access. Cloud host facts (x86_64, Python 3.12.14, glibc 2.41) are not target compatibility evidence.

The runtime imports only Python standard-library modules and targets Python >=3.10. It needs no pip, compiler, NumPy/SciPy, GUI, or Analyzer package on TBOX. A `.pyz` can be built on the development host and run by the target's Python interpreter. The user-provided Python/glibc versions do not prove that the target filesystem permits running the bundle or accessing selected IIO attributes; manual validation remains outstanding. The supplied environment information does not authorize or establish sensor access. C1 only reads the explicitly selected sysfs raw/scale/offset attributes; it never enables or modifies buffers or sensor settings.

## Proposed component boundaries

1. **Discovery and diagnostics (C1):** enumerate `/sys/bus/iio/devices` entries by directory/symlink, read `name`, channel attributes, `scan_elements`, scale/offset, sampling frequency and access permissions. Return candidates with evidence and ambiguity; do not select a primary by device number. If multiple candidates match ACC/GYRO/TEMP, require an explicit stable match rule or fail ambiguous. Keep all discovery reads read-only.
2. **Sysfs polling (C1):** implement a bounded, low-rate validation provider that records raw values, converted values, units, read start/end/duration, independent host monotonic observation timestamps and read failures. Never call those observation times sensor conversion timestamps. No sample repair or hard-coded device paths.
3. **IIO buffer streaming (C2):** parse scan `_index`, `_type`, enable state, endianness, sign, real/storage bits and shift; compute aligned offsets and frame size from observed metadata, then validate against bounded limits. Preserve scan timestamps, sensor-local sequence counters and malformed-frame gaps. A single IIO scan timestamp is shared by channels in that frame; separate streams retain separate clock IDs/timestamps, and the software never infers equal ACC/GYRO rates from them. Before opening/starting, inspect buffer state and occupancy indicators; if state is disabled, ownership is unknown, or safe exclusivity cannot be established, refuse capture. Generic IIO sysfs exposes the enable bit but not process ownership, so the generic inspector can never authorize a real buffer open. Do not assume ACC/GYRO/mirror buffers are independent. This batch only exercises temporary virtual IIO streams; no hardware buffer is opened or changed.
4. **Versioned stream transport (C3):** additive protocol, separate from legacy JSON-lines `capture-tcp`. The implemented v1 uses a fixed network-byte-order header with magic, protocol version, message type, flags, payload length, frame sequence and CRC32. Control payloads are bounded UTF-8 JSON. Sample payloads retain per-sensor records (sensor ID, sensor-local sample sequence, signed source timestamp in declared clock units, raw words, and physical values); ACC/GYRO/TEMP are not co-timestamped or padded to the same rate. Handshake exchanges protocol/device/source declarations and requested/effective settings. The server negotiates transport/sample limits but cannot cause a sysfs write. Device identity/source declarations remain unverified; fake sources are `simulated`, otherwise default `unspecified`.
5. **Ubuntu receiver (C3):** the framed-protocol adapter validates length/version/CRC/session and sequence, emits existing `ProviderBatch` values with independent clock IDs and `ProviderGap`s, then reuses recording, capture log, CSV/sidecar, live stream and GUI event-analysis paths. `capture-collector` and the GUI listener coexist with legacy JSON-lines `capture-tcp`.
6. **Recovery and operations (C4, PR #41):** sender memory is limited by both batch count and encoded bytes; overflow drops whole batches and records dropped samples/gaps. Capped exponential backoff with jitter retries until the configured attempt limit (0 means retry without a count limit). The optional negotiated batch ACK is sent only after the host capture writer flushes CSV, raw capture log and temperature spool; reconnect does not promise durable retransmission across Collector process restart. Receiver counters for frames, duplicates, discontinuities, sample gaps, invalid frames and timestamps are saved in the CSV sidecar; Collector status reports queue depth, dropped/abandoned samples, bytes and connection state. TCP control is an optional capability restricted to `start`, `stop`, `status`, and `device_info`; it cannot write hardware settings. Logs do not include credentials.

### Loss and gap categories

| Evidence | Meaning | What the software can report |
| --- | --- | --- |
| IIO sample sequence/gap record | A device/provider declared a missing scan or sample | Sensor/provider gap, when the selected driver exposes enough sequence information |
| Sysfs raw read failure | The Collector failed to read one channel at the observation time | Collector read error; this is not proof that the sensor itself dropped a conversion |
| Sender queue overflow | Collector rejected a complete encoded batch at its configured bound | Dropped batch/bytes/samples/gaps in the local status snapshot; later sample sequence gaps remain visible to the receiver |
| Reconnect retry or abandoned queue | Network send/ACK did not complete before stop/retry policy | Disconnect/retry counters and abandoned unsent batch/sample counts; no samples are fabricated |
| Analyzer capture/write failure | Host could not append or flush the received batch | No batch ACK; host writes an interrupted sidecar when possible, and the Collector records the undelivered batch |
| Receiver sequence/timestamp diagnostic | A frame/sample repeated, skipped, or moved backward | Duplicate/missing/invalid/non-monotonic counters plus explicit capture-log gaps |

Sysfs sequential polling cannot independently determine hardware FIFO loss, and separate ACC/GYRO channels are not synchronized by the Collector. A `missing_samples` counter is reported only when sequence evidence exists; unavailable evidence is not inferred from host receive time.

The implemented wire contract is normative in [`EMBEDDED_COLLECTOR_TCP_V1.md`](EMBEDDED_COLLECTOR_TCP_V1.md), with a shared parser in `src/imu_wire/protocol.py` and protocol/socket tests. CRC32 detects accidental corruption only; the protocol does not authenticate or encrypt peers.

## C1–C4 delivery plan

| Batch | Scope | Software evidence required before completion |
|---|---|---|
| C1 | Standalone framework, capability-based discovery/inspect, read-only sysfs validation | temporary sysfs tree fixtures; duplicate/ambiguous devices; unreadable and absent attrs; no fixed device index; raw conversion and independent host-read clocks; CLI help/errors. Select and compile against the target ABI only after the probe result is reviewed. |
| C2 | IIO scan metadata parser and bounded read-only byte-stream adapter | Python 3.10.15 and 3.11 fixtures cover endian/sign/storage bits/shift/alignment/timestamp, separate clocks/timelines, malformed and partial frames, unknown/disabled/conflicting ownership refusal, bounded reads and stream cleanup. These tests do not validate real scan metadata, physical rates or hardware occupancy. Generic ownership remains unknown and fails closed. |
| C3 | versioned TCP client/server adapter and Analyzer integration | simulated collector and local server; handshake/version mismatch; length/CRC/truncation/duplicate/gap; independent ACC/GYRO clocks; legacy JSON-lines regression; CSV/sidecar and GUI event path. Reconnect is deferred to C4. |
| C4 | diagnostics, bounded queues, reconnect/status and deployment handbooks | overflow/backoff/secret-redaction tests; long-run resource release; ARM64 build/install/uninstall reproduction on target-compatible toolchain; manual TBOX steps, explicitly separate from software test claims. |

## C1 runtime and deployment

The standalone source is under `collector/imu_collector/`; it uses Python 3.10 standard-library modules only. It exposes `version`, `discover`, `inspect`, `capture`, `stream`, `status`, and `diagnostics`. Built zipapps embed the source Git commit in version and capture metadata. Discovery reports current IIO selectors and attributes but never selects by device number. Sysfs polling `capture` requires explicit absolute paths copied from `inspect`, refuses a device whose name or resolved path contains `mirror`, reads raw values plus scale/offset, and never writes sysfs. Missing sensor timestamps remain null. Frequency statistics describe host-side observation intervals only; sysfs raw polling cannot prove that every hardware conversion was observed or establish ACC/GYRO synchronization. Capture is bounded to 10,000 samples per sensor by default and 50,000 maximum per sensor; the sequence is host poll-attempt order, not a hardware FIFO sequence. JSON/CSV is first written to a unique same-directory temporary file and atomically published without overwriting; the sidecar is published last and is the completion marker. On Linux publication uses `renameat2(RENAME_NOREPLACE)` and does not depend on hard links, so OverlayFS configurations that forbid hard links can still safely publish records. Treat a data file without its sidecar as incomplete. `diagnostics` prints software/build identity, observed device/configuration snapshot, source, host polling statistics, gaps/warnings, and the data SHA-256.

Build on a host with Python 3.10 or later:

```sh
python3 scripts/build_imu_collector.py --output dist/imu-collector.pyz
python3.10 dist/imu-collector.pyz --help
```

Copy `dist/imu-collector.pyz` and the appropriate JSON example to TBOX. The zipapp uses only the Python standard library and does not require pip, compiler, or Analyzer installation. First run only `version`, `discover`, and `inspect`; do not assume device selectors from another system. The read-only local capture example remains:

```sh
python3.10 imu-collector.pyz discover --json
python3.10 imu-collector.pyz inspect --device <selector>
python3.10 imu-collector.pyz capture --config imu-collector.json
python3.10 imu-collector.pyz diagnostics capture.json
sha256sum capture.json capture.json.metadata.json
```

Do not configure mirror paths, change sensor settings, touch any buffer control, or stop a HAL service. Capture outputs are atomically published without overwrite; sidecars classify unverified input as `unspecified`, preserve configuration readback, and include the data SHA-256. For LAN streaming, copy `docs/imu-collector.stream.example.json`, replace only primary sysfs paths verified by `inspect`, configure Ubuntu's reachable address and a device label, then start `imu-analyzer capture-collector` on Ubuntu before running:

```sh
python3.10 imu-collector.pyz stream --config imu-collector.stream.json
python3.10 imu-collector.pyz status --file imu-collector-status.json
```

The stream CLI performs sequential read-only sysfs polling and declares host `CLOCK_MONOTONIC` observation timestamps. `capture-iio-buffer` is the separate C5 physical-buffer path; do not use its execute mode on a real device until a specific operator authorization approves the exact plan. Virtual IIO-to-TCP composition is covered in software tests. The transport uses a trusted isolated LAN or a separately protected tunnel; TCP v1 does not authenticate or encrypt peers. Stop the foreground Collector with Ctrl+C for a clean drain/END attempt; status records batches abandoned at shutdown. No init service is installed. Uninstall by removing the copied zipapp, config, status and output files. Use `source_kind: simulated` only with virtual fixtures.

## C5 IIO Buffer continuous capture

The C5 command reuses the C2 scan decoder, C4 bounded sender and the OverlayFS-safe streaming CSV/sidecar publisher. It keeps ACC and GYRO timestamps, clock IDs, raw values, physical units, gap records, per-sensor sequence and timestamp interval statistics separate. No host timestamp substitutes for a sensor timestamp. ODR, scale and offset are read only. The output bound, duration, sample cap, scan layout, current/effective rate, available rates, device identity, HAL state, open file descriptors and exact proposed sysfs writes appear in the read-only plan. The per-sensor sample cap is enforced inside each decoded batch; over-cap frames are omitted from sample output and identified with `capture_sample_limit` gaps in both CSV and TCP batches. When one IIO node reports different per-sensor rate-attribute pairs for multiple selected sensor roles, C5 refuses the ambiguous lifecycle plan instead of pairing one role's current rate with another role's available-rate list.

Copy `docs/imu-collector.iio-buffer.example.json` and replace the two paths with exact primary paths found by `discover`/`inspect`. Config JSON must contain English keys and string values only. The optional `tcp_host`, `tcp_port`, and `device_id` must be set together to use the existing TCP v1 receiver.

First create and review a read-only plan on the TBOX:

```sh
python3.10 ./imu-collector.pyz plan-iio-buffer --config ./imu-collector.iio-buffer.json
```

Planning only reads sysfs metadata, HAL state for `sensor_hal_daemon` (Android init or the fixed systemd unit with PID/cgroup verification), `/proc` file descriptor ownership, and output-directory capacity. It does not stop the HAL, open `/dev/iio:*`, write sysfs, or start a buffer. Unknown identity, ownership, HAL state, timestamp clock, rate, scan layout, disabled-buffer precondition, or filesystem preflight fails closed. The optional `hal_timeout_s` config sets the HAL timeout, default 8 seconds.

The distinct `capture-iio-buffer --execute --confirm-plan-sha256 <digest>` entry point can stop only `sensor_hal_daemon` when it was active, configure the selected scan enables/length/watermark, enable the buffer last, read each IIO device independently, record/send bounded batches, close owned file descriptors, disable owned buffers, restore the prior attributes and restore the HAL only if it was active at start. It never writes sampling frequency, scale, offset, driver, device tree, or another service. Recovery failures are returned as errors and the HAL remains stopped if an owned buffer cannot be restored safely. An originally inactive HAL is not started.

For an armed C5 command, SIGTERM requests a graceful stop. Setup stops at the next checkpoint, and the poll loop stops accepting samples. The existing cleanup path handles readers, TCP, IIO/HAL, then CSV and sidecar publication. Successful interrupted cleanup records `capture_status=partial_interrupted` and `stop_reason=SIGTERM`, with CLI exit status 143. Capture or recovery errors record `partial_failed`. The existing journal and `lifecycle_recovery_errors` remain available.

C5 writes scan channels, buffer length, then watermark across the selected devices. It verifies all devices before enabling any buffer. An uncertain reader close leaves that device isolated, while other devices can be restored independently. HAL restart requires confirmed reader closure, matching device identity, buffer disable, and original settings. Recovery failures remain available on repeated restore calls. SIGKILL and power loss still require operator recovery.

The current software-only C5 task does not authorize running that execution path on a real TBOX. Before any physical run, provide the printed exact plan and obtain separate authorization for the listed sysfs writes and temporary HAL stop/restore. Do not proceed on an enabled/unknown buffer or if another process has the device open. `/proc` ownership checks cannot eliminate a race with a process that opens the device immediately after the check. An uncatchable process kill or power loss can interrupt restoration; retain the terminal/journal evidence and perform operator recovery before using the device again. No hardware buffer test has been performed as part of software development.

Development-host evidence: C1 in `quality/evidence/m4-embedded-collector-c1.md`, C2 in `quality/evidence/m4-embedded-collector-c2-simulated.md`, C3 in `quality/evidence/m4-embedded-collector-c3-validation.md`, and C4 in `quality/evidence/m4-embedded-collector-c4-validation.md`; these stages are integrated in PR #38/#39/#40/#41. All fixtures are simulated; none of the software evidence establishes TBOX Python/runtime behavior, real IIO ownership or layout, sensor sample quality, real signal detection, or physical-device acceptance.

## Hardware and acceptance boundary

The user's 2026-12-07 M4-HW message authorizes the local operator to perform bounded, read-only primary sysfs discovery/inspection/capture and isolated-LAN streaming, using `docs/M4_HW_DEPLOYMENT.md`. It does not authorize buffer activation/opening, mirror raw access, sysfs writes, service/driver changes, or vehicle experiments. Codex itself still has no TBOX access. Historical device numbers/rates are not defaults and must not enter code as constants. Real M4 hardware acceptance remains open until operator-run output is reviewed. M5/M6 remain unopened.

## Current recovery (2026-12-07)

- Current main is `760cfb466acc1f37f2d95adad39efbd9d5edf6be`; PRs #38, #39, #40, and #41 integrate C1–C4. PR #41 head `46b5708e882a2b5950419e73bb2535b89eac6593` passed Actions run `47768948555` for Python 3.11/3.12 and has an independent no-blocker review tied to that exact head.
- MAEF 0.2.3 revision81 `progress check` was VALID before merge. `progress recover --summary` on current main still returns historical `NEEDS_REVALIDATION`/exit 1 with a stale C4 push/review next action; that historical output is not current PR state. Preserve the history; the PR merge is independently confirmed on GitHub.
- `REQ-IMU-045` remains APPROVED. This workspace has not accessed TBOX, physical IIO, Sensor HAL, or real signals. Operator deployment steps are in `docs/M4_HW_DEPLOYMENT.md`; no hardware acceptance claim is made until their terminal output is reviewed.
- Capture uses sysfs polling. It cannot establish physical ODR, hardware loss/duplicates, or ACC/GYRO synchronization; no physical IIO buffer is opened. TCP v1 is unauthenticated/unencrypted. M5/M6 remain unopened.

## Historical C3 recovery snapshot (superseded 2026-12-07)

- Current main base at C3 start: `6ac66e20508bc2e4b3110bbbcf915c20b3b050f5` (PR #39 squash merge). C1 and C2 are integrated.
- PR #37: OPEN at last live check, head `109a4e14a80c1ff6afcf70ddefd6d67786f6809e`; its status is independent from this branch. CI run `47621514840`, Python 3.11/3.12 SUCCESS. GitHub formal reviews were empty in the preceding task.
- PR #38 was merged as `cbd71fe4c8db9ca326659388cbfa5186a3157da0`; its exact final-head CI and review evidence is preserved in `HANDOVER.md` and `quality/evidence/m4-embedded-collector-c1-reviewfix.md`.
- PR #39 final code head `7dc64b1176e19cd6ac453502d8e44fa32876dfb7` passed Actions run `47750754578` on Python 3.11 and 3.12 and merged as main `6ac66e20508bc2e4b3110bbbcf915c20b3b050f5`. The earlier libEGL failure and repair history remain in the linked C2 evidence; it is not a current failure.
- C3 implementation commit is `0193ee4f05f9c6b5fb323b4234469088a64cfbb9` on `feat/m4-embedded-collector-c3`, based on the C2 merge. Its local test and Python 3.10 zipapp evidence is in `quality/evidence/m4-embedded-collector-c3-validation.md`; check GitHub live for PR/head CI/review/integration rather than treating this local evidence as remote acceptance.
- C1/C2/C3/C4 software tests do not establish TBOX Python execution, device identity, driver scan layout, buffer ownership, physical sample rate, or real signal quality. Generic ownership inspection fails closed. All socket/IIO fixtures are simulated; no target or real hardware has been accessed. C4 PR/CI/independent review/integration remain pending.
