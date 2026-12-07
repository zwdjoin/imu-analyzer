# Embedded Collector C2: simulated IIO parser and reader

Implementation commit: `94fc489eda63a3d92b71ed6c5c18010d25f72755`  
Requirement: `REQ-IMU-045` (still `APPROVED`; no product acceptance inferred)  
Evidence created: 2026-12-07

## Scope exercised

`collector/imu_collector/iio_buffer.py` is a Python 3.10 standard-library implementation. It parses IIO scan type endianness, signedness, real/storage bits and shift; derives channel offsets and frame padding from enabled scan indices; preserves declared timestamp unit and clock ID; reads bounded, fragmented byte streams; and reports malformed timestamps/partial frames as errors or gaps without creating samples. The generic sysfs buffer inspector reads `buffer/enable` only and leaves ownership unknown. Unknown, disabled, conflicting, mirror and non-exclusive buffer reports fail closed before opening a path. No buffer attribute is written.

Separate ACC and GYRO streams retain separate clock IDs and timestamps. Channels in one IIO scan share that scan's timestamp; the implementation does not infer equal sensor rates or claim that separate buffers are synchronized.

## Test results

| Runtime/check | Command | Result |
|---|---|---|
| Python 3.10.15 | `PYTHONPATH=. /tmp/imu-collector-python/cpython-3.10.15-linux-x86_64-gnu/bin/python3.10 -m unittest discover -s tests/collector -p 'test_iio_buffer.py' -v` | PASS: 18 tests, exit 0 |
| Project Python 3.11.18 | `PYTHONPATH=. .venv/bin/pytest -q` | PASS: 221 tests plus 9 subtests, exit 0 |
| Ruff | `.venv/bin/ruff check src tests collector scripts/build_imu_collector.py` | PASS, exit 0 |
| Formatting | `.venv/bin/ruff format --check collector/imu_collector/iio_buffer.py tests/collector/test_iio_buffer.py` | PASS, exit 0 |
| CI-equivalent Collector subset | `PYTHONPATH=. uv run pytest -q tests/test_collector_c1.py tests/collector/test_iio_buffer.py` | PASS: 35 tests plus 9 subtests, exit 0 |
| MAEF requirement registry | `/tmp/maef-0.2.3-venv/bin/maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md` | VALID, 44 requirements, exit 0 |
| MAEF progress journal | `/tmp/maef-0.2.3-venv/bin/maef progress check --project .` | VALID, revision 69, 5 changes/29 tasks/143 tests, acceptance NOT_ASSESSED, exit 0 |

The current run output is retained in the adjacent `*-94fc489.log` files. Revision 69's earlier 17-test/220-test logs remain at the unsuffixed paths referenced by that immutable progress snapshot. Current output SHA-256 values are:

- Python 3.10.15: `55ad17c0ab79bc4cb07ae4829820d020261831a4f7b1c57e57dc404ffe3f1f13`
- Python 3.11 full regression: `5b56ada885c8283585ae952111e49f821c2498df96859b713186bab698e7775b`
- Ruff: `82b3e6a6c090a57601d22943bd23fca9218d1031dbe5a7b754092f9a156b4f18`
- Formatting: `3bc53bf3e981a98a34a852e175bf9b77af841edea74fca595d9aedcbaf9a4938`
- CI-equivalent Collector subset: `2651366684ff91144dddacd733522fc5009472516e2d0368bd512d01c55a09cc`
- Requirement check JSON: see `m4-embedded-collector-c2-requirement-check.json`.
- Progress check JSON: see `m4-embedded-collector-c2-progress-check-r69.json`.

## Limits

All buffer bytes and sysfs status files came from temporary fixtures. No `/sys/bus/iio/devices`, `/dev/iio:*`, TBOX, ASM330LHH, Sensor HAL or vehicle was accessed. The supplied target environment facts do not validate the target's scan layout, runtime, permissions, rates or buffer ownership. Generic IIO does not expose a reliable process owner; consequently the generic inspector cannot authorize opening a real buffer. This is software simulation evidence only, not C2 hardware acceptance or REQ-IMU-045 verification.
