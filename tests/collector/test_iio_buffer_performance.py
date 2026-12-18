"""Synthetic C5 throughput and memory bound probes (not hardware benchmarks)."""

import json
import time
import tracemalloc
from io import BytesIO
from unittest import TestCase

from collector.imu_collector.iio_buffer import IioBufferProvider, IioScanLayout


def _layout():
    elements = {}
    units = {}
    transforms = {}
    for index, axis in enumerate("xyz"):
        name = f"in_accel_{axis}"
        elements[name] = {"en": "1", "index": str(index), "type": "le:s16/16>>0"}
        units[name] = "m/s^2"
        transforms[name] = (0.00980665, 0.0)
    elements["in_timestamp"] = {"en": "1", "index": "3", "type": "le:s64/64>>0"}
    return IioScanLayout.from_scan_elements(
        elements,
        timestamp_unit="ns",
        clock_id="CLOCK_MONOTONIC",
        units=units,
        scale_offset=transforms,
    )


def _frame(layout, timestamp_ns):
    frame = bytearray(layout.frame_size)
    for channel in layout.channels:
        value = timestamp_ns if channel.name == "in_timestamp" else 10
        start = channel.byte_offset
        frame[start : start + channel.scan_type.storage_bytes] = value.to_bytes(
            channel.scan_type.storage_bytes,
            channel.scan_type.byteorder,
            signed=channel.scan_type.signed,
        )
    return bytes(frame)


class TestIioBufferSyntheticPerformance(TestCase):
    def test_104_208_416_hz_decode_throughput_and_bounded_working_set(self):
        measurements = []
        for rate_hz in (104, 208, 416):
            layout = _layout()
            period_ns = round(1_000_000_000 / rate_hz)
            raw = b"".join(
                _frame(layout, (sequence + 1) * period_ns) for sequence in range(rate_hz)
            )
            provider = IioBufferProvider(
                BytesIO(raw),
                layout,
                source="virtual-iio:performance-fixture",
                frames_per_batch=64,
                expected_frequency_hz=rate_hz,
            )
            provider.start()
            tracemalloc.start()
            started_wall = time.perf_counter()
            started_cpu = time.process_time()
            count = 0
            while True:
                batch = provider.read_batch(64)
                if batch is None:
                    break
                count += len(batch.samples)
            cpu_seconds = time.process_time() - started_cpu
            elapsed = time.perf_counter() - started_wall
            _current, peak_bytes = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            diagnostics = provider.diagnostics
            provider.stop()
            measured_hz = diagnostics["timestamp_frequency_hz"]["acceleration"]
            self.assertEqual(count, rate_hz)
            self.assertAlmostEqual(measured_hz, rate_hz, delta=rate_hz * 0.001)
            self.assertLess(peak_bytes, 4 * 1024 * 1024)
            measurements.append(
                {
                    "synthetic_timestamp_rate_hz": rate_hz,
                    "decoded_samples": count,
                    "wall_seconds": elapsed,
                    "cpu_seconds": cpu_seconds,
                    "samples_per_wall_second": count / max(elapsed, 1e-9),
                    "tracemalloc_peak_bytes": peak_bytes,
                    "timestamp_interval_mean_ns": diagnostics["timestamp_statistics"][
                        "acceleration"
                    ]["interval_mean_ns"],
                }
            )
        print(
            "C5 simulated performance (not hardware): " + json.dumps(measurements, sort_keys=True)
        )
