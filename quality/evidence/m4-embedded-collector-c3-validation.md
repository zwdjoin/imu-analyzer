# C3 TCP and Ubuntu receiver validation

- Initial implementation commit: `0193ee4f05f9c6b5fb323b4234469088a64cfbb9`
- Latest code commit after review follow-up: `5f37c1c90724df957abc663bc2ca95c8e4368038`
- Base main: `6ac66e20508bc2e4b3110bbbcf915c20b3b050f5`
- Validation date: 2026-12-07
- Scope: simulated localhost TCP only. No TBOX, real IIO device, Sensor HAL, real network peer or physical IMU was accessed.
- Requirement state: REQ-IMU-045 remains APPROVED. C3 software requires the current GitHub PR head checks/review before integration; C4 and hardware acceptance remain incomplete.

## Results

| Check | Runtime / command | Result |
|---|---|---|
| Full project test suite | Python 3.11.18, `QT_QPA_PLATFORM=offscreen PYTHONPATH=.:src:collector uv run pytest -q` | PASS: 242 tests, 9 subtests |
| Collector suite | Python 3.11.18, `PYTHONPATH=.:src:collector uv run python -m unittest discover -s tests/collector -p 'test_*.py' -v` | PASS: 37 tests |
| Ruff | `uv run ruff check src tests collector scripts/build_imu_collector.py` | PASS |
| C1 fixtures | Python 3.10.15, `unittest discover -s tests -p test_collector_c1.py` | PASS: 17 tests |
| C2 IIO fixtures | Python 3.10.15, `unittest discover -s tests/collector -p test_iio_buffer.py` | PASS: 20 tests |
| C3 shared wire | Python 3.10.15, `unittest discover -s tests/collector -p test_wire_protocol.py` | PASS: 8 tests |
| C3 standalone client and simulated sysfs-to-TCP CLI | Python 3.10.15, `unittest discover -s tests/collector -p test_collector_client_stdlib.py` | PASS: 3 tests |
| Zipapp | Python 3.10.15 build, `version` and `stream --help` | PASS; artifact hash recorded separately |

The Python 3.10 Collector tests deliberately exclude host receiver integration tests: the Ubuntu Analyzer package imports NumPy, while the standalone Collector must not. Receiver/recording/GUI integration was exercised in the Python 3.11 project environment. Simulated evidence does not prove target ABI/device access, physical sampling, accuracy or hardware acceptance.

## Evidence files

- `m4-embedded-collector-c3-full-py311.log`
- `m4-embedded-collector-c3-collector-py311.log`
- `m4-embedded-collector-c3-ruff.log`
- `m4-embedded-collector-c3-stdlib-py310.log`
- `m4-embedded-collector-c3-zipapp-build.log`
- `m4-embedded-collector-c3-zipapp-version.log`
- `m4-embedded-collector-c3-zipapp-stream-help.log`
- `m4-embedded-collector-c3-zipapp.sha256`
- `m4-embedded-collector-c3-requirement-check.json`
- `m4-embedded-collector-c3-progress-check.json`
- `m4-embedded-collector-c3-recovery-summary.json`

MAEF 0.2.3 requirement check returned VALID/exit 0 (44 requirement records). Progress check at revision 76 returned VALID/exit 0 (5 changes/29 tasks/162 tests); execution remains INCOMPLETE and product acceptance NOT_ASSESSED. Official progress recovery returned NEEDS_REVALIDATION/exit 1, with 26 stale tasks, 158 stale test records, and `ready_to_resume=false`. This is retained recovery metadata with the known historical stale-path behavior, not a report that the newly run tests failed. The raw summary is saved above.

The final PR-head Actions result and independent review must be read from GitHub live; this local report does not assert remote status.

## Review follow-up

- Original exact-head review on `d98c9595c0cc452e53ecadd934536e825a7f5ccd` found no blocker and noted that the receiver validated `read_batch(max_samples)` without applying lower caller limits. The change was fixed in `5f37c1c90724df957abc663bc2ca95c8e4368038` by enforcing the minimum of caller and negotiated per-stream limits, with a regression test. Reviewer comment: https://github.com/zwdjoin/imu-analyzer/pull/40#issuecomment-7472913473. This comment applies to the earlier SHA; new SHA requires re-review.
- On implementation commit `5f37c1c90724df957abc663bc2ca95c8e4368038`, full project tests passed: 243 tests + 9 subtests; Collector suite 38 tests; capture/event and GUI listener tests 22; Ruff passed. Logs: `m4-embedded-collector-c3-full-5f37c1c.log`, `m4-embedded-collector-c3-collector-5f37c1c.log`, `m4-embedded-collector-c3-event-gui-5f37c1c.log`, `m4-embedded-collector-c3-ruff-5f37c1c.log`.
- C1/C2/Python 3.10.15 wire/client/zipapp evidence from `0193ee4` remains applicable: the follow-up changed only the host receiver's per-call sample cap.

## Latest recovery checkpoint

- Latest C3 implementation commit: `5f37c1c90724df957abc663bc2ca95c8e4368038`.
- Follow-up focused/full checks: Python 3.11.18 full project 243 tests + 9 subtests; Collector unittest 38; capture/event and GUI 22; Ruff passed.
- MAEF requirement check after requirement-record update: VALID, exit 0. MAEF progress check revision 77: VALID, exit 0 (5 changes, 29 tasks, 165 test records); execution remains INCOMPLETE and acceptance NOT_ASSESSED.
- MAEF progress recover summary: NEEDS_REVALIDATION, exit 1; 26 stale tasks, 161 stale test records, `ready_to_resume=false`. The 3 additional review-fix test records are preserved; stale records are coordination evidence, not failed product tests. The prior revision 76 result (26/158) remains in its original recovery artifact.
- Raw checker output: `m4-embedded-collector-c3-requirement-check-r77.json`, `m4-embedded-collector-c3-progress-check-r77.json`, and `m4-embedded-collector-c3-recovery-r77.json`.
- GitHub PR #40 is being updated with the review fix. The CI/review result for the new exact head is not asserted here; consult the live PR and Actions.
