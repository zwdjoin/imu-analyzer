# M2-013 multi-pose calibration fit local validation

- Baseline: latest main / PR #17 merge `3b0b5a7f13b85a54087409bd8bfcb229b3448999`.
- Target implementation: multi-pose affine calibration fit from caller-provided static-pose means and known reference vectors; unit-bound loadable calibration bundle with recomputable residual diagnostics.
- Targeted tests: `.venv/bin/pytest -q tests/test_calibration.py tests/test_calibration_fit_cli.py` — 21 passed.
- Full regression: `.venv/bin/pytest -q` — 87 passed.
- Lint: `.venv/bin/ruff check src tests` — passed.
- Whitespace: `git diff --check` — passed.
- MAEF registry: `maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md` — `VALID`, 43 requirements, 0 issues, process exit 0.
- MAEF progress: revision 23 `VALID`; current task `M2-CALIBRATION-FIT-013` was advanced through official task `verify` after local evidence.
- Synthetic six-face exact-fit evidence validates recovered bias, transform direction, residuals, and output-unit labeling. No real calibration set is available; this does not constitute product acceptance or a VERIFIED requirement.
- Known scope limit: no temperature channel exists, so temperature compensation remains unimplemented. Full-scale range and pose stability are not inferred.
- Independent technical review and PR CI are pending and must be recorded after completion on the exact final head.
