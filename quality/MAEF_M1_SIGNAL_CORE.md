# M1 signal core evidence

- Task: `M1-SIGNAL-CORE` under MAEF, leased by `codex-cloud` with token 1.
- Requirement: first runnable data workflow from product requirements, architecture, and MVP acceptance baseline.
- Scope: immutable six-axis model with independent sensor clocks, six seeded simulator scenarios, CSV plus JSON metadata import/export, raw interval statistics, CLI simulation/import/statistics, and a desktop plotting workflow.
- Validation: `QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q` passed 12 tests. `.venv/bin/ruff check src tests` passed. Manual CLI smoke created a periodic CSV with 10 ACC / 8 GYRO samples in 0.20 s and returned parseable JSON statistics in 0.16 s. A 60 s, 1667/833 Hz background recording exported 100,020 ACC / 49,980 GYRO samples to a 12 MB CSV in 0.72 s; import and full-resolution statistics completed in 1.37 s. CLI reports exit code 2 for a missing input file. PySide6 offscreen GUI tests verify window display, real plot data, sensor switching, and units. Windows/macOS desktop behavior remains unverified.
- Data semantics: timestamps are strictly increasing per sensor. Channel values are finite but need not be monotonic. CSV v1 has fixed columns. For unequal sample counts the trailing row may omit one entire sensor's time and three values. Partial sensor groups are rejected. Sidecars preserve explicit units, source, and string metadata.
- Current limitation: playback and editable/custom CSV units at file load are not implemented. Missing sidecar uses SI defaults for acceleration and `deg/s` for angular velocity. Supported unit strings are preserved as provided in a sidecar.
- Git: feature branch `feat/m1-signal-data-core`; integration is pending review and CI.
