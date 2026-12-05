# M1 performance measurement clean-path reproduction

- After review, removed `/tmp/imu-analyzer-perf-clean` and reran the documented generation command with a new output file.
- The script created the missing parent directory, generated the expected 100,020 ACC and 49,980 GYRO samples, and produced the same CSV SHA-256 recorded in `m1-performance-baseline.md`.
- The follow-up measurement completed successfully. Its raw output is `quality/evidence/m1-performance-reproduction-run.json`; observed values were import 2.092 s, full ACC statistics 0.0039 s, GUI initialization 0.402 s, ten selection updates median 0.117 s / linear p95 0.219 s / max 0.289 s, peak RSS 228,999,168 bytes.
- Ruff on `quality/evidence/measure_m1_performance.py` and `git diff --check` passed.
- The variance from the baseline measurement reinforces that these are one-off Cloud observations, not performance limits. No pass/fail threshold was defined.
