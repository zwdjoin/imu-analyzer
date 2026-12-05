# M2 analysis workflow local verification

- Code commit: `fa7f894f0a2dda569b9f3e84241332753d972572`; based on merged main `e8719e7f7123a3c731289f223483357bcdf505e4`.
- Full suite: `.venv/bin/pytest -q` — 72 passed, exit 0.
- Lint: `.venv/bin/ruff check src tests` — all checks passed, exit 0.
- Whitespace: `git diff --check` — clean, exit 0.
- Requirements: `maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md` — VALID, 43 requirements, 0 issues, process exit 0; complete output is in `quality/evidence/m2-analysis-workflow-requirement-check.txt`.
- Regression scope includes CLI/GUI calibrated and resampled workflows, matching GUI/CLI ACC time and spectral values, raw/filtered PSD and STFT display, JSON report provenance, report and CSV overwrite protection, invalid JSON parameter rejection, irregular sampling resampling, custom bands, sensor-switch selection bounds, and source-Nyquist limits across FFT, Welch PSD, STFT, coherence, and band energy.
- This is local implementation evidence only. The PR head CI and merged integration evidence are pending; no formal REQ-IMU-018 acceptance is claimed.
