# IMU Analyzer

Cross-platform six-axis inertial sensor recording and analysis software, including support for generic devices such as ST ASM330 series sensors.

## Ubuntu Local Validation Edition 0.1

This local workflow uses the existing M1–M4 software and does not need an IMU device, TBOX, or Android container. It does not infer gravity direction or collision behavior. Simulated scenarios are software fixtures and cannot establish real-world detection accuracy.

Ubuntu 24.04 or newer provides a suitable Python 3.11+ runtime with `python3-venv` and pip. On Ubuntu 22.04, first provide Python 3.11+ and its matching `venv` module, then run the same script. Install and launch the GUI on Ubuntu 24.04+ with:

```bash
sudo apt update
sudo apt install python3 python3-venv python3-pip
./scripts/run_local_validation.sh
```

The script creates `.venv`, installs the repository, and starts the GUI. To launch it later, run `.venv/bin/imu-analyzer-gui`; CLI commands use `.venv/bin/imu-analyzer`. For a shell environment, install with `python3 -m venv .venv && .venv/bin/python -m pip install -e '.[test]'`.

Generate repeatable six-axis data in versioned JSON or CSV. The supported task scenarios are `still`, `gentle-tap`, `spaced-taps`, `periodic-vibration`, `irregular-vibration`, `slow-motion-rotation`, `mixed-vibration`, and `transient-impact-{low,medium,high}`. The legacy `background`, `light_vibration`, `impact`, `periodic`, `random_vibration`, and `low_frequency` names remain available.

```bash
.venv/bin/imu-analyzer simulate still.json --scenario still --duration 30 --seed 123
.venv/bin/imu-analyzer simulate tap.csv --scenario gentle-tap --duration 10 --seed 123 \
  --acc-rate 100 --gyro-rate 80 --acc-noise 0.003 --gyro-noise 0.2 --event-amplitude 0.35
.venv/bin/imu-analyzer analyze tap.csv --features --spectrum --events --report analysis.json
.venv/bin/imu-analyzer diagnose tap.csv --format text
.venv/bin/imu-analyzer diagnose tap.csv --format markdown --output diagnostic.md
.venv/bin/imu-analyzer validate --scenario all --seed 123 --output-dir first-run
```

`validate` writes one simulated JSON recording per scenario and confirms seeded reproducibility. Its event counts are exploratory software outputs; it does not calculate accuracy without independent labels. Use `diagnose` on your own CSV/JSON recording to check timestamps, independent ACC/GYRO clocks, rates, jitter, temperature coverage, file SHA-256, provenance, warnings and event summaries. Unknown or missing source declarations stay `unspecified`; measured inputs require an explicit source declaration and verification basis. Invalid rows, non-finite values, duplicate timestamps and unsupported schemas are rejected without sample repair or synthesis. A short text report can be copied directly into a ChatGPT conversation; remove identifying information before sharing if needed.

In the GUI, select a scenario and seed, set duration, sample rates, noise, event amplitude/count and tone frequency, then generate. The same window loads CSV/JSON, displays the ACC/GYRO traces and sampling quality, supports selection/playback/event navigation, and exports raw data, analysis JSON and diagnostic text/Markdown/JSON. Imported real CSV data remains only a user-supplied measurement; importing it does not verify its physical source or indicate successful hardware acceptance.

## Current M1 workflow

