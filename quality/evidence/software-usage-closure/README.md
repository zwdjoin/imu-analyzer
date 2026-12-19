# IMU Analyzer software usage closure evidence

## Baseline and scope

- Product baseline: `main` at `49c41ae43a5da199496917cdee77e78e37d88d93` (PR #60).
- Validation branch: `test/software-usage-closure`.
- All generated recordings are explicitly simulated. No hardware, HAL, vehicle, or measured samples were used.
- The MAEF installation was not upgraded or modified.
- REQ-IMU-030 remains `APPROVED`; this verification does not change formal product acceptance.

## Actual GUI operation

The PySide6 application was started on the cloud Xfce/X11 desktop. The interactive session generated a seeded simulator recording, navigated realtime/history/analysis/dataset workspaces, ran selection analysis, dragged the ACC time selection, and exercised playback and pause. The drag changed the analyzed ACC interval from the full 1,000 samples to 891 samples / 8.9 seconds. Playback state changed from Play enabled / Pause disabled to Play disabled / Pause enabled; pause restored the Play state and held the playhead.

The GUI workflow runner opened a disposable copy of the existing simulated dataset. Through the actual `MainWindow` and `DatasetWorkflowPanel`, it loaded and integrity-checked the first sample, revised a reviewed `no_event` annotation while preserving its label/interval/status, imported a second seeded `STILL` recording, manually reviewed its full interval as simulated `no_event`, and saved immutable versions. It then reloaded and reverified the data, ran the detector and evaluator, exported the report through the GUI export action, and selected a detected event row. The shared waveform selection changed from `[0.0, 19.99]` to `[2.0, 2.16]` seconds.

GUI report: [`gui-evaluation-v17.json`](gui-evaluation-v17.json). A separate call to the existing `evaluate_dataset` API returned identical per-sample TP/FP/FN, duplicate trigger, Precision, Recall, and F1 values. The second sample had zero events, so Precision/Recall/F1 were correctly `N/A` (`null`).

| Simulated sample | TP | FP | FN | Duplicate FP | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `SIM-DEMO-001` | 2 | 2 | 1 | 1 | 0.5000 | 0.6667 | 0.5714 |
| `SIM-DEMO-002` | 0 | 0 | 0 | 0 | N/A | N/A | N/A |

These figures validate workflow and deterministic evaluation only; they are not real collision detection accuracy.

## Screenshots

All screenshots are Qt `QWidget.grab()` captures from actual application windows in the cloud X11 session. The requested 1280×720, 1366×768, and 1920×1080 renders were captured. A separate screenshot run reported the Xfce window manager clamped the requested 1366×768 top-level window to 1180×812; the 1366×768 evaluation screenshot is the captured widget render and is not a claim that a physical monitor of that size was tested.

- [Realtime, 1366×768](desktop-after-fix/realtime-1366x768.png)
- [History, 1366×768](desktop-after-fix/history-1366x768.png)
- [Signal analysis, 1366×768](desktop-after-fix/analysis-1366x768.png)
- [Events, 1366×768](desktop-after-fix/events-1366x768.png)
- [Dataset and annotations, 1366×768](desktop-after-fix/dataset-annotation-1366x768.png)
- [Realtime, 1280×720](desktop-after-fix/realtime-1280x720.png)
- [Realtime, 1920×1080](desktop-after-fix/realtime-1920x1080.png)
- [Dataset evaluation and event location, 1366×768](gui-evaluation-report-location-1366x768.png)

## Interaction checks and limits

- ACC selection drag through live desktop input changed the selected sample count; selection metrics updated.
- Play and pause buttons and state transitions were observed in the actual desktop application.
- Event location updated the shared ACC waveform selection to the detected interval.
- A Qt-generated wheel event changed the plot view range; a right-drag zoom changed its scale; a left-drag pan on the GYRO plot shifted its time range without changing its span. A physical mouse-wheel gesture could not be confirmed through the desktop input adapter, so the Qt event-path verification is separate from physical-device acceptance.
- ACC and GYRO keep independent time bases. The playhead is applied only where its timestamp lies inside each sensor's bounds; no clock synchronization assumption was added.
- The app cleared prior sample waveforms and enabled states on sample changes in targeted regression tests. A stale inspector status string was found and fixed; it now reads `No recording loaded.` when the dataset sample is cleared.
- CUA scroll wheel injection did not visibly change the plot range. The plot's Qt wheel handler was separately verified with a real `QWheelEvent` delivered to the PySide6 plot viewport.

## Targeted tests

```text
PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest -q \
  tests/test_dataset_ui.py tests/test_ui_shell.py tests/test_analysis_workflow.py
19 passed in 11.36s
ruff check src/imu_analyzer/ui.py tests/test_dataset_ui.py: passed
git diff --check: passed
```

The prior 398-item full regression was not repeated. The code change is limited to clearing stale UI status during sample invalidation; targeted dataset, shell, and analysis tests were rerun.

## Performance diagnostic baseline

Seed `20261220`; single run at each size; Python 3.12.14; Linux cloud; analysis/plot update timed with offscreen Qt; wall times in seconds. These are diagnostic baselines, not service-level guarantees.

| Total samples (ACC + GYRO) | JSON size | Generate | JSON save | JSON load | Qt plot update | Analysis | Peak RSS |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1,000 | 95,963 B | 0.0008 | 0.0057 | 0.0022 | 0.0633 | 0.0195 | 234 MiB |
| 10,000 | 959,890 B | 0.0026 | 0.1040 | 0.0250 | 0.1369 | 0.0322 | 240 MiB |
| 99,999 | 9,690,445 B | 0.0281 | 0.4479 | 0.1392 | 0.3911 | 0.2513 | 298 MiB |

The measured process CPU time for the complete three-size run was 4.14 seconds. Peak RSS is cumulative and includes Python, Qt, and earlier test sizes. The independent live GUI process was observed around 229 MiB RSS during desktop use. Offscreen plot timing does not include compositor or physical mouse latency.

Raw data: [`baseline.json`](baseline.json). The dataset manifest is version 17 with archive SHA-256 `13303b94db5bb825da702dcc345e377cfd1e9004466c6fef717acd3a25b10de8`.

## Real IMU data readiness plan

Before collecting measured recordings:

1. Obtain written authorization for the device, location, operators, and intended data use; use a non-vehicle bench fixture unless vehicle testing is separately authorized.
2. Record device model/serial pseudonym, firmware, mounting, sensor ranges, sample rates, calibration state, UTC start/stop, operator pseudonym, and acquisition software version. Keep unknown values explicitly unknown.
3. Check clipping, timestamp monotonicity/jitter, missing samples, ACC/GYRO independent clocks, orientation, warm-up, and stationary noise before labeling; preserve originals read-only with hashes and sidecars.
4. Create a versioned dataset workspace; independently review the initial quiet baseline as `reviewed no_event`. Mark intervals `unknown`, `disputed`, or `unjudgeable` when evidence is insufficient; do not infer ground truth from detector output.
5. Use two independent annotators for event windows and boundaries, adjudicate disagreements, and retain pseudonyms, evidence basis, and superseding history.
6. Freeze a subject/session-separated development and holdout split before tuning. Agree on event-level matching tolerance, minimum coverage, TP/FP/FN, duplicate triggers, Precision/Recall/F1, FP/hour, start/end timing error, source strata, and confidence intervals before measuring performance.
7. Validate sidecars, fingerprints, parent hash chain, source integrity, and detector configuration; run the same frozen dataset through GUI and CLI; publish only measured-data results with provenance and limitations.

No real data, thresholds, or performance acceptance criteria were set in this task.
