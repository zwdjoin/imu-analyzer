# M4 Embedded Collector C4 validation

## Scope and boundary

- Base: GitHub `main` / `d60f58441316dab4c8ae92d19339d4cbee5893e3` (PR #38, #39 and #40 already merged).
- Requirement: `REQ-IMU-045`, still `APPROVED`; no verification status change is requested by this software batch.
- MAEF: 0.2.3. Requirement check is `VALID`/exit 0. Revision 78 progress check is `VALID`/exit 0; official `progress recover --summary` is still `NEEDS_REVALIDATION`/exit 1 for historical stale task/test evidence. It is preserved without deleting records, bypassing the gate, or changing MAEF source.
- The official MAEF `progress record` appended revision 79 with nine test/build/soak/requirement-check artifacts bound to commit `669f8701dbdeb4c2031bec2e0bc9c2b78fc0643a`. Revision 79 `progress check` is `VALID`/exit 0; `progress recover --summary` remains `NEEDS_REVALIDATION`/exit 1.
- Revision 80 records the independent-review correction at `3d2fffea51e0307fb7e56b645f43c79a059ea074`; the new full-suite, TCP-specific and Ruff evidence is registered. Revision 80 progress check is `VALID`/exit 0; recovery remains `NEEDS_REVALIDATION`/exit 1.
- Revision 81 records the additional invalid-frame counter assertions from test commit `4f34a0d57f02f8f69db44d714bf913015b48973`; Collector 52 tests and TCP 14 tests passed. Revision 81 progress check is `VALID`/exit 0; recovery remains `NEEDS_REVALIDATION`/exit 1.
- Every socket and IIO input in this report is simulated. No TBOX, `/sys/bus/iio/devices`, `/dev/iio:*`, Sensor HAL, physical sensor or vehicle was accessed.
- Physical IIO Buffer use remains fail closed because generic Linux cannot establish buffer ownership. The deployable CLI uses read-only sysfs polling; virtual IIO Buffer-to-TCP is exercised through the existing provider API.

## Software exercised

- Collector uses bounded count/byte queues; overflow drops whole batches and counts dropped batches/bytes/samples/gaps. Shutdown/retry exhaustion counts abandoned batches separately. Capped exponential reconnect delay uses jitter; `reconnect_attempts: 0` means no attempt-count limit, not a zero-delay retry.
- The optional backward-compatible `batch_ack_v1` capability ACKs a batch only after Analyzer decode, writer append, CSV/raw capture log/temperature spool flush, and batch callback. No ACK means the sender retries; sequence-based receiver checks avoid inventing data. This is not a durable disk spool or exactly-once protocol across Collector process restart.
- Reconnect from the same Collector runtime preserves sensor sequence history. A new `collector_instance_id` marks a restarted process; the receiver resets only that process's sample-sequence epoch, records a restart gap and reports the restart in sidecar diagnostics.
- Optional remote commands are limited to `start`, `stop`, `status`, and `device_info`. No hardware-setting command exists.
- Receiver sidecars preserve source/device/config and include protocol counters; CSV and capture log retain independent ACC/GYRO/TEMP time axes, raw records, and explicit gaps. Legacy `capture-tcp` JSON-lines remains unchanged.

## Validation results

| Check | Result |
| --- | --- |
| Full local Python 3.11 pytest suite | 256 passed, 9 subtests passed; 6.08 s test runtime |
| Collector unittest suite (Python 3.11) | 51 passed; 0.612 s |
| C1 unittest suite (Python 3.11) | 17 passed; 0.106 s |
| Python 3.10.15 stdlib Collector tests | 38 passed; 0.161 s |
| Python 3.10.15 C1 tests | 17 passed; 0.111 s |
| Ruff | all checks passed |
| zipapp build and Python 3.10.15 `-S` version/help | all exit 0; no site packages required |
| MAEF requirement check | `VALID`, exit 0 |
| MAEF progress check at revision 78 | `VALID`, exit 0 |
| MAEF progress recovery at revision 78 | `NEEDS_REVALIDATION`, exit 1; historical stale evidence retained |
| MAEF progress check at revision 79 | `VALID`, exit 0 |
| MAEF progress recovery at revision 79 | `NEEDS_REVALIDATION`, exit 1; historical stale evidence retained |
| MAEF progress check at revision 80 | `VALID`, exit 0 |
| MAEF progress recovery at revision 80 | `NEEDS_REVALIDATION`, exit 1; historical stale evidence retained |
| MAEF progress check at revision 81 | `VALID`, exit 0 |
| MAEF progress recovery at revision 81 | `NEEDS_REVALIDATION`, exit 1; historical stale evidence retained |

The Python 3.10 host receiver integration suite is not run in that interpreter because the Analyzer host package imports NumPy; the embedded Collector and protocol tests do not require NumPy. CI's Python 3.11/3.12 jobs run the host receiver integration.

### Five-second end-to-end soak

`m4-embedded-collector-c4-soak.log` records a reproducible 5.018-second loopback run with `m4-embedded-collector-c4-soak.py`, a simulated repeating provider, Collector sender, Analyzer receiver, and the real capture writer:

- 243 batches submitted, sent and saved; 243 ACC, 243 GYRO and 243 TEMP samples each.
- Receiver counters: 243 frames; zero invalid, duplicate, missing, or non-monotonic records; zero process restarts.
- Sender queue peak: 1 batch / 200 bytes, under limits of 128 batches / 1 MiB. No overflow or abandonment.
- `tracemalloc` peak: 1,936,036 bytes. Open descriptors: 5 before, 4 after.
- Output CSV: 11,418 bytes; the sidecar was finalized and capture ended cleanly.

The stress test also submits 2,000 batches against a deliberately slow simulated sender. Assertions verify accepted plus overflow equals 2,000, every accepted batch drains, queue peaks remain within 4 batches/512 bytes, traced peak stays below 8 MiB, and descriptor count grows by no more than one.

The failure-injection integration test simulates a full host disk during capture flush. It verifies that no ACK is sent, Collector reports the batch abandoned, and the host preserves an interrupted capture sidecar. Other socket tests cover Analyzer restart, Collector process restart/sequence epoch reset, partial frames, duplicate and missing frame sequences, capability negotiation, command allowlist, and legacy receive behavior.

The first independent review of PR #41 head `a722bb2a9c761cbbab30991a3068b0ffeedf5ae8` found that several protocol rejection paths did not increment `invalid_frames`, despite raising `ProtocolError`. The fix counts malformed END/control/unexpected frame paths and both negotiated/caller sample-limit rejections, without double-counting payload decode failures. Regression assertions verify the diagnostic counter. The follow-up review noted the malformed END/control/unexpected-type branches lacked individual assertions; a new test now covers invalid END control and unexpected ACK frames as well. The updated Collector suite passes 52 tests and the TCP suite passes 14 tests; outputs are in `m4-embedded-collector-c4-reviewfix2-*.log`. The final post-test commit still requires its exact-head CI and review.

## Reproduction commands

```sh
PYTHONPATH=.:src:collector QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -p 'test_collector_c1.py'
PYTHONPATH=.:src:collector .venv/bin/python -m unittest discover -s tests/collector -p 'test_*.py'
PYTHONPATH=src:collector python3.10 -m unittest tests.collector.test_collector_client_stdlib tests.collector.test_iio_buffer tests.collector.test_reliable_stream tests.collector.test_wire_protocol
PYTHONPATH=. python3.10 -m unittest discover -s tests -p 'test_collector_c1.py'
uv run ruff check src tests collector scripts/build_imu_collector.py
uv run python scripts/build_imu_collector.py --output dist/imu-collector.pyz
python3.10 -S dist/imu-collector.pyz version
python3.10 -S dist/imu-collector.pyz --help
PYTHONPATH=.:src:collector .venv/bin/python quality/evidence/m4-embedded-collector-c4-soak.py
```

## Raw outputs

Command stdout/stderr and exit codes are retained in sibling files:

- `m4-embedded-collector-c4-full-py311.log`
- `m4-embedded-collector-c4-collector-py311.log`, `m4-embedded-collector-c4-c1-py311.log`, `m4-embedded-collector-c4-tcp-py311.log`
- `m4-embedded-collector-c4-stdlib-py310.log`, `m4-embedded-collector-c4-c1-py310.log`
- `m4-embedded-collector-c4-ruff.log`, `m4-embedded-collector-c4-zipapp-build.log`, `m4-embedded-collector-c4-zipapp-version.log`, `m4-embedded-collector-c4-zipapp-help.log`, `m4-embedded-collector-c4-zipapp-sha256.txt`
- `m4-embedded-collector-c4-soak.log`
- `m4-embedded-collector-c4-maef-requirement.json` plus `.exit-code`, `m4-embedded-collector-c4-maef-progress-check.json` plus `.exit-code`, and `m4-embedded-collector-c4-maef-recovery-summary.json` plus `.exit-code`
- Revision 79 outputs: `m4-embedded-collector-c4-maef-progress-check-r79.json`, `m4-embedded-collector-c4-maef-requirement-r79.json`, and `m4-embedded-collector-c4-maef-recovery-r79.json`, each with a sibling `.exit-code` file.
- Revision 80 outputs: `m4-embedded-collector-c4-maef-progress-check-r80.json`, `m4-embedded-collector-c4-maef-requirement-r80.json`, and `m4-embedded-collector-c4-maef-recovery-r80.json`, each with a sibling `.exit-code` file.
- Revision 81 outputs: `m4-embedded-collector-c4-maef-progress-check-r81.json`, `m4-embedded-collector-c4-maef-requirement-r81.json`, and `m4-embedded-collector-c4-maef-recovery-r81.json`, each with a sibling `.exit-code` file.
- Review-fix output: `m4-embedded-collector-c4-reviewfix-full-py311.log`, `m4-embedded-collector-c4-reviewfix-tcp-py311.log`, and `m4-embedded-collector-c4-reviewfix-ruff.log`.
- Follow-up diagnostic-assertion output: `m4-embedded-collector-c4-reviewfix2-collector-py311.log` and `m4-embedded-collector-c4-reviewfix2-tcp-py311.log`.

The zipapp built from this candidate has SHA-256 `9c2ac77c78a9c3d5f0759ff9758e6d9f06481d7503ea78d617e7896bb352f97a` (the build output is in `/tmp`, not a committed ARM64 binary).

## Remaining acceptance work

- Run the packaged Collector on the target TBOX with its actual Python 3.10.15 runtime; inspect device identity/permissions/config readback under operator control.
- Verify actual ASM330LHH scan layout, effective rates, timestamp semantics and buffer ownership. Do not stop Sensor HAL, touch mirror buffers, or write ODR/range/configuration.
- Validate real network behavior, long-duration resource use, source provenance, loss accounting and actual event analysis against operator-approved data.
- No real hardware signal-quality, vibration, collision, or model accuracy claim is made by this report.
