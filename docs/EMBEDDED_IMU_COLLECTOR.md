# Embedded IMU Collector: design and recovery notes

Date: 2026-12-07
Requirement: `REQ-IMU-045`
Stage: C1 Python 3.10 standard-library runtime and host simulation tests are implemented and pushed in PR #38. Initial independent review findings were fixed. C2–C4 remain planned.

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
3. **IIO buffer streaming (C2):** parse scan `_index`, `_type`, enable state, endianness, sign, real/storage bits and shift; compute aligned offsets and frame size from observed metadata, then validate against bounded limits. Preserve sensor timestamp and independent channel sequence. Before opening/starting, inspect buffer state and occupancy indicators; if state is active, ownership is unknown, or safe exclusivity cannot be established, refuse capture. Do not assume ACC/GYRO/mirror buffers are independent. Hardware buffer writes remain disabled in this software-only batch unless a later operator run is explicitly authorized and its safety is proven.
4. **Versioned stream transport (C3):** additive protocol, separate from legacy JSON-lines `capture-tcp`. Proposed v1 uses a fixed network-byte-order header with magic, protocol version, message type, flags, payload length, stream/session sequence and CRC32. Control payloads are bounded UTF-8 JSON. Sample payloads retain per-sensor records (sensor ID, sensor-local sample sequence, signed source timestamp in declared clock units, and X/Y/Z numeric values); ACC/GYRO/TEMP are not co-timestamped or padded to the same rate. Handshake exchanges protocol/capability/device declarations and requested/effective settings. A server response may negotiate transport/batch limits and requested capture settings but must never cause an implicit sysfs write. Device identity/source declarations remain unverified until independently established; fake sources are `simulated`, otherwise default `unspecified`.
5. **Ubuntu receiver (C3):** add a framed-protocol adapter that validates length/version/CRC/session and sequence, emits existing `ProviderBatch` objects with separate clock IDs and `ProviderGap`s, then reuses recording, capture log, CSV/sidecar, real-time GUI and event analysis. Keep old JSON-lines provider/CLI unchanged and test both paths.
6. **Recovery and operations (C4):** all queues have explicit item/byte limits; overflow produces a counter/gap and never silent unbounded memory growth. Reconnect uses bounded exponential backoff with jitter, session identity and monotonic sample sequences. Status reports connection, bytes, frames, gaps, duplicates, invalid records, queue depth/overflow and uptime. Logs redact credentials and configuration secrets.

The protocol proposal must be turned into a small normative document and shared parser tests before implementation. Handshake JSON field names, maximum frame length, float encoding, timestamp width/epoch, CRC variant and negotiation rules are still design details to settle in C3; the summary above is not a wire-compatible release contract.

## C1–C4 delivery plan

| Batch | Scope | Software evidence required before completion |
|---|---|---|
| C1 | Standalone framework, capability-based discovery/inspect, read-only sysfs validation | temporary sysfs tree fixtures; duplicate/ambiguous devices; unreadable and absent attrs; no fixed device index; raw conversion and independent host-read clocks; CLI help/errors. Select and compile against the target ABI only after the probe result is reviewed. |
| C2 | IIO buffer provider and scan metadata parser | fixtures for endian/sign/storage bits/shift/alignment/timestamp and partial frame; active/unknown occupancy refuses; independent sample rates and clocks; bounded reads and resource cleanup. No physical buffer access in this work session. |
| C3 | versioned TCP client/server adapter and Analyzer integration | simulated collector and local server; handshake/version mismatch; length/CRC/truncation/duplicate/gap; independent ACC/GYRO clocks; reconnect; legacy JSON-lines regression; CSV/sidecar and GUI event path. |
| C4 | diagnostics, bounded queues, reconnect/status and deployment handbooks | overflow/backoff/secret-redaction tests; long-run resource release; ARM64 build/install/uninstall reproduction on target-compatible toolchain; manual TBOX steps, explicitly separate from software test claims. |

## C1 runtime and deployment

