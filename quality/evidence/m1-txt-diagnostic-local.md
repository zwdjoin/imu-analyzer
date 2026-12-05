# M1 TXT format diagnostic local validation

- Baseline: latest main / PR #19 merge `975786f3a88b8609c84447239f75aca83579d9a0`.
- Behavior: `.txt` and `.TXT` paths are rejected before parsing with an explicit message that only the documented CSV schema is supported and no TXT layout is defined. GUI/CLI receive the same `CsvFormatError` text.
- Targeted regression: `QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_data_core.py` — 21 passed.
- Full regression: `QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q` — 89 passed.
- Ruff: `.venv/bin/ruff check src tests` passed.
- Whitespace: `git diff --check` passed.
- MAEF requirement registry: `maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md` — VALID, 43 requirements, 0 issues, process exit 0.
- Independent read-only review by `/root/m1-acceptance_review`: no blockers; the reviewer confirmed the extension handling, unchanged CSV path and CLI/GUI diagnostic. The reviewer did not run tests or edit files.
- This closes the documented M1 format-diagnostic implementation gap; it does not define or import a TXT schema and is not a separate formal product acceptance.
- PR #20: final head `09ba2e5d589329c23128ff7898e5b5bbc21ed19a`, merge `ffa8146f20e165fca1f763df762b034ba9680fdc`; Actions run `47497508889` Python 3.11/3.12 SUCCESS. Independent review record: https://github.com/zwdjoin/imu-analyzer/pull/20#issuecomment-7434649267.
