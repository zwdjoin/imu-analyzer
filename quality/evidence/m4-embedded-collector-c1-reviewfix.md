# C1 independent review fixes and revalidation

- Fixed implementation commit: `c46ce02cafe70dc53315f06476d0fdcc17c7c5b3`.
- Parent implementation reviewed: `8b05e2f72c72e115860e2e70d784eab4a008c0f0`, parent `275c39c1b497a4a696225a94d30bed0a1eec29e2`.
- Independent reviewer: `/root/review_m4_hw01`, read-only review.

## Review findings and response

1. **Blocking:** JSON/CSV was written directly to the final path, so interruption could leave a partial recording while the CLI claimed nothing was published. Fixed by writing unique same-directory temporary files, fsyncing, publishing each final path with no-overwrite atomic hard links, and publishing the metadata sidecar last as the completion marker. Python `KeyboardInterrupt` cleans up owned temporaries and any files published by that invocation. A regression test writes partial JSON bytes then interrupts and verifies no final output or temp file remains.
2. **Nonblocking:** converting an extremely large raw integer to floating point could raise `OverflowError`. Fixed by recording a gap for that sensor attempt; a 401-digit raw fixture verifies the behavior.
3. **Hardware limitation:** a selected path/name containing `mirror` is rejected, but software cannot prove a same-named configured device is the primary or unowned. C1 requires the operator to verify the selected path from the target inspection output. No real device was accessed.

## Revalidation bound to fixed implementation commit

| Check | Command | Result |
|---|---|---|
| Python 3.10.15 simulated sysfs suite | `/tmp/imu-collector-python/cpython-3.10.15-linux-x86_64-gnu/bin/python3.10 -m unittest discover -s tests -p 'test_collector_c1.py' -v` | PASS, 17 tests |
| Project Python 3.11.18 suite | `.venv/bin/python -m pytest -q tests/test_collector_c1.py` | PASS, 17 tests |
| Ruff and formatting | `.venv/bin/ruff check collector tests/test_collector_c1.py scripts/build_imu_collector.py`; `ruff format --check` on the same paths | PASS |
| Zipapp | Built with Python 3.10.15; `python3.10 -S /tmp/imu-collector-c1-fix.pyz version` and `--help` | PASS; no site packages |
| Whitespace | `git diff --check` | PASS |

The fixed zipapp SHA-256 is `d791b3d6393ba0539092148f6eae5740d86c6df7ddb8cea74cce32afe3b19755`. All fixtures used temporary directories; no TBOX, actual `/sys/bus/iio/devices`, IMU, HAL, or vehicle was accessed. GitHub CI and independent review for the final PR head remain separate pending gates; this local test evidence is not hardware acceptance.
