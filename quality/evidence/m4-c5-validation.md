# C5 IIO Buffer Continuous Capture — local validation

Date: 2026-12-08 (Asia/Shanghai)

Scope: software and simulated IIO/TCP verification only. No TBOX, physical IIO device, `/dev/iio:*`, sysfs write, Sensor HAL operation, or physical sampling was performed.

## Results

| Environment | Command | Result | Log |
|---|---|---:|---|
| CPython 3.10.15 | `PYTHONPATH=src:collector /tmp/c5-py310/bin/python -m pytest -q tests/collector/test_collector_client_stdlib.py tests/collector/test_iio_buffer.py tests/collector/test_iio_buffer_performance.py tests/collector/test_iio_capture.py tests/collector/test_iio_capture_runtime.py tests/collector/test_iio_lifecycle.py tests/collector/test_iio_streaming_recording.py tests/collector/test_reliable_stream.py tests/collector/test_wire_protocol.py` | 68 passed, 9 subtests | `m4-c5-py310-collector.log` |
| CPython 3.11.18 | `PYTHONPATH=src:collector .venv/bin/python -m pytest -q` | 304 passed, 29 subtests | `m4-c5-py311-full.log` |
| CPython 3.12.14 | `PYTHONPATH=src:collector QT_QPA_PLATFORM=offscreen /tmp/c5-py312/bin/python -m pytest -q` | 304 passed, 29 subtests | `m4-c5-py312-full.log` |
| Ruff | `.venv/bin/ruff check src tests collector scripts` | passed | `m4-c5-ruff.log` |
| Ruff format | 11 changed C5 implementation/test files | passed | `m4-c5-format.log` |
| MAEF 0.3.16 | `maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md` | VALID, exit 0, no issues | `m4-c5-requirement-check.json` |

Python 3.10 validation is restricted to Collector and its standard-library protocol dependencies because the Analyzer package requires Python 3.11+; it is not represented as a Python 3.10 full-project run.

A synthetic decoder throughput test exercised 104/208/416 Hz timestamp sequences. It decoded the generated sample count at each synthetic rate, with measured developer-host peak traced allocations of 67,835 / 80,091 / 89,387 bytes. These figures are test-fixture measurements, not target-device performance, sensor ODR, FIFO loss, or physical capture evidence. Details: `m4-c5-simulated-performance.log`.

## Simulated behavior covered

- Dynamic IIO scan layout, alignment, byte order, signed/shifted values, timestamps, short reads and terminal partial scans.
- Independent ACC/GYRO device timestamps and per-sensor sequence/gap accounting; no synchronization is inferred.
- Read-only plan generation, selected primary identity/layout/rate metadata, operation digest and output no-overwrite preflight.
- Injected lifecycle tests for device identity, FD ownership, HAL state, buffer configuration order, rollback, and restoration.
- Gyro rad/s to deg/s conversion, bounded streaming CSV/sidecar with SHA-256, and C4 TCP v1 sender integration.
- Explicit time/sample/file/queue bounds and graceful SIGTERM cleanup path.

## Limits and operator cautions

The process-level `/proc` FD scan has a race with another process opening an IIO node after inspection. A SIGKILL or power loss bypasses in-process cleanup; the operator must inspect HAL and buffer state before any retry. Kernel FIFO overflow may remain unobservable when the driver exposes no counter. Separate IIO devices retain their own timestamps; matching clock names do not prove sample synchronization.

The `capture-iio-buffer --execute --confirm-plan-sha256 ...` command is an implementation capability only. This development batch did not authorize invoking it on TBOX. A physical run requires a separately reviewed exact plan and explicit operation authorization. `REQ-IMU-045` stays `APPROVED`; software/CI results do not establish physical acceptance.

## Evidence hashes

- CPython 3.10 log: `9579a6c499db57e5168119943319c0f4ea1e3f4ed52e778ac583b20297db7c2e`
- CPython 3.11 log: `e580734c2673737bd5d01de52102570fdaf05335741f371ed891fe58bccc6f48`
- CPython 3.12 log: `8da554e29ad8dc6096c82543e4ee532e2585b22626bbe4b283ea531820d431fe`
- Ruff log: `82b3e6a6c090a57601d22943bd23fca9218d1031dbe5a7b754092f9a156b4f18`
- Format log: `75b7030be9d7de96bf4e76e79b1f03f14af8899d169fd8d79564d59167d1ab80`

Test-log evidence was generated from the C5 working tree based on main `dd8483d0f2926d8de47dcf49c8ce3395a8c74648`; the final implementation commit, zipapp digest, Reviewer, GitHub CI and PR integration are recorded after those gates complete.
