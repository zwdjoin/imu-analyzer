# C5 IIO Buffer Continuous Capture — validation and review evidence

Date: 2026-12-08 (Asia/Shanghai)

Scope is software and simulated IIO/TCP verification only. No TBOX, physical IIO device, `/dev/iio:*`, sysfs write, Sensor HAL operation, or physical sampling was performed.

## Test results for implementation commit `0fa3fe8d5c9992ff39a6a006068aad09c9dc9cac`

| Environment/check | Result | Evidence |
|---|---:|---|
| CPython 3.10.15 C5/stdlib Collector suite | 71 passed, 9 subtests | `m4-c5-py310-multirole.log` |
| CPython 3.11.18 full suite | 307 passed, 29 subtests | `m4-c5-py311-multirole.log` |
| CPython 3.12.14 full suite | 307 passed, 29 subtests | `m4-c5-py312-multirole.log` |
| Ruff lint | passed | `m4-c5-ruff-multirole.log` |
| Ruff format on 11 changed C5 files | passed | `m4-c5-format-multirole.log` |
| MAEF 0.3.16 requirement check | VALID, exit 0 | `m4-c5-requirement-0fa3fe8.json` |
| MAEF 0.3.16 progress check | VALID, exit 0, revision 92 | `m4-c5-progress-check-0fa3fe8.json` |
| Python 3.10 zipapp version/help/C5 command help (`-S`) | passed | `m4-c5-zipapp-0fa3fe8.log` |

Python 3.10 is a Collector-only suite because the Analyzer package requires Python 3.11+. The zipapp was built from source commit `0fa3fe8` with a `-dirty` provenance suffix reflecting the development worktree; it is not evidence of deployment on TBOX. Artifact `/workspace/imu-collector-c5.pyz`: 68,628 bytes, SHA-256 `627d842c53d01b8a254692250239fb32b843cb1142bad17ebe54c5e0b24186a8`.

A synthetic decoder throughput test exercised 104/208/416 Hz timestamp sequences and measured developer-host allocation/throughput only. Those results are not target-device performance, sensor ODR, FIFO loss, or physical capture evidence; see `m4-c5-simulated-performance.log`.

## Simulated behavior covered

- Dynamic IIO scan layout, alignment, byte order, signed/shifted values, timestamps, short reads and terminal partial scans.
- Independent ACC/GYRO device timestamps and per-sensor sequence/gap accounting; no synchronization is inferred.
- Read-only plan generation, selected primary identity/layout/rate metadata, full-operation digest and output no-overwrite preflight.
- Injected lifecycle tests for device identity, FD ownership, HAL state, buffer configuration order, rollback and restoration.
- Gyro rad/s to deg/s conversion, bounded streaming CSV/sidecar with SHA-256, and C4 TCP v1 sender integration.
- Per-sensor sample cap enforced within each decoded batch. Excess frames are identified as `capture_sample_limit` gaps in CSV and TCP; the end-to-end regression asserts the exact cap for both outputs.
- Ambiguous mixed rate-attribute pairs on a multi-role IIO node are rejected fail-closed; a fake-sysfs regression covers the case.

## Independent review history

1. Review of `1532d2054223717a3537f072ab22f2e899983b6f`: FAIL, P1 sensor-specific current ODR attributes were not retained. Fixed and tested in `6dbe407`; report `m4-c5-review-1532d205.md`.
2. Review of PR #46 head `8733f034b6ccfae4a23006610edb474c53a25f44`: PASS WITH ISSUES, P1 last batch could exceed `max_samples_per_sensor`. Fixed in `7d00a65`; report `m4-c5-review-8733f03.md`.
3. Re-review of `7d00a65d54cd8c7d368bb04839f4f66080a77d0a`: PASS WITH ISSUES, P2 rate attributes could be mismatched on a multi-role IIO node. C5 now binds rate paths per role and rejects differing pairs in `0fa3fe8`; report `m4-c5-review-7d00a65.md`.
4. Independent final re-review by `/root/c5_pr_head_review` of PR #46 exact head `f0040f1779b5d62f3113c2ff2aed00d225fa952a` against base `dd8483d0f2926d8de47dcf49c8ce3395a8c74648`: PASS, no new actionable findings. Reviewer verified the ODR pairing and sample-cap fixes, lifecycle/cleanup and HAL boundary; did not rerun tests or access hardware. Result is recorded on PR comment `https://github.com/zwdjoin/imu-analyzer/pull/46#issuecomment-7505382499`.

## MAEF progress and recovery

MAEF Native Development 0.3.16 uses the existing authorization `CHG-M4-EMBEDDED-COLLECTOR` and requirement `REQ-IMU-045`; no duplicate requirement was created. Existing requirement check on source `0fa3fe8` is VALID/exit 0 (`m4-c5-requirement-0fa3fe8.json`); progress revision 93 `progress check` is VALID/exit 0 and the C5 task remains VERIFYING. In this session the `maef` executable was unavailable (`command not found`, exit 127 for both attempted CLI checks), so no fresh MAEF check was claimed. `progress recover --summary` remains NEEDS_REVALIDATION/exit 1 because the prior checkpoint's PR #41 remote relationship is unavailable to the recovery checker (`REMOTE_PR_STATE_UNAVAILABLE`). Historical state was retained, not bypassed. Evidence: `m4-c5-progress-check-r93.json`, `m4-c5-progress-recover-r93.json`.

## GitHub integration

PR #46 merged to `main` on 2026-12-08. Final PR head: `41417c7cdb437978bab0c02092342a884d0f1b30`; merge commit: `616a949dddfde1e380b0ece7914c793fa19ecdf4`. CI run `47983410537` succeeded for Python 3.11 and 3.12 on the final PR head. Independent code review and documentation-delta review both passed and are recorded in PR comments `7505382499` and `7505443866`. The feature is integrated as software; physical TBOX/IIO validation remains outstanding and `REQ-IMU-045` is not VERIFIED.

## Limits

`/proc` FD inspection cannot eliminate a race with another process opening an IIO node after inspection. SIGKILL or power loss bypasses in-process cleanup. FIFO overflow remains unknown where the driver exposes no counter. Different IIO device timestamps are not assumed synchronized.

`capture-iio-buffer --execute --confirm-plan-sha256 ...` is an implementation capability. This development batch did not authorize using it on TBOX. A physical run requires a separately reviewed exact plan and explicit operation authorization. `REQ-IMU-045` remains `APPROVED`; software tests/CI do not establish physical acceptance. M5/M6 were not started.