Python 3.11 or newer is required. Install the project and its test tools with:

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
python -m pip install -e ".[test]"
```

Generate a deterministic CSV sample and calculate raw per-axis statistics:

```bash
imu-analyzer simulate sample.csv --seed 42 --scenario periodic
imu-analyzer analyze sample.csv --start 0.2 --end 0.8
```

The `simulate` command supports `background`, `light_vibration`, `impact`, `periodic`, `random_vibration`, and `low_frequency`. Its CSV stores separate acceleration and angular-velocity timestamps. If their sample counts differ, trailing unmatched clock fields are empty. The adjacent `.csv.json` sidecar stores source, units, and metadata. The importer requires all six channels, rejects malformed rows and invalid timestamps, and reports units as SI acceleration (`m/s^2`) and angular velocity (`deg/s`) when no sidecar exists.

`analyze` writes JSON with inclusive time bounds, `Peak = max(abs(x))`, raw `RMS = sqrt(mean(x²))`, sample count, and the actual duration between selected samples. Raw samples are immutable. Statistics do not subtract static gravity or bias.

Run tests and lint with:

```bash
python -m pytest
ruff check src tests
```

Open the graphical workflow with `imu-analyzer gui` or the `imu-analyzer-gui` entry point. The window can load a CSV, generate a repeatable sample, switch between three acceleration and angular velocity axes, zoom and pan the source time axis, select an inclusive interval, inspect raw Peak/RMS and save the unchanged recording. Plot downsampling is enabled for display, while statistics use full-resolution samples.

M1 recording playback is implemented with a shared time cursor, Play/Pause controls, and seeking across the recording time range. Automated offscreen GUI tests cover source timestamps, sensor switching, seek, playback, pause, and opening/saving/reloading a CSV with unchanged samples and metadata. Real Windows/macOS desktop acceptance and native file-dialog behavior remain pending. The [product requirements](docs/PRODUCT_REQUIREMENTS.md) file is the single formal requirements record; historical source notes remain in [REQUIREMENT_SOURCES](docs/REQUIREMENT_SOURCES.md). See [acceptance criteria](docs/MVP_ACCEPTANCE.md) and [handover](HANDOVER.md).

## M2 signal analysis workflow

`analyze` can add time-domain features, FFT/Welch PSD/STFT, an explicit calibration bundle, optional uniform resampling, and a filtered comparison to the raw statistics. A JSON report includes the selected raw and derived waveforms, analysis settings, units, result arrays, and report/analysis contract versions. For example:

```bash
imu-analyzer analyze sample.csv \
  --calibration calibration.json \
  --resample-rate 100 \
  --features --spectrum \
  --filter lowpass --cutoff 20 \
  --bands 'low=0,5;vibration=5,20' \
  --window hann --nperseg 128 --noverlap 64 \
  --report analysis.json
```

Fit a three-axis affine calibration from caller-prepared static-pose means and known reference vectors:

```bash
imu-analyzer fit-calibration pose-means.json calibration.json
```

The input JSON has `sensor` (`acceleration` or `angular_velocity`), `input_unit`, output `unit`, a human-readable `reference`, `measured_means` and matching `expected_vectors`, each an array of three-value vectors. Four or more non-coplanar pose means fit bias and a 3×3 transform. To fit thermal bias drift, also supply one `temperatures_c` value per pose and `reference_temperature_c`; the augmented pose/temperature design must be full rank. The output is directly loadable by `--calibration` or the GUI, checks incoming units, labels calibrated values in the output unit, and retains per-pose residuals and fit diagnostics. For a thermal bundle, pass `--temperature-c` for a constant recording temperature, or `--temperature-csv temperature.csv` with the exact header `time_s,temperature_c` for an explicit time-varying trace. The GUI can load the same CSV. Temperatures are linearly interpolated independently onto each sensor's timestamps; the series must cover the entire sensor time axis and is never extrapolated. Reports record source SHA-256 and time coverage. Scalar and series inputs cannot be combined. The software does not infer temperature, pose stability, gravity, or sensor range.

Calibration files are explicit JSON inputs. They can provide per-sensor `bias`, 3×3 `transform`, and a human-readable `reference`; an optional `temperature_coefficient` (three input-unit values per °C) and `reference_temperature_c` correct a linear bias drift when an explicit scalar or time series is supplied. Acceleration may also provide `static_acceleration_reference` as a three-value vector. Reports include these exact values so the result can be reproduced without relying on the original file path. Calibration and static-component separation happen before resampling, then the selected filter is applied to the derived analysis channel. Missing calibrations are not inferred. The CLI rejects spectral analysis on irregular timestamps unless `--resample-rate` is supplied. When upsampling, the report also retains the original sampling rate and supported frequency ceiling; spectral arrays and band energy stop at that ceiling, so a higher output Nyquist does not imply additional measured bandwidth. Reports cannot replace the loaded input, calibration, temperature CSV or CSV output files.

In the GUI, select a sensor and time interval, optionally load calibration and either provide a known constant sensor temperature or load a temperature-series CSV, set resampling/filter/window/segment parameters, and enter optional custom bands using `name=low,high;name=low,high`; blank keeps the standard bands. Then choose **Analyze selection**. The waveform view keeps the raw trace visible and overlays the filtered trace; the Welch PSD view overlays raw and filtered axes, while separate tabs show raw and filtered X-axis STFT. **Export report** saves the selected raw/derived waveform samples, raw statistics, time-domain and spectral results, parameters, units, and version metadata. Changing analysis parameters or the selected interval invalidates the previous report until analysis runs again. CLI and GUI call the same analysis functions; regression tests compare their results for shared acceleration parameters.

## Experimental M3 event analysis

M3 event analysis is available from the CLI and desktop viewer. The first interval of a selected range is assumed to be quiet background and excluded from event search. Choose a baseline interval that matches the recording. Thresholds use the current sensor unit and are exploratory; they are not calibrated vehicle or collision limits.

```bash
imu-analyzer analyze sample.csv --events \
  --event-baseline-seconds 0.5 \
  --event-rms-window 0.03 \
  --event-threshold-sigma 6 \
  --event-minimum-threshold 0.1 \
  --event-intensity-bins 'low=0,0.2;high=0.2,*' \
  --report events.json
