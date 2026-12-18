# Embedded Collector C2: simulated IIO parser and reader

Implementation commit: `d18e2794e5e150ed5c3af5438e583530ecca4990`

Requirement: `REQ-IMU-045` (still `APPROVED`; no product acceptance inferred)
Evidence created: 2026-12-07

## Scope exercised

`collector/imu_collector/iio_buffer.py` is a Python 3.10 standard-library implementation. It parses IIO scan type endianness, signedness, real/storage bits and shift; derives channel offsets and frame padding from enabled scan indices; preserves declared timestamp unit and clock ID; reads bounded, fragmented byte streams; and reports malformed timestamps/partial frames as errors or gaps without creating samples. The generic sysfs buffer inspector reads `buffer/enable` only and leaves ownership unknown. Unknown, disabled, conflicting, mirror and non-exclusive buffer reports fail closed before opening a path. No buffer attribute is written.

Separate ACC and GYRO streams retain separate clock IDs and timestamps. Channels in one IIO scan share that scan's timestamp; the implementation does not infer equal sensor rates or claim that separate buffers are synchronized.

## Test results

| Runtime/check | Command | Result |
|---|---|---|
| Python 3.10.15 | `PYTHONPATH=. /tmp/imu-collector-python/cpython-3.10.15-linux-x86_64-gnu/bin/python3.10 -m unittest discover -s tests/collector -p 'test_iio_buffer.py' -v` | PASS: 20 tests, exit 0 |
| Project Python 3.11.18 | `PYTHONPATH=. .venv/bin/pytest -q` | PASS: 223 tests plus 9 subtests, exit 0 |
| Ruff | `.venv/bin/ruff check src tests collector scripts/build_imu_collector.py` | PASS, exit 0 |
| Formatting | `.venv/bin/ruff format --check collector/imu_collector/iio_buffer.py tests/collector/test_iio_buffer.py` | PASS, exit 0 |
| CI-equivalent Collector subset | `PYTHONPATH=. uv run pytest -q tests/test_collector_c1.py tests/collector/test_iio_buffer.py` | PASS: 37 tests plus 9 subtests, exit 0 |
| Current CI Collector command | two `PYTHONPATH=. uv run python -m unittest discover` commands for C1 and C2 | PASS: 17 C1 tests + 20 C2 tests, exit 0; output `m4-embedded-collector-c2-uv-unittest-d18e279.log` |
| GitHub CI at exact PR head `19e2fc98fd3919f1e8f65d1eba373e16623b3a6f` | Actions run `47750215668` | PASS: Python 3.11 and 3.12 jobs, including Collector tests, exit 0; captured API summary `m4-embedded-collector-c2-ci-47750215668.json` |
| MAEF requirement registry | `/tmp/maef-0.2.3-venv/bin/maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md` | VALID, 44 requirements, exit 0; revision 72 output `m4-embedded-collector-c2-requirement-check-r72.json` |
| MAEF progress journal | `/tmp/maef-0.2.3-venv/bin/maef progress check --project .` | VALID, revision 72, 5 changes/29 tasks/156 tests, acceptance NOT_ASSESSED, exit 0; output `m4-embedded-collector-c2-progress-check-r72.json` |
| MAEF requirement registry (updated checkpoint) | `/tmp/maef-0.2.3-venv/bin/maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md` | VALID, 44 requirements, exit 0; revision 73 output `m4-embedded-collector-c2-requirement-check-r73.json` |
| MAEF progress journal (updated checkpoint) | `/tmp/maef-0.2.3-venv/bin/maef progress check --project .` | VALID, revision 73, 5 changes/29 tasks/157 tests, acceptance NOT_ASSESSED, exit 0; output `m4-embedded-collector-c2-progress-check-r73.json` |

The current run output is retained in the adjacent `*-d18e279.log` files. Revision 69's earlier 17-test/220-test logs remain at the unsuffixed paths referenced by that immutable progress snapshot; the intervening 18-test/221-test run remains under `*-94fc489.log`. Current output SHA-256 values are:

- Python 3.10.15: `aa387a43d367255ae9fc97d1f2a827f7ba988215b2c19eacfb07035427ae0c61`
- Python 3.11 full regression: `334fd052c5832269a7ef41d7f7aff74226f1d3a94f2d7fa71083a023db485963`
- Ruff: `82b3e6a6c090a57601d22943bd23fca9218d1031dbe5a7b754092f9a156b4f18`
- Formatting: `3bc53bf3e981a98a34a852e175bf9b77af841edea74fca595d9aedcbaf9a4938`
- CI-equivalent Collector subset: `a437d3961705b4c2a1d8451e2f64b7729f4218940419553e4418c52e2e57e282`
- The earlier revision 69 progress snapshot and check remain available as immutable historical evidence. Current requirement/progress reports are adjacent to this report.
- Revision 71 local `progress recover --summary` remains `NEEDS_REVALIDATION`/exit 1 with 25 stale tasks and 151 stale tests (`m4-embedded-collector-c2-recovery-r71.json`). It does not query live GitHub PR status. Historical stale evidence remains intact.

Independent review of `94fc489eda63a3d92b71ed6c5c18010d25f72755` found that nonblocking `FileIO.read()` can return `None`, which was incorrectly treated as EOF. This is fixed at `d18e2794e5e150ed5c3af5438e583530ecca4990`; both a None-returning stream and a real local nonblocking pipe regression pass. The reviewer rechecked the fix commit and reported no remaining blockers. The caller-supplied ownership report is a documented trust boundary: generic sysfs inspection cannot authenticate owner/exclusivity and remains fail-closed. Details are in `m4-embedded-collector-c2-review-fix.md`.

The initial CI runner issue was resolved by switching Collector unittest suites away from pytest auto-plugin loading. PR head `19e2fc98fd3919f1e8f65d1eba373e16623b3a6f` CI run `47750215668` passed on Python 3.11/3.12; independent review at that exact head found no blocker. Evidence is `m4-embedded-collector-c2-ci-47750215668.json` and `m4-embedded-collector-c2-review-19e2fc9.md`. A subsequent docs-only sync requires the final exact-head check to be refreshed.

The initial PR #39 CI at `ab19bceb4646e495addd57b72052a7f3319c67c8` failed before Collector tests started because pytest-qt imported Qt before libEGL was installed. The workflow now uses the standard-library unittest discovery commands above; exact updated head `19e2fc9` passed both GitHub CI jobs, and independent review found no blocker. See `m4-embedded-collector-ci-fix.md` and `m4-embedded-collector-c2-review-19e2fc9.md`. Remote MAEF recovery for PR #39 remains `NEEDS_REVALIDATION`/exit 1; its evidence is retained in `m4-embedded-collector-c2-recovery-r72-pr39.json` and does not supersede stale history or permit bypassing the state machine.

## Limits

All buffer bytes and sysfs status files came from temporary fixtures. No `/sys/bus/iio/devices`, `/dev/iio:*`, TBOX, ASM330LHH, Sensor HAL or vehicle was accessed. The supplied target environment facts do not validate the target's scan layout, runtime, permissions, rates or buffer ownership. Generic IIO does not expose a reliable process owner; consequently the generic inspector cannot authorize opening a real buffer. This is software simulation evidence only, not C2 hardware acceptance or REQ-IMU-045 verification.
