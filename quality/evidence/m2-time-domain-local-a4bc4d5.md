# REQ-IMU-015 time-domain feature local validation

- Source commit: a4bc4d502c2437c4f8d8ff004d0217d8aa665ae9.
- Targeted command: QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_time_domain.py — 10 passed, exit code 0.
- Full command: QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q — 52 passed, exit code 0.
- Lint: .venv/bin/ruff check src tests — all checks passed, exit code 0.
- Whitespace: git diff --check — clean, exit code 0.
- Coverage: irregular-time polynomial jerk reference and standardized m/s^3 jerk units; Peak/RMS/crest/Pearson kurtosis; prominence-filtered peak count; sustained 10% decay; nonuniform trapezoidal energy ratios; zero-signal undefined values; inclusive selection and minimum sample count; independent ACC/GYRO clocks; deg/s and rad/s quaternion integration; unsupported gyro-unit status; explicitly aligned dynamic acceleration and misalignment rejection.
- An earlier test-only run exposed two incorrect expected values in the independent test reference (not a code regression); the reference calculations were corrected and the expanded focused set and full suite passed.
- CI and independent review for a PR head are pending. This is implementation evidence only, not integration or formal REQ-IMU-015 acceptance.
