# Embedded Collector C1 verification

- Implementation commit: `8b05e2f72c72e115860e2e70d784eab4a008c0f0`.
- Scope: standalone Python 3.10 standard-library runtime, IIO sysfs discovery/inspection, read-only bounded polling, local JSON/CSV plus SHA-256 sidecar, and CLI. No IIO Buffer, TCP client/server, or C4 reconnect integration.
- Test environment: isolated temporary sysfs fixtures on the development host. No command accessed `/sys/bus/iio/devices`, TBOX, ASM330LHH, Sensor HAL, or a vehicle.

## Results bound to the implementation commit

| Check | Command | Result |
|---|---|---|
| Python 3.10 runtime and simulated sysfs | `/tmp/imu-collector-python/cpython-3.10.15-linux-x86_64-gnu/bin/python3.10 -m unittest discover -s tests -p 'test_collector_c1.py' -v` | PASS, 15 tests |
| Project Python runtime | `.venv/bin/python -m pytest -q tests/test_collector_c1.py` (Python 3.11.18) | PASS, 15 tests |
| Static lint | `.venv/bin/ruff check collector tests/test_collector_c1.py scripts/build_imu_collector.py` | PASS |
| Formatting | `.venv/bin/ruff format --check collector tests/test_collector_c1.py scripts/build_imu_collector.py` | PASS, 11 files formatted |
| MAEF registry validation | `/tmp/maef-0.2.3-venv/bin/maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md` | VALID, exit 0 |
| Python 3.10 zipapp build and isolated startup | Build `dist` bundle, then `python3.10 -S imu-collector.pyz version` and `--help` | PASS; `-S` disables site packages |
| Diff whitespace check | `git diff --check` | PASS |

Covered cases include changed IIO indexes, ACC/GYRO/TEMP discovery, missing scan/channel attributes, injected permission denial and fail-closed capture, raw parse/read errors as gaps, scale/offset conversion and unavailable conversion, temperature conversion, mirror/unknown path refusal, sample interval diagnostics, CSV/JSON output and integrity hash, no-overwrite behavior, write failure, explicit `simulated` labeling, bounded sample count, and descriptor release after repeated reads.

The zipapp built from this source was `/tmp/imu-collector-c1.pyz`, SHA-256 `3fb2d18e6a238dae5fdd754b9648e47250a099fa09a5e2b129ec6efb1dbd9818`. The user-provided target facts (aarch64, Linux 5.15.170, Python 3.10.15, glibc 2.35, no compiler) justify the selected packaging route but were not independently probed by this agent.

## Remaining gates and limits

- These checks validate software behavior against synthetic sysfs only. They do not prove TBOX execution, actual IIO permissions, device identity, live conversion freshness, actual sampling frequency, ACC/GYRO synchronization, or hardware signal quality.
- Independent technical review and GitHub CI for the new PR head are pending. PR #38 remains the delivery vehicle; its earlier CI result does not cover this implementation commit.
- C1 is not formally accepted or integrated. REQ-IMU-045 stays `APPROVED`; C2–C4 remain planned and unimplemented.
