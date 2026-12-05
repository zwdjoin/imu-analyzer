"""Reproduce the Linux M1 long-record import/GUI baseline measurement."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import resource
import statistics
import time
from pathlib import Path


def _rss_bytes() -> int:
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) * 1024
    raise RuntimeError("Linux /proc/self/status does not report VmRSS")


def _generate(destination: Path) -> None:
    from imu_analyzer.simulator import simulate_csv

    destination.parent.mkdir(parents=True, exist_ok=True)
    samples = simulate_csv(
        destination,
        seed=2026,
        duration_s=60.0,
        acceleration_rate_hz=1667.0,
        angular_rate_hz=833.0,
    )
    print(
        json.dumps(
            {
                "path": str(destination),
                "samples": samples,
                "csv_bytes": destination.stat().st_size,
                "csv_sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
            },
            indent=2,
        )
    )


def _measure(source: Path) -> None:
    import numpy as np
    from PySide6.QtWidgets import QApplication

    from imu_analyzer.analysis import calculate_statistics
    from imu_analyzer.csv_io import load_csv
    from imu_analyzer.ui import MainWindow

    results: dict[str, object] = {}
    started = time.perf_counter()
    recording = load_csv(source)
    results["import_seconds"] = time.perf_counter() - started
    results["rss_after_import_bytes"] = _rss_bytes()

    started = time.perf_counter()
    calculate_statistics(recording.acceleration)
    results["full_acceleration_statistics_seconds"] = time.perf_counter() - started
    results["rss_after_statistics_bytes"] = _rss_bytes()

    app = QApplication.instance() or QApplication([])
    started = time.perf_counter()
    window = MainWindow(recording)
    window.show()
    app.processEvents()
    results["window_initialization_and_plot_seconds"] = time.perf_counter() - started
    results["rss_after_gui_bytes"] = _rss_bytes()

    latencies = []
    for index in range(10):
        left = 5.0 + index * 4.0
        started = time.perf_counter()
        window.range_regions[0].setRegion((left, left + 10.0))
        app.processEvents()
        latencies.append(time.perf_counter() - started)
    results["selection_update_seconds"] = {
        "runs": len(latencies),
        "median": statistics.median(latencies),
        "p95_linear": float(np.percentile(latencies, 95)),
        "max": max(latencies),
        "samples": latencies,
    }
    results["sample_counts"] = {
        "acceleration": recording.acceleration.sample_count,
        "angular_velocity": recording.angular_velocity.sample_count,
    }
    results["raw_duration_s"] = {
        "acceleration": recording.acceleration.duration_s,
        "angular_velocity": recording.angular_velocity.duration_s,
    }
    results["peak_rss_bytes"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
    results["python"] = platform.python_version()
    results["platform"] = platform.platform()
    results["cpu_count"] = os.cpu_count()
    print(json.dumps(results, indent=2))
    window.close()
    app.processEvents()


def main() -> None:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--generate", type=Path)
    group.add_argument("--measure", type=Path)
    args = parser.parse_args()
    if args.generate is not None:
        _generate(args.generate)
    else:
        _measure(args.measure)


if __name__ == "__main__":
    main()
