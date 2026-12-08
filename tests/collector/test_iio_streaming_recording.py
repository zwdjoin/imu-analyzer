"""Incremental IIO CSV publication tests; all outputs use a temporary directory."""

import csv
import hashlib
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, mock

from collector.imu_collector.errors import CaptureError
from collector.imu_collector.recording import StreamingCsvRecording


def _sample(sequence=0):
    return SimpleNamespace(
        sensor="acceleration",
        sequence=sequence,
        sensor_timestamp_ns=1_000_000_000 + sequence * 10_000_000,
        sensor_clock="CLOCK_MONOTONIC",
        host_read_start_monotonic_ns=20_000_000 + sequence,
        host_read_end_monotonic_ns=21_000_000 + sequence,
        host_observed_monotonic_ns=21_000_000 + sequence,
        raw={"x": 1, "y": 2, "z": 3},
        physical={"x": 0.1, "y": 0.2, "z": 0.3},
        unit="m/s^2",
    )


class TestStreamingIioRecording(TestCase):
    def test_samples_and_gaps_stream_to_csv_and_sidecar_hash_matches(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "capture.csv"
            with StreamingCsvRecording(
                output, {"provider": "iio_buffer"}, max_data_bytes=100_000
            ) as writer:
                writer.write_sample(_sample())
                writer.write_gap(
                    SimpleNamespace(
                        sensor="angular_velocity",
                        sequence=2,
                        sensor_timestamp_ns=None,
                        sensor_clock="CLOCK_MONOTONIC",
                        host_observed_monotonic_ns=35_000_000,
                        reason="partial scan at stop",
                    )
                )
                files = writer.finalize({"capture_complete": True})

            sidecar = json.loads(Path(files["sidecar"]).read_text(encoding="utf-8"))
            digest = hashlib.sha256(output.read_bytes()).hexdigest()
            self.assertEqual(files["sha256"], digest)
            self.assertEqual(sidecar["data_file_sha256"], digest)
            self.assertEqual(sidecar["diagnostics"], {"capture_complete": True})
            with output.open(newline="", encoding="utf-8") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["sensor_timestamp_ns"], "1000000000")
            self.assertEqual(rows[0]["sensor_clock"], "CLOCK_MONOTONIC")
            self.assertEqual(rows[0]["raw_json"], '{"x": 1, "y": 2, "z": 3}')
            self.assertEqual(rows[1]["record_type"], "gap")
            self.assertEqual(rows[1]["gap_reason"], "partial scan at stop")

    def test_existing_data_or_sidecar_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "capture.csv"
            output.write_text("previous data", encoding="utf-8")
            with self.assertRaises(CaptureError):
                StreamingCsvRecording(output, {}, max_data_bytes=10_000)
            output.unlink()
            output.with_suffix(".csv.metadata.json").write_text("{}", encoding="utf-8")
            with self.assertRaises(CaptureError):
                StreamingCsvRecording(output, {}, max_data_bytes=10_000)

    def test_abort_and_size_limit_clean_partial_files(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "capture.csv"
            writer = StreamingCsvRecording(output, {}, max_data_bytes=10_000)
            writer.write_sample(_sample())
            writer.abort()
            self.assertFalse(output.exists())
            self.assertFalse(output.with_suffix(".csv.metadata.json").exists())
            self.assertEqual(list(Path(directory).iterdir()), [])

            with self.assertRaises(CaptureError):
                StreamingCsvRecording(output, {}, max_data_bytes=1)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_sidecar_publish_failure_removes_only_own_data_file(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "capture.csv"
            real_publish = __import__(
                "collector.imu_collector.recording", fromlist=["_rename_no_replace"]
            )._rename_no_replace
            calls = 0

            def fail_sidecar(source, destination):
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise OSError("simulated metadata publish failure")
                return real_publish(source, destination)

            with mock.patch("collector.imu_collector.recording._rename_no_replace", fail_sidecar):
                writer = StreamingCsvRecording(output, {}, max_data_bytes=10_000)
                writer.write_sample(_sample())
                with self.assertRaisesRegex(CaptureError, "finalization failed"):
                    writer.finalize({})
            self.assertFalse(output.exists())
            self.assertFalse(output.with_suffix(".csv.metadata.json").exists())
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_concurrent_output_collision_never_replaces_winner(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "capture.csv"
            first = StreamingCsvRecording(output, {"writer": 1}, max_data_bytes=10_000)
            second = StreamingCsvRecording(output, {"writer": 2}, max_data_bytes=10_000)
            first.write_sample(_sample(1))
            second.write_sample(_sample(2))
            winner = first.finalize({})
            with self.assertRaises(CaptureError):
                second.finalize({})
            self.assertEqual(hashlib.sha256(output.read_bytes()).hexdigest(), winner["sha256"])
            with output.open(newline="", encoding="utf-8") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual([row["sequence"] for row in rows], ["1"])
