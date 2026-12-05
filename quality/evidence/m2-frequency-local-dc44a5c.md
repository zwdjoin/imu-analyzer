# REQ-IMU-016 spectral analysis validation

- Source commit: dc44a5c482b9acbec3f0409ae001f49854b965bb.
- Targeted command: QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_spectral.py — 11 passed, exit code 0.
- Full command: QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q — 63 passed, exit code 0.
- Lint: .venv/bin/ruff check src tests — all checks passed, exit code 0.
- Whitespace: git diff --check — clean, exit code 0.
- New review regressions: a Nyquist-only alternating signal retains total Welch power and highest-band energy at 1; short single-segment records explicitly return undefined coherence instead of degenerate all-one estimates.
- Other coverage: bin-centered FFT amplitude/DC/Nyquist; known sinusoid PSD and band energy; STFT frame/time/frequency; multi-segment coherence and axis correlation; Nyquist clipping; irregular-clock rejection; invalid parameters; constant-channel undefined values; unit metadata.
- The independent review of prior head b9ff1f3 found the Nyquist integration and single-segment coherence defects. They were corrected in this commit with explicit regressions. CI and final-head independent re-review are pending.
- This is implementation evidence only; no formal REQ-IMU-016 acceptance is claimed.
