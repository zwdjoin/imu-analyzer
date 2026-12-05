# M2-013 explicit temperature compensation local validation

- Implementation commit: `d37152327e3196bc9445776c801d5fe33253de47`.
- Baseline: PR #18 merge `c7a1d567c001d05f2931d2236386824cd7b1b5ac`.
- Slice: fit a linear sensor-input bias coefficient against explicit pose temperature and reference temperature; apply a loadable calibration only with a caller-supplied finite recording temperature in CLI or GUI.
- Targeted calibration and workflow tests: 31 passed (`tests/test_calibration.py`, `tests/test_calibration_fit_cli.py`, `tests/test_analysis_workflow.py`).
- Full regression: 89 passed.
- Ruff: `.venv/bin/ruff check src tests` passed.
- Whitespace: `git diff --check` passed.
- MAEF requirement registry: `maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md` — VALID, 43 requirements, 0 issues, process exit 0.
- Synthetic two-temperature six-face pose fixture recovers the exact known bias, transform and input-unit temperature coefficient; CLI bundle reload and residual diagnostics are checked. CLI rejects omitted/invalid temperature; GUI and CLI record explicit temperature and produce matching analysis results.
- Independent read-only review by `/root/m1_acceptance_review`: no P1/P2 blockers after fixing the thermal diagnostic minimum sample count; the reviewer did not run tests or edit files. The final review covered commit `d37152327e3196bc9445776c801d5fe33253de47`; this is not a GitHub account approval.
- This supports a constant caller-provided temperature for one analyzed recording. It does not acquire or interpolate a temperature time series. Real device drift and cross-temperature calibration accuracy remain unverified; REQ-IMU-013 stays IMPLEMENTED.
- PR #18 integration is recorded separately in `quality/evidence/m2-pr18-integration-e8c5212.md`; this slice's CI and PR integration are pending.
