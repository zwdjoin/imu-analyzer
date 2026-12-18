# REQ-IMU-030 desktop workflow, batch 1 validation

## Scope and provenance

- User authorization: `IMU Analyzer 人工标注与评估可视化持续研发授权` (2026-12-20), two continuous UI batches in the existing desktop application; no independent app, hardware use, new REQ-031/032, M6, UIM, or formal MAEF change.
- Product base: remote `main` `4e33213833e065168bc28f00cee10dc3928aac74`.
- Development branch: `feature/req030-annotation-ui`, separate worktree `/workspace/imu-analyzer-annotation-ui`. The prior `/workspace/imu-analyzer` work branch was not changed.
- MAEF candidate remains isolated at version 0.3.29, commit `769783e379f06f546958e797255659c69088f005`; formal 0.3.16 configuration and progress revision 100 were not migrated or modified.

## Implemented in this batch

- Public validated ZIP snapshot reader plus `dataset_workspace` directory scanner/coordinator. A workspace must contain one contiguous lineage with matching parent hashes; ambiguous, missing, duplicate, malformed, symlink, and stale-parent states fail closed.
- Existing `MainWindow` has an optional right-side dock for separate dataset/source directory selection, version and sample browsing, source verification, source recording load, precise ACC interval selection, labels/status/pseudonym/basis/revision reason, active/history annotation display and immutable version append.
- Human annotation view hides existing detector results. Unreviewed gaps remain visual-only; `unknown`, `disputed`, `unjudgeable`, `unlabeled`, reviewed negative and reviewed intervals are distinguishable. GYRO is context only and disables annotation writes.
- Saves reuse existing dataset API and exclusive archive publication. Each save checks the latest workspace tip, expected parent hash, source integrity and destination. No source recording, sidecar or parent archive is changed.

## Validation evidence

- Full project pytest, including existing Collector tests, dataset tests, offscreen Qt GUI tests and the new workspace/UI tests:
  `PYTHONPATH=.:src:collector:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages QT_QPA_PLATFORM=offscreen /tmp/imu-analyzer-req030-venv/bin/python -m pytest -q`
  Result: **394 passed, 43 subtests passed**, one third-party pytest deprecation warning, 11.88 s. The runtime site-packages path above was used because the task venv does not include inherited `typing_extensions`.
- Focused subset `tests/test_dataset.py tests/test_dataset_workspace.py tests/test_dataset_ui.py tests/test_events_gui.py`: **24 passed** after adding the sample-switch clearing regression; this subset covers dataset API, workspace, panel, sample switching, annotation revisions and GUI mode separation.
- Ruff check for all changed Python source/test files: **passed**.
- MAEF candidate `requirement check --registry docs/PRODUCT_REQUIREMENTS.md`: **VALID**, exit 0, 45 requirements; REQ-IMU-030 remains `APPROVED` and product acceptance `NOT_ASSESSED`.
- GUI validation is Qt offscreen widget interaction: open dock, verify detector suppression, sensor switching, asynchronous source check/load, interval edits, append and supersedes revision. It is not a native desktop/file-dialog or Windows/macOS acceptance claim.
- No real data, real hardware, vehicle, TBOX, IIO, HAL or capture operations were performed. No MAEF progress or resource telemetry was changed/read for this batch; candidate native Skill loading, model identity and unexposed resource measurements remain UNKNOWN.

## Integration

Product PR, final PR head review, CI, merge SHA and main integration evidence will be recorded from GitHub after creation and merge. This local evidence is not a claim of main integration.
