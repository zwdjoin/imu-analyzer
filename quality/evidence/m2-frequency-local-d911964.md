# REQ-IMU-016 spectral analysis local validation

- Source commit: d9119649b73ed69e831fbeba688fb72201ff4f40.
- Targeted command: QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_spectral.py — 9 passed, exit code 0.
- Full command: QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q — 61 passed, exit code 0.
- Lint: .venv/bin/ruff check src tests — all checks passed, exit code 0.
- Whitespace: git diff --check — clean, exit code 0.
- Coverage: bin-centered FFT amplitude/DC/Nyquist; integrated Welch PSD against sinusoid power; PSD band energy; STFT frame shape/time/frequency; pairwise coherence and axis correlation; Nyquist clipping of candidate bands; irregular-clock rejection; invalid window/segment/overlap; undefined constant-channel correlation/coherence and no false dominant AC tone.
- CI and independent review for the final PR head are pending. Implementation evidence only; no formal REQ-IMU-016 acceptance is claimed.
