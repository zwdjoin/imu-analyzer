# IMU Analyzer

Cross-platform six-axis inertial sensor recording and analysis software, including support for generic devices such as ST ASM330 series sensors.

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

## R&D references
- [Architecture](docs/ARCHITECTURE.md)
- [Signal analysis](docs/SIGNAL_ANALYSIS.md)
- [MAEF validation](docs/MAEF_VALIDATION.md)
- [Roadmap](docs/ROADMAP.md)