```

The GUI's **Detect events** controls expose the baseline, MAD multiplier, minimum threshold, RMS window, release ratio/duration, minimum event duration and baseline update rate. Event rows include time bounds, Peak/RMS, crest factor, dominant frequency when available, peak axis and rule-based waveform shape. Clicking a row selects the event and moves the playhead; start/end markers are drawn on the waveforms. JSON records contain raw event waveforms, analysis parameters, simulated/unspecified provenance and a SHA-256 fingerprint of the source recording. Intensity bins are optional and user supplied; without bins the grade remains `unclassified`. Waveform and behavior outputs stay separate, and behavior inference remains `unknown`. A short transient is not labeled a collision.

These rules have reproducible synthetic/reference tests only. Real-device noise and temperature, installation calibration, real event/morphology accuracy, and Windows/macOS desktop acceptance remain open.

## M4 software capture (TCP loopback/provider only)

The `capture-tcp` command stores a newline-delimited JSON IMU stream through the shared provider interface. This is a software integration path; it does not connect to IIO devices, configure sensors, or establish that a remote source is physical hardware. TCP recordings are classified `unspecified` unless a separate trusted workflow supplies provenance; fake/synthetic data remains `simulated`. Specify a duration or batch limit; an open-ended run requires `--unbounded`, warns that storage can grow until exhausted, and stops cleanly on Ctrl-C.

```bash
imu-analyzer capture-tcp 127.0.0.1 9100 capture.csv \
  --duration 30 --read-timeout 1 --reconnect-attempts 3
```

Each JSON line has a non-negative increasing `sequence`, and may contain `acceleration`, `angular_velocity`, `temperature`, `gaps`, and `clock_metadata`. Each sensor object carries its own `timestamps_s`, three channels and explicit `unit` and `clock`; temperature carries `timestamps_s`, `temperature_c`, and `clock`. The provider bounds line and per-batch sample sizes, treats read timeout separately from disconnect, and reports reconnect and sequence gaps without inventing samples. It does not send configuration writes; requested settings therefore remain distinct from unknown effective settings.

To save additional threshold-triggered windows alongside the continuous recording, provide all four trigger settings:

```bash
imu-analyzer capture-tcp 127.0.0.1 9100 capture.csv \
  --duration 30 \
  --event-trigger-sensor acceleration --event-trigger-threshold 0.25 \
  --event-pre-seconds 0.4 --event-post-seconds 0.8
