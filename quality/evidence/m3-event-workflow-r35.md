# M3 event analysis local evidence

Recorded 2026-12-05 on branch `feat/m3-event-baseline`, implementation commit `77089b2d891480ee9a231c33b33ec8a54917976e`.

## Environment and results

- Python `3.12.14`; project virtualenv and installed project dependencies.
- `QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q`: **126 passed**, exit 0 (`3.67s`). This is one full repository run after the latest M3 code change, including API, CLI, GUI, historical M1/M2 and regression tests.
- `.venv/bin/ruff check src tests`: passed, exit 0.
- `git diff --check`: passed, exit 0.
- `/tmp/maef-0.2.0-venv/bin/maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md`: `VALID`, 43 requirements, 0 issues, process exit 0. Exact JSON output is [m3-event-requirement-check.json](m3-event-requirement-check.json); the checker explicitly does not validate evidence content or certify product acceptance.

## M3 coverage in this build

- Robust initial baseline uses per-axis median and median + `k × 1.4826 × MAD` vector-deviation gate; caller-tunable floor, baseline/RMS windows and release hysteresis; baseline updates freeze during events and release confirmation.
- Event start/end and duration use recorded timestamps; synthetic references cover multiple noise levels, initial quiet-window exclusion, baseline drift/freeze, isolated spikes, pulse merging/splitting, irregular timestamps and end-of-record closure.
- Optional caller-supplied contiguous intensity bins remain in the analysis unit. No mg bins are silently selected; uncalibrated grades remain `unclassified` and uncertainty remains `not_estimated`.
- Experimental morphology rules include a deterministic periodic signal and independent 6 Hz dominant-frequency reference; short transients use the morphology-only label `short_transient_high_crest`; the GUI identifies all rule labels as experimental. Unsupported/ambiguous waveforms stay `unknown`. Behavior inference always stays `unknown/not_inferred`; no collision accuracy is claimed.
- CLI and Qt offscreen GUI tests cover event results, source fingerprint, raw waveform/time bounds, semantic-field separation, GUI event rows, start/end markers, selection/playhead navigation, full event-parameter controls, stale-report invalidation, elapsed-time-weighted RMS and morphology-only transient labels. The CLI also verifies report-file parity and that source CSV bytes remain unchanged.

## Scope and remaining evidence

These results verify software behavior against reproducible synthetic signals and hand-computed references. They do not establish real vehicle/install noise performance, false/missed event rate, threshold validity, event morphology accuracy, sensor/installation intensity calibration or estimated uncertainty. No real event dataset was collected or represented as measured. Windows/macOS hardware and native-dialog acceptance remain deferred. REQ-IMU-019–024 are recorded `IMPLEMENTED`, not `VERIFIED`; the MAEF check does not change that distinction.

The GitHub pull request, independent review, CI and merge evidence are pending at the time this local evidence was recorded and will be read from the live PR before integration.
