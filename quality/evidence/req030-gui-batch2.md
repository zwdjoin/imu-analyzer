# REQ-IMU-030 desktop workflow, batch 2 validation

## Scope and provenance

- Authorized under `IMU Analyzer 人工标注与评估可视化持续研发授权` (2026-12-20), continuing the approved second UI batch in the existing desktop app.
- Batch 2 product base: main after PR #57, `3c036542f2241ac7ce47b62a5c258f61d25d94f3`.
- Isolated branch/worktree: `feature/req030-evaluation-ui`, `/workspace/imu-analyzer-evaluation-ui`; first-batch and prior work branches remain separate.
- MAEF candidate remains isolated at 0.3.29, commit `769783e379f06f546958e797255659c69088f005`; formal 0.3.16 configuration and progress revision 100 were not migrated.

## Implemented in this batch

- Enabled the evaluation tab in the existing MainWindow dataset dock. Source/sidecar/fingerprint and archive validation plus the existing deterministic evaluator run on the existing QThread worker pattern.
- Displays selected sample metrics, full archive hash, algorithm version/configuration, effective and excluded duration, signed/absolute start/end timing percentiles, and independent `simulated`, `measured`, `unspecified` strata. Zero denominators render as `N/A`.
- Lists FN labels, unscored annotations, every detection and its existing matched/duplicate/false-positive/out-of-scored-scope status. In evaluation mode, manual annotations and evaluator events overlay the loaded ACC waveform; a table row moves the existing selection to the event.
- Exports the complete CLI-compatible report through the shared no-overwrite `write_evaluation_report` API. No evaluator, matching, detection or persistence semantics were changed.
- Background results are bound to selected workspace/version/archive hash/sample/source root; stale tasks are discarded. Failed revalidation clears cached display results. Changing the source root clears the displayed/exportable report and invalidates its context.

## Validation evidence

- Full project command: `PYTHONPATH=.:src:collector:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages QT_QPA_PLATFORM=offscreen /tmp/imu-analyzer-req030-venv/bin/python -m pytest -q`.
  Result: **398 passed, 43 subtests passed**, one third-party pytest deprecation warning, 12.91 s.
- Focused UI/workspace/dataset test set: `tests/test_dataset_ui.py tests/test_dataset_workspace.py tests/test_dataset.py`: **28 passed**.
- End-to-end GUI test creates a simulated dataset, evaluates asynchronously, compares TP/FP/FN, precision/recall/F1, FP/hour, matches and detection outcomes with the CLI JSON, and exports the report.
- UI state test covers FN and unscored rows, TP/duplicate/FP/out-of-scope statuses, result overlays and locating the ACC interval from a selected row.
- `ruff check src tests collector scripts/build_imu_collector.py`: passed. `git diff --check`: passed.
- Candidate MAEF `requirement check --registry docs/PRODUCT_REQUIREMENTS.md`: VALID, exit 0; REQ-IMU-030 remains APPROVED and product acceptance NOT_ASSESSED.
- Qt offscreen interaction only; native desktop/file-dialog and Windows/macOS acceptance are not claimed. All dataset values used by these tests are synthetic; no real data/hardware/vehicle operations or performance claims.
- Resource telemetry not available from the candidate environment and remains UNKNOWN. No new MAEF defect reproduced.

## Integration

PR #58 is open; a review finding about stale reports after changing the source root was fixed and covered by a regression test. CI and a new final-head review are pending. Merge evidence will be recorded from live GitHub state after integration. This local evidence is not a claim of main integration.
