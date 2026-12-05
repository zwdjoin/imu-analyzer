# M1 long-record performance baseline (Linux Cloud, 2026-12-05)

## Reproduction

```bash
.venv/bin/python quality/evidence/measure_m1_performance.py --generate /tmp/imu-analyzer-perf/recording-60s-1667hz.csv
QT_QPA_PLATFORM=offscreen .venv/bin/python quality/evidence/measure_m1_performance.py --measure /tmp/imu-analyzer-perf/recording-60s-1667hz.csv
```

The deterministic fixture uses seed 2026, 60 seconds, 1667 Hz ACC and independent 833 Hz GYRO. It contains 100,020 ACC rows and 49,980 GYRO rows. CSV size is 12,575,156 bytes; SHA-256 is `3790fd4851588b32a308c8d82715da9adb4a52dd47e8ecbf8d733838dd932135`.

## Environment and measurements

- Linux x86_64, kernel `6.18.64`, Python `3.11.18`, Qt offscreen; CPU reported as Intel Xeon Platinum 8573C with 5 CPUs allocated. `/proc/meminfo` reported 33.5 GB available at measurement time.
- CSV import: 1.258 seconds.
- Full ACC statistics calculation: 0.0014 seconds.
- GUI construction, plotting, and initial event processing: 0.199 seconds.
- Selection update: ten 10-second ranges, median 0.058 seconds, linear-interpolated p95 0.106 seconds, maximum 0.143 seconds. The metric includes `setRegion` and Qt event processing in an offscreen GUI.
- Process RSS after import: 210,251,776 bytes; after GUI construction: 228,577,280 bytes; process peak RSS: 229,232,640 bytes. Exact per-run output is `quality/evidence/m1-performance-run.json`.

## Limits

This is one cloud-hosted offscreen measurement, with the fixture generated immediately before measurement; file-cache state and shared CPU load affect timing. It does not measure a physical desktop, native dialogs, cancellation, cold-start disk behavior, or Windows/macOS. No timing or memory threshold was approved, so these values are observations, not pass/fail targets. No product optimization was triggered by this run.