```

These values are an example only. The trigger uses the maximum absolute raw axis value in the selected sensor's unit and a release hysteresis; it does not infer event type, collision, or behavior. Each event is a separate sibling CSV named from its trigger sequence, with pre/post coverage, truncation/resource flags, source, units, gap records and batch IDs in the sidecar/log. The ring buffer caps batch count, sample count and estimated payload bytes; it uses receiver monotonic arrival time because sensor clocks may be independent, and stores whole boundary batches without altering their source timestamps. Adjust threshold and windows to the source and task; no universal threshold or window is assumed. The CLI trigger is optional: provide `--event-trigger-sensor`, `--event-trigger-threshold`, `--event-pre-seconds` and `--event-post-seconds` together. Limits can be set with `--event-max-batches`, `--event-max-samples` and `--event-max-bytes`; release hysteresis uses `--event-release-ratio`.

Capture appends sensor rows incrementally to the existing CSV schema, writes the usual JSON sidecar and a sibling `.capture.jsonl` containing per-batch clocks, gaps, temperature samples and sequence metadata. The sidecar records the capture-log filename and SHA-256; the importer reports whether the linked file is present but does not claim to validate its contents. A partial recording after a stream failure is marked `interrupted`; existing outputs are never overwritten. TCP loopback tests validate software behavior only. Live GUI plots, a `/dev/iio` adapter and real-device streaming/throughput acceptance remain incomplete.

For scan-decoder software testing only, `capture-iio-virtual` reads an explicitly supplied binary fixture using an explicit frame/channel layout and passes decoded batches through the same recorder. It labels the source `simulated` and effective device configuration `unknown`; it does not discover, open or configure Linux IIO devices. Example channel syntax is `ROLE:BYTE_OFFSET:STRUCT_FORMAT:SCALE:OFFSET:UNIT`, repeated once per scan channel. ACC/GYRO axis channels must declare the same unit; the decoder preserves that unit and applies only the explicit numeric scale/offset supplied by the operator. A `temperature_c` channel must already yield Celsius values and declare `degC`.

The desktop **Start TCP capture** action asks for host, port, finite duration and a new CSV destination. Capture and disk writes run on a worker thread; **Stop capture** requests a clean stop after the current provider read. The plot displays up to ten seconds of the selected sensor using that sensor's original timestamps. Optional **Save threshold event windows** uses a caller-selected ACC/GYRO peak threshold and pre/post receiver-time windows, saving separate CSV/sidecars with the same bounded defaults as the provider recorder. Trigger thresholds use the live channel's declared units and do not imply event type or behavior. Closing the window requests stop and waits for the current read timeout. The TCP source remains `unspecified`, and this action does not configure remote hardware.

`capture-iio DEVICE LAYOUT OUTPUT` reads a caller-selected, preconfigured Linux IIO buffer using a JSON layout. It opens only the supplied buffer path read-only; channel enablement, ODR, range, bandwidth and FIFO settings must already be handled outside the application. The normalized scan layout and its SHA-256 are saved in the sidecar for decoding traceability. Layout frames are limited to 65,536 bytes and each decoder read is capped at 1 MiB; `frames_per_batch` must be 1–256. `--request-config NAME=VALUE[:UNIT]` records requested values in the sidecar while effective values remain `unknown`. The source defaults to `unspecified`; this command never labels data measured. Supply `--duration` or `--max-batches`; `--unbounded` is explicit and warns about disk growth. Optional `--event-trigger-sensor`, `--event-trigger-threshold`, `--event-pre-seconds` and `--event-post-seconds` save bounded event windows using the same receiver clock and CSV/sidecar writer as TCP; threshold is in the selected sensor's declared unit and does not label behavior. No actual device was opened in software validation; tests use temporary binary/pipe fixtures.

The independent embedded `imu-collector` is tracked as the M4 requirement [REQ-IMU-045](docs/PRODUCT_REQUIREMENTS.md#req-imu-045-独立嵌入式-imu-collector-与-ubuntu-实时接收). C1–C4 are integrated in PRs #38–#41. The Collector provides read-only sysfs polling, bounded reconnect, acknowledgements after host writes, receiver integrity diagnostics, restricted lifecycle commands, and virtual IIO-to-TCP software coverage. It does not open a physical IIO buffer. See [Embedded IMU Collector](docs/EMBEDDED_IMU_COLLECTOR.md), [TCP v1 contract](docs/EMBEDDED_COLLECTOR_TCP_V1.md), and the [M4 TBOX deployment and read-only verification steps](docs/M4_HW_DEPLOYMENT.md). Python zipapp portability avoids native ARM64 compilation, but only target execution can establish TBOX compatibility; no actual TBOX run is claimed.

## M5-A/M5-B offline annotation datasets and event evaluation

REQ-IMU-030 provides immutable offline ZIP dataset versions containing a strict JSON manifest and append-only JSONL annotation history. The dataset references source recordings beneath an explicit source root; it does not copy or modify recording files. Every import and evaluation checks source bytes, CSV sidecar bytes where present, and the canonical recording fingerprint. A revision creates a new ZIP and keeps its parent unchanged.

Run the complete deterministic synthetic walkthrough with one command after installing the project dependencies:

```bash
.venv/bin/python scripts/demo_req_imu_030.py
```

It refuses to reuse an existing output directory. The default output is `work/req-imu-030-demo/`; choose another new path with `--output-dir PATH`. Pass `--verbose` to print every underlying CLI command and response. The runner invokes `simulate`, `dataset init`, `dataset add-sample`, twelve successive `dataset annotate`, `dataset verify`, and `dataset evaluate` commands. It creates 14 immutable dataset ZIP versions, a machine-readable `evaluation.json`, independently recalculated `expected-results.json`, and an integrity summary. The seeded still recording is retained as `source/seeded-still-base.json`; a second explicitly simulated file adds a fixed pulse recipe for evaluation.

The fixture uses seed 3030 and the existing `robust_noise_gate_v1` defaults. Its injected pulses create a detected event at 2 s, a low-amplitude labeled event that the detector misses, an extra trigger in a reviewed `no_event` interval, two triggers for one reviewed event, and one trigger inside an `unlabeled` interval. `impact` labels here mean known injected synthetic pulses; they do not represent vehicle impacts. No detections are fabricated: expected detector windows are asserted against the actual detector run.

The small-fixture oracle independently enumerates one-to-one assignments from the public detector output and annotation truth. It does not call the production private matcher. It recomputes the event counts, precision/recall/F1, FP/hour, and signed/absolute start/end offset medians and P95. The observed result is:

| Metric | Expected and observed |
| --- | ---: |
| TP / FP / FN | 2 / 2 / 1 |
| Duplicate-trigger FP (included in FP) | 1 |
| Precision / Recall / F1 | 0.5 / 0.666667 / 0.571429 |
| Effective reviewed duration | 18.69 s |
| Excluded unlabeled duration | 0.8 s |
| FP/hour | 385.232745 |
| Start offset, signed and absolute median | +0.05 s / 0.05 s |
| Start offset, signed and absolute P95 | +0.05 s / 0.05 s |
| End offset, signed median / P95 | -0.135 s / +0.0405 s |
| End offset, absolute median / P95 | 0.195 s / 0.3165 s |

The high FP/hour value reflects the deliberately short synthetic recording and is not a product-performance estimate. The demo verifies that the registered source bytes and all parent dataset versions remain unchanged, and that the measured stratum stays empty. Generated-time fields and archive hashes vary across runs; those metadata fields are excluded from metric comparison.

`unknown`, `disputed`, `unlabeled`, and `unjudgeable` intervals are excluded from scored coverage and never become negative examples. Only explicit reviewed `no_event` intervals provide negative coverage. Evaluation reports event detection, not behavior classification; `simulated`, `measured`, and `unspecified` sources remain separate. Simulated software evidence does not establish real-world accuracy or formal product acceptance. Matching uses the frozen `event_window_match_v1` rule in [the REQ-IMU-030 design contract](docs/architecture/REQ_IMU_030_DATASET_EVALUATION.md).

### Desktop annotation workflow

The existing desktop application now includes an optional **Offline dataset / annotation** dock. Start it with `.venv/bin/imu-analyzer-gui`, then:

1. Open **Offline dataset / annotation**. Create a dataset in a new empty directory, or open a directory containing one dataset lineage. Keep its ZIP versions together; the application checks the full parent-hash chain and refuses ambiguous/forked lineages.
2. Choose the recording **source directory** separately from the dataset directory. Source files and sidecars remain outside the dataset and are never changed.
3. Select a version and sample. **Load selected sample** verifies the source file, sidecar and fingerprint before opening it on the existing waveform. Adding a recording creates a new version and references the file under the chosen source directory.
4. Use the ACC waveform's movable interval or edit start/end seconds precisely. Set the human label and review status, a local pseudonym if useful, an independent evidence basis and a revision reason. Select an active annotation as the `supersedes` target to revise it. **Save as immutable new version** appends a ZIP; it never overwrites the source or earlier version.

The annotation view hides detector results to keep human labeling independent. Shaded annotation regions show recorded intervals; dotted gray gaps are unreviewed and do not become `no_event`. `unknown`, `disputed`, `unjudgeable`, `unlabeled`, and reviewed negative intervals keep their existing contract semantics. ACC is the time reference for labels and scoring; GYRO is context only.

5. Open **评估结果** and choose **验证并评估当前版本**. Confirm that every sample's initial quiet baseline has been independently reviewed as `reviewed no_event`. The background task rechecks each source file, sidecar, fingerprint and dataset ZIP before running the existing deterministic evaluator. A contract or integrity failure rejects the run.
6. Review the selected sample's TP/FP/FN, duplicate triggers, effective and excluded duration, start/end timing offsets, and detections marked `matched_tp`, `duplicate_trigger_fp`, `false_positive` or `out_of_scored_scope`. False negatives and unscored manual labels appear as separate rows. The summary shows `simulated`, `measured` and `unspecified` strata separately; zero-denominator values display `N/A`.
7. Load the selected sample's verified ACC waveform to see manual intervals and evaluation detections together. Click an event row to move the existing time selection to its interval. Use **导出评估 JSON** to save the full version-bound report to a new file; an existing destination is never overwritten.

This workflow is validated with synthetic fixtures through Qt offscreen tests, including background GUI evaluation, CLI parity, event-state display, waveform selection and JSON export. Platform-native file dialogs and real desktop acceptance remain outside that evidence. No simulated result establishes real-world performance or formal product acceptance.

## R&D references
- [Architecture](docs/ARCHITECTURE.md)
- [Signal analysis](docs/SIGNAL_ANALYSIS.md)
- [MAEF validation](docs/MAEF_VALIDATION.md)
- [Roadmap](docs/ROADMAP.md)
