# C5 IIO Buffer Continuous Capture — local validation

Date: 2026-12-08 (Asia/Shanghai)

Scope: software and simulated IIO/TCP verification only. No TBOX, physical IIO device, `/dev/iio:*`, sysfs write, Sensor HAL operation, or physical sampling was performed.

## Results

| Environment | Command | Result | Log |
|---|---|---:|---|
| CPython 3.10.15 | `PYTHONPATH=src:collector /tmp/c5-py310/bin/python -m pytest -q tests/collector/test_collector_client_stdlib.py tests/collector/test_iio_buffer.py tests/collector/test_iio_buffer_performance.py tests/collector/test_iio_capture.py tests/collector/test_iio_capture_runtime.py tests/collector/test_iio_lifecycle.py tests/collector/test_iio_streaming_recording.py tests/collector/test_reliable_stream.py tests/collector/test_wire_protocol.py` | 69 passed, 9 subtests | `m4-c5-py310-6dbe407.log` |
| CPython 3.11.18 | `PYTHONPATH=src:collector .venv/bin/python -m pytest -q` | 305 passed, 29 subtests | `m4-c5-py311-6dbe407.log` |
| CPython 3.12.14 | `PYTHONPATH=src:collector QT_QPA_PLATFORM=offscreen /tmp/c5-py312/bin/python -m pytest -q` | 305 passed, 29 subtests | `m4-c5-py312-6dbe407.log` |
| Ruff | `.venv/bin/ruff check src tests collector scripts` | passed | `m4-c5-ruff-6dbe407.log` |
| Ruff format | 11 changed C5 implementation/test files | passed | `m4-c5-format-6dbe407.log` |
| MAEF 0.3.16 requirement check | `maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md` | VALID, exit 0, no issues | `m4-c5-requirement-6dbe407.json` |
| MAEF 0.3.16 progress check | `maef progress check --project .` | VALID, exit 0, revision 92 | `m4-c5-progress-check-r92.json` |
| Python 3.10 zipapp | `python3.10 -S imu-collector-c5.pyz version/help` | PASS; no pip/imported third-party packages | `m4-c5-zipapp-6dbe407.log` |

Python 3.10 validation is restricted to Collector and its standard-library protocol dependencies because the Analyzer package requires Python 3.11+; it is not represented as a Python 3.10 full-project run.

A synthetic decoder throughput test exercised 104/208/416 Hz timestamp sequences. It decoded the generated sample count at each synthetic rate, with measured developer-host peak traced allocations of 67,835 / 80,091 / 89,387 bytes. These figures are test-fixture measurements, not target-device performance, sensor ODR, FIFO loss, or physical capture evidence. Details: `m4-c5-simulated-performance.log`; the exact follow-up commit test run is `m4-c5-performance-6dbe407.log`.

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

## Evidence hashes (follow-up commit 6dbe407)

- CPython 3.10 log: `ee076f3457c3a4580ae633ce1b5a4cd3fc50c5a6de27b877e0d6f4e6071962ba`
- CPython 3.11 log: `2805735b94ff34e93dbe5712ac316824be1af5891cdad6aefa6d041fda80a47f`
- CPython 3.12 log: `94b7766fa2877b70d9500afdcc732e582a838cade412d28333f992f5627d614f`
- Ruff log: `82b3e6a6c090a57601d22943bd23fca9218d1031dbe5a7b754092f9a156b4f18`
- Format log: `75b7030be9d7de96bf4e76e79b1f03f14af8899d169fd8d79564d59167d1ab80`
- MAEF requirement check: `2fba1057bfafe6a4370a16b735bc3f567447bc43643e7617a0100730ac381034`
- MAEF progress check: `10fdb215cffc4fd4fde9a35b11b71e06ae98610621994ba34446533e34c95b0b`
- MAEF progress recover summary: `372cdde8ac572fbd5b2c976ec5c5249847700a443f278d13ff71d2286df340c6`
- Python 3.10 zipapp smoke: `18098c4434ab0614e81666b456b3940cabe4c12c3079f4d7d081fefa568a9602`; package SHA-256 `ab3f07a43448f3b383d74a0431167a7b409924b2fe7ad3d3628821504fff3d1c` (68,218 bytes, embedded `6dbe407...-dirty`)


The first local test set remains immutable and bound to commit `1532d2054223717a3537f072ab22f2e899983b6f`. The follow-up test set above is bound to `6dbe407af54cc90104dbf811e0187317e54f4694`; output logs use `*-6dbe407` names. Zipapp digest, final Reviewer result, GitHub CI and PR integration are recorded after those gates complete.

## MAEF progress and recovery

MAEF Native Development 0.3.16 recorded the C5 task with the existing authorized change `CHG-M4-EMBEDDED-COLLECTOR` and requirement `REQ-IMU-045`; it did not create a duplicate requirement. Revision 92 `progress check` is VALID (exit 0). The task remains VERIFYING pending PR review/CI. `progress recover --summary` remains NEEDS_REVALIDATION (exit 1): the prior checkpoint discovered an old candidate PR #41 and could not verify remote PR state (`REMOTE_PR_STATE_UNAVAILABLE`). That historical recovery issue remains visible and was not waived or rewritten. See `m4-c5-progress-check-r92.json` and `m4-c5-progress-recover-r92.json`.

## Independent review

The initial independent review of commit `1532d2054223717a3537f072ab22f2e899983b6f` returned FAIL for a missing sensor-specific effective sampling-frequency attribute path. The finding is preserved in `m4-c5-review-1532d205.md`; commit `6dbe407af54cc90104dbf811e0187317e54f4694` adds those sysfs attributes and a synthetic regression test. Exact-commit logs use the `*-6dbe407` suffix. A fresh independent review for this follow-up SHA is pending.