The standalone source is under `collector/imu_collector/`; it uses Python 3.10 standard-library modules only. C1 exposes `version`, `discover`, `inspect`, `capture`, and `diagnostics`. Discovery reports current IIO selectors and attributes but never selects by device number. Capture requires explicit absolute paths copied from `inspect`, refuses a device whose name or resolved path contains `mirror`, reads raw values plus scale/offset, and never writes sysfs. Missing sensor timestamps remain null. Frequency statistics describe host-side observation intervals only; sysfs raw polling cannot prove that every hardware conversion was observed or establish ACC/GYRO synchronization. Capture is bounded to 10,000 samples per sensor by default and 50,000 maximum per sensor; the sequence is host poll-attempt order, not a hardware FIFO sequence. JSON/CSV is first written to a unique same-directory temporary file and atomically published without overwriting; the sidecar is published last and is the completion marker. This uses same-filesystem hard links: if the target output filesystem disallows hard links, capture fails safely and publishes no completed pair. Treat a data file without its sidecar as incomplete.

Build on a host with Python 3.10 or later:

```sh
python3 scripts/build_imu_collector.py --output dist/imu-collector.pyz
python3.10 dist/imu-collector.pyz --help
```

Copy `dist/imu-collector.pyz` and `docs/imu-collector.example.json` to TBOX. On TBOX, first run only `python3.10 imu-collector.pyz version`, `discover`, and `inspect`; do not assume the user-reported primary selectors. After an operator confirms safe, readable primary sysfs paths and separately authorizes a capture, copy those paths into a private JSON config and run:

```sh
python3.10 imu-collector.pyz discover --json
python3.10 imu-collector.pyz inspect --device <selector>
python3.10 imu-collector.pyz capture --config imu-collector.json
python3.10 imu-collector.pyz diagnostics capture.json
sha256sum capture.json capture.json.metadata.json
```

Do not configure mirror paths, change sensor settings, touch any buffer control, or stop a HAL service. Capture outputs are atomically published without overwrite. The sidecar classifies this unverified source as `unspecified`, records readback configuration and a SHA-256 of the data file. The CLI has no credential-bearing configuration or network operation in C1. Remove the copied `.pyz`, JSON configuration, and capture files manually to uninstall; no system package or service is installed.

Development-host software evidence for the initial C1 implementation and independent-review fixes is recorded in `quality/evidence/m4-embedded-collector-c1.md` and `quality/evidence/m4-embedded-collector-c1-reviewfix.md`. It is not TBOX execution or real ASM330LHH verification. C2 buffer, C3 TCP/Ubuntu receiver and C4 reconnect/end-to-end work have not started.

## Hardware and acceptance boundary

This batch authorizes software implementation and simulated testing. It does not authorize this agent to connect to TBOX, inspect actual device nodes, stop `sensor_hal_daemon`, take mirror buffers, write sysfs configuration, modify drivers, or run a vehicle experiment. The known device numbers/rates in prior user-provided environment notes are not defaults and must not enter code as constants. Real M4 hardware acceptance remains open until an operator performs separately authorized, safe, primary-device checks and reports the evidence. M5/M6 remain unopened.

## Current recovery

- Main base: `12d473bea9c6ac7598e4fae0e3ec3e4900304522` (PR #36).
- PR #37: OPEN at last live check, head `109a4e14a80c1ff6afcf70ddefd6d67786f6809e`; its status is independent from this branch. CI run `47621514840`, Python 3.11/3.12 SUCCESS. GitHub formal reviews were empty in the preceding task.
- This workstream's draft PR #38: OPEN/DRAFT at initial head `2d6ee07d4621b41f26256dd815db308a169400f5`; CI run `47738383383`, Python 3.11/3.12 SUCCESS; independent read-only review found no blocking issue. This PR contains only requirement/design/probe records, not Collector runtime code. GitHub branch-protection API returned 403; no merge was attempted.
- Base main progress was revision 63. MAEF 0.2.3 `progress record` added this task as revision 64 (5 changes/29 tasks/125 test records); `progress check` is VALID/exit 0 with acceptance NOT_ASSESSED. `progress recover` remains `NEEDS_REVALIDATION`/exit 1; historical stale evidence and MAEF Issue #74 are preserved, with no framework changes.
- No Collector requirement implementation, binary protocol, target toolchain result, or real device validation exists yet.
