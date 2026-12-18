"""Isolated sysfs simulation tests for the standalone C1 runtime."""

import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from collector.imu_collector.cli import main
from collector.imu_collector.config import load_config
from collector.imu_collector.discovery import discover_devices
from collector.imu_collector.errors import CaptureError, ConfigurationError, DiscoveryError
from collector.imu_collector.provider import SysfsPollingProvider
from collector.imu_collector.recording import write_recording


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(value), encoding="ascii")


def _make_device(root, index, name, sensor, axes=True, channels=True):
    path = root / (f"iio:device{index}")
    path.mkdir(parents=True)
    _write(path / "name", name)
    if sensor == "accel":
        prefix = "in_accel"
    elif sensor == "gyro":
        prefix = "in_anglvel"
    else:
        prefix = "in_temp"
    if channels:
        names = (
            ["x", "y", "z"] if axes and sensor != "temp" else (["x"] if sensor != "temp" else [""])
        )
        for axis in names:
            suffix = f"_{axis}_raw" if axis else "_raw"
            _write(path / (prefix + suffix), "10")
        _write(path / (prefix + "_scale"), "0.5")
        _write(path / (prefix + "_offset"), "2")
    _write(
        path
        / (
            "in_accel_sampling_frequency"
            if sensor == "accel"
            else "in_anglvel_sampling_frequency"
            if sensor == "gyro"
            else "in_temp_sampling_frequency"
        ),
        "104",
    )
    scan = path / "scan_elements"
    _write(scan / (prefix + "_x_en"), "0")
    _write(scan / (prefix + "_x_index"), "0")
    _write(scan / (prefix + "_x_type"), "le:s16/16>>0")
    return path


def _configuration(root, output, paths, *, ensure_ascii=True, **overrides):
    value = {
        "schema_version": 1,
        "sysfs_root": str(root),
        "output": str(output),
        "format": "json",
        "poll_interval_s": 0.001,
        "duration_s": 0.01,
        "max_samples_per_sensor": 20,
        "primary_device_paths": paths,
    }
    value.update(overrides)
    config_file = root.parent / "collector.json"
    config_file.write_text(json.dumps(value, ensure_ascii=ensure_ascii), encoding="utf-8")
    return config_file


class CollectorC1Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "sys" / "bus" / "iio" / "devices"
        self.root.mkdir(parents=True)
        self.acc = _make_device(self.root, 8, "sensor-accel-primary", "accel")
        self.gyro = _make_device(self.root, 12, "sensor-gyro-primary", "gyro")
        self.tempdev = _make_device(self.root, 21, "sensor-temp", "temp")

    def test_discovery_tracks_changed_device_indices_and_properties(self):
        devices = discover_devices(self.root)
        self.assertEqual(
            [item.selector for item in devices], ["iio:device12", "iio:device21", "iio:device8"]
        )
        accel = next(item for item in devices if item.path == str(self.acc))
        self.assertEqual(accel.sampling_frequency["acceleration"], "104")
        self.assertEqual(
            accel.channels["acceleration"]["x"].scale_path, str(self.acc / "in_accel_scale")
        )
        self.assertEqual(
            accel.scan_elements["in_accel_x"], {"en": "0", "index": "0", "type": "le:s16/16>>0"}
        )

    def test_attribute_absence_and_injected_access_denial_are_reported(self):
        (self.acc / "in_accel_y_raw").unlink()
        devices = discover_devices(
            self.root, access_fn=lambda path, mode: not path.endswith("in_accel_x_raw")
        )
        accel = next(item for item in devices if item.path == str(self.acc))
        self.assertTrue(any("incomplete" in item for item in accel.errors))
        self.assertFalse(accel.channels["acceleration"]["x"].raw_access.readable)

    def test_primary_poll_records_raw_physical_and_separate_host_clock(self):
        config_path = _configuration(
            self.root,
            self.base / "capture.json",
            {
                "acceleration": str(self.acc),
                "angular_velocity": str(self.gyro),
                "temperature": str(self.tempdev),
            },
        )
        provider = SysfsPollingProvider(load_config(config_path))
        sample, gap = provider.sample_attempt("acceleration")
        self.assertIsNone(gap)
        self.assertIsNone(sample.sensor_timestamp_ns)
        self.assertEqual(sample.sensor_clock, "unavailable_sysfs_raw")
        self.assertEqual(sample.raw, {"x": 10, "y": 10, "z": 10})
        self.assertEqual(sample.physical["x"], 6.0)
        self.assertGreaterEqual(
            sample.host_read_end_monotonic_ns, sample.host_read_start_monotonic_ns
        )
        self.assertEqual(provider.metadata["source"]["kind"], "unspecified")

    def test_temperature_conversion_uses_scale_and_offset(self):
        config_path = _configuration(
            self.root,
            self.base / "capture.json",
            {
                "acceleration": str(self.acc),
                "angular_velocity": str(self.gyro),
                "temperature": str(self.tempdev),
            },
        )
        provider = SysfsPollingProvider(load_config(config_path))
        sample, gap = provider.sample_attempt("temperature")
        self.assertIsNone(gap)
        self.assertEqual(sample.raw, {"value": 10})
        self.assertEqual(sample.physical, {"value": 6.0})
        self.assertEqual(sample.unit, "degC")

    def test_missing_scale_keeps_raw_and_does_not_fabricate_physical_value(self):
        config_path = _configuration(
            self.root,
            self.base / "capture.json",
            {"acceleration": str(self.acc), "angular_velocity": str(self.gyro)},
        )
        (self.acc / "in_accel_scale").unlink()
        provider = SysfsPollingProvider(load_config(config_path))
        sample, gap = provider.sample_attempt("acceleration")
        self.assertIsNone(gap)
        self.assertEqual(sample.raw["x"], 10)
        self.assertIsNone(sample.physical["x"])
        self.assertTrue(
            any(
                "physical conversion unavailable" in warning
                for warning in provider.diagnostics()["warnings"]
            )
        )

    def test_diagnostics_reports_abnormal_observation_intervals(self):
        config_path = _configuration(
            self.root,
            self.base / "capture.json",
            {"acceleration": str(self.acc), "angular_velocity": str(self.gyro)},
        )
        provider = SysfsPollingProvider(load_config(config_path))
        provider._sample_times["acceleration"] = [0, 1_000_000_000, 1_001_000_000]
        summary = provider.diagnostics()["acceleration"]
        self.assertEqual(
            summary["host_observation_interval_s"]["abnormal_count_vs_poll_interval"], 1
        )
        self.assertEqual(summary["host_observation_frequency_hz"], 1.0 / 0.5005)

    def test_csv_capture_records_rows_and_sidecar_hash(self):
        output = self.base / "result.csv"
        result = write_recording(output, "csv", {"source": {"kind": "simulated"}}, [], [], {})
        self.assertIn("record_type,sensor,sequence", output.read_text(encoding="utf-8"))
        self.assertEqual(result["sha256"], hashlib.sha256(output.read_bytes()).hexdigest())

    def test_repeated_polling_is_bounded_and_releases_file_descriptors(self):
        config_path = _configuration(
            self.root,
            self.base / "capture.json",
            {
                "acceleration": str(self.acc),
                "angular_velocity": str(self.gyro),
            },
            max_samples_per_sensor=100,
        )
        provider = SysfsPollingProvider(load_config(config_path))
        fd_root = Path("/proc/self/fd")
        before = len(list(fd_root.iterdir())) if fd_root.is_dir() else None
        for _ in range(100):
            sample, gap = provider.sample_attempt("acceleration")
            self.assertIsNotNone(sample)
            self.assertIsNone(gap)
        after = len(list(fd_root.iterdir())) if fd_root.is_dir() else None
        self.assertFalse(provider.can_read_more("acceleration"))
        self.assertEqual(provider.diagnostics()["acceleration"]["samples"], 100)
        if before is not None:
            self.assertEqual(after, before)

    def test_bad_raw_and_runtime_read_failure_make_gaps_without_samples(self):
        config_path = _configuration(
            self.root,
            self.base / "capture.json",
            {"acceleration": str(self.acc), "angular_velocity": str(self.gyro)},
        )
        provider = SysfsPollingProvider(load_config(config_path))
        _write(self.acc / "in_accel_y_raw", "NaN")
        sample, gap = provider.sample_attempt("acceleration")
        self.assertIsNone(sample)
        self.assertIn("base-10 integer", gap.reason)
        (self.gyro / "in_anglvel_x_raw").unlink()
        sample, gap = provider.sample_attempt("angular_velocity")
        self.assertIsNone(sample)
        self.assertIn("x:", gap.reason)
        self.assertEqual(provider.diagnostics()["angular_velocity"]["gaps"], 1)
        self.assertIn(
            "FileNotFoundError",
            str(provider.diagnostics()["angular_velocity"]["read_error_reasons"]),
        )

    def test_extreme_raw_conversion_is_a_gap_not_an_uncaught_error(self):
        config_path = _configuration(
            self.root,
            self.base / "capture.json",
            {"acceleration": str(self.acc), "angular_velocity": str(self.gyro)},
        )
        provider = SysfsPollingProvider(load_config(config_path))
        _write(self.acc / "in_accel_x_raw", "1" + "0" * 400)
        sample, gap = provider.sample_attempt("acceleration")
        self.assertIsNone(sample)
        self.assertIn("overflowed", gap.reason)

    def test_missing_primary_and_mirror_selection_fail_closed(self):
        mirror = _make_device(self.root, 40, "gyro-mirror", "gyro")
        config_path = _configuration(
            self.root,
            self.base / "capture.json",
            {"acceleration": str(self.acc), "angular_velocity": str(mirror)},
        )
        with self.assertRaises(DiscoveryError):
            SysfsPollingProvider(load_config(config_path))
        config_path = _configuration(
            self.root,
            self.base / "capture.json",
            {"acceleration": str(self.base / "absent"), "angular_velocity": str(self.gyro)},
        )
        with self.assertRaises(DiscoveryError):
            SysfsPollingProvider(load_config(config_path))

    def test_capture_refuses_primary_with_unreadable_raw_channel(self):
        config_path = _configuration(
            self.root,
            self.base / "capture.json",
            {
                "acceleration": str(self.acc),
                "angular_velocity": str(self.gyro),
            },
        )
        with (
            mock.patch("collector.imu_collector.discovery.os.access", return_value=False),
            self.assertRaisesRegex(DiscoveryError, "not readable"),
        ):
            SysfsPollingProvider(load_config(config_path))

    def test_config_rejects_cjk_text_even_when_json_uses_unicode_escapes(self):
        config_path = _configuration(
            self.root,
            self.base / "capture.json",
            {"acceleration": str(self.acc), "angular_velocity": str(self.gyro)},
            capture_context={
                "experiment_label": "static-noise",
                "installation_orientation": "PCB水平放置，Z轴朝上",
            },
        )
        self.assertIn(r"\u", config_path.read_text(encoding="utf-8"))
        with self.assertRaisesRegex(
            ConfigurationError,
            r"capture_context\.installation_orientation contains CJK text",
        ):
            load_config(config_path)

    def test_config_rejects_other_cjk_scripts_in_literal_and_escaped_json(self):
        for ensure_ascii in (False, True):
            for text in (
                "中文",
                "あ",
                "ア",
                "한",
                "ㄅ",
                "\uA000",
                "\U00017000",
                "\U00018B00",
                "\U0001B170",
            ):
                with self.subTest(ensure_ascii=ensure_ascii, text=text):
                    config_path = _configuration(
                        self.root,
                        self.base / "capture.json",
                        {"acceleration": str(self.acc), "angular_velocity": str(self.gyro)},
                        ensure_ascii=ensure_ascii,
                        capture_context={
                            "experiment_label": "static-noise",
                            "installation_orientation": text,
                        },
                    )
                    serialized = config_path.read_text(encoding="utf-8")
                    if ensure_ascii:
                        self.assertIn(r"\u", serialized)
                    else:
                        self.assertIn(text, serialized)
                    with self.assertRaisesRegex(
                        ConfigurationError,
                        r"capture_context\.installation_orientation contains CJK text",
                    ):
                        load_config(config_path)

    def test_config_rejects_cjk_keys_and_nested_values(self):
        config_path = _configuration(
            self.root,
            self.base / "capture.json",
            {"acceleration": str(self.acc), "angular_velocity": str(self.gyro)},
            capture_context={
                "experiment_label": "static-noise",
                "installation_orientation": "pcb-horizontal-z-up",
                "nested": [{"説明": "English value"}],
            },
            ensure_ascii=False,
        )
        with self.assertRaisesRegex(
            ConfigurationError,
            r"\$\.capture_context\.nested\[0\] contains a CJK key",
        ):
            load_config(config_path)

        config_path = _configuration(
            self.root,
            self.base / "capture.json",
            {"acceleration": str(self.acc), "angular_velocity": str(self.gyro)},
            nested_extension={"labels": ["English", "说明"]},
            ensure_ascii=False,
        )
        with self.assertRaisesRegex(
            ConfigurationError,
            r"\$\.nested_extension\.labels\[1\] contains CJK text",
        ):
            load_config(config_path)

    def test_config_accepts_english_capture_context(self):
        config_path = _configuration(
            self.root,
            self.base / "capture.json",
            {"acceleration": str(self.acc), "angular_velocity": str(self.gyro)},
            capture_context={
                "experiment_label": "static-noise",
                "installation_orientation": "pcb-horizontal-z-up",
            },
        )
        config = load_config(config_path)
        self.assertEqual(
            config.capture_context["installation_orientation"],
            "pcb-horizontal-z-up",
        )

    def test_config_rejects_unknown_fields_and_nonfinite_poll(self):
        config_path = _configuration(
            self.root,
            self.base / "capture.json",
            {"acceleration": str(self.acc), "angular_velocity": str(self.gyro)},
            surprise=True,
        )
        with self.assertRaisesRegex(ConfigurationError, "unsupported config keys"):
            load_config(config_path)
        config_path = _configuration(
            self.root,
            self.base / "capture.json",
            {"acceleration": str(self.acc), "angular_velocity": str(self.gyro)},
            poll_interval_s=float("inf"),
        )
        config_path.write_text(config_path.read_text().replace("Infinity", "NaN"), encoding="utf-8")
        with self.assertRaises(ConfigurationError):
            load_config(config_path)

    def test_recording_hash_sidecar_source_and_no_overwrite(self):
        output = self.base / "result.json"
        result = write_recording(
            output, "json", {"source": {"kind": "simulated"}}, [], [], {"samples": 0}
        )
        self.assertEqual(result["sha256"], hashlib.sha256(output.read_bytes()).hexdigest())
        saved = json.loads(Path(result["sidecar"]).read_text(encoding="utf-8"))
        self.assertEqual(saved["metadata"]["source"]["kind"], "simulated")
        with self.assertRaises(CaptureError):
            write_recording(output, "json", {}, [], [], {})

    def test_recording_csv_and_json_publish_without_hard_links(self):
        for output_format in ("json", "csv"):
            output = self.base / f"no-hard-links.{output_format}"
            with mock.patch(
                "collector.imu_collector.recording.os.link",
                side_effect=PermissionError(13, "hard links are disabled"),
            ):
                result = write_recording(output, output_format, {}, [], [], {})
            self.assertEqual(result["sha256"], hashlib.sha256(output.read_bytes()).hexdigest())
            sidecar = json.loads(Path(result["sidecar"]).read_text(encoding="utf-8"))
            self.assertEqual(sidecar["data_file_sha256"], result["sha256"])
            self.assertTrue(output.exists())

    def test_existing_data_and_existing_sidecar_are_never_overwritten(self):
        output = self.base / "existing.json"
        output.write_bytes(b"keep data")
        with self.assertRaises(CaptureError):
            write_recording(output, "json", {}, [], [], {})
        self.assertEqual(output.read_bytes(), b"keep data")
        self.assertFalse(output.with_suffix(".json.metadata.json").exists())

        output.unlink()
        sidecar = output.with_suffix(".json.metadata.json")
        sidecar.write_bytes(b"keep sidecar")
        with self.assertRaises(CaptureError):
            write_recording(output, "json", {}, [], [], {})
        self.assertFalse(output.exists())
        self.assertEqual(sidecar.read_bytes(), b"keep sidecar")

    def test_recording_data_and_sidecar_write_failures_clean_partial_files(self):
        output = self.base / "failed.json"
        with (
            mock.patch(
                "collector.imu_collector.recording.json.dump",
                side_effect=OSError("data write failed"),
            ),
            self.assertRaises(CaptureError),
        ):
            write_recording(output, "json", {}, [], [], {})
        self.assertFalse(output.exists())
        self.assertFalse(output.with_suffix(".json.metadata.json").exists())
        self.assertEqual(list(self.base.glob(".*.partial")), [])

        original_dump = json.dump
        dump_count = 0

        def fail_sidecar(document, stream, **kwargs):
            nonlocal dump_count
            dump_count += 1
            if dump_count == 2:
                stream.write("{")
                raise OSError("sidecar write failed")
            original_dump(document, stream, **kwargs)

        with (
            mock.patch("collector.imu_collector.recording.json.dump", side_effect=fail_sidecar),
            self.assertRaises(CaptureError),
        ):
            write_recording(output, "json", {}, [], [], {})
        self.assertFalse(output.exists())
        self.assertFalse(output.with_suffix(".json.metadata.json").exists())
        self.assertEqual(list(self.base.glob(".*.partial")), [])

    def test_sidecar_publish_failure_rolls_back_only_its_data_file(self):
        from collector.imu_collector import recording

        output = self.base / "sidecar-publish-failed.json"
        original_publish = recording._rename_no_replace

        def fail_sidecar(source, destination):
            if destination.name.endswith(".metadata.json"):
                raise PermissionError(13, "simulated publish failure")
            original_publish(source, destination)

        with (
            mock.patch.object(recording, "_rename_no_replace", side_effect=fail_sidecar),
            self.assertRaises(CaptureError),
        ):
            write_recording(output, "json", {}, [], [], {})
        self.assertFalse(output.exists())
        self.assertFalse(output.with_suffix(".json.metadata.json").exists())
        self.assertEqual(list(self.base.glob(".*.partial")), [])

    def test_concurrent_recordings_to_same_path_have_one_complete_winner(self):
        from concurrent.futures import ThreadPoolExecutor

        from collector.imu_collector import recording

        output = self.base / "concurrent.json"
        barrier = threading.Barrier(2)
        original_publish = recording._rename_no_replace

        def rendezvous_on_data(source, destination):
            if destination == output:
                barrier.wait(timeout=5)
            return original_publish(source, destination)

        def capture(label):
            return write_recording(output, "json", {"writer": label}, [], [], {})

        with (
            mock.patch.object(recording, "_rename_no_replace", side_effect=rendezvous_on_data),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            futures = [pool.submit(capture, label) for label in ("a", "b")]
            results = []
            for future in futures:
                try:
                    results.append(future.result())
                except CaptureError:
                    results.append(None)
        self.assertEqual(sum(result is not None for result in results), 1)
        sidecar_path = output.with_suffix(".json.metadata.json")
        self.assertTrue(output.exists())
        self.assertTrue(sidecar_path.exists())
        digest = hashlib.sha256(output.read_bytes()).hexdigest()
        self.assertEqual(json.loads(sidecar_path.read_text())["data_file_sha256"], digest)
        self.assertEqual(list(self.base.glob(".*.partial")), [])

    def test_interrupted_orphan_data_is_not_promoted_or_overwritten(self):
        output = self.base / "orphaned.json"
        orphan_data = b'{"incomplete": true}\n'
        output.write_bytes(orphan_data)
        with self.assertRaises(CaptureError):
            write_recording(output, "json", {}, [], [], {})
        self.assertEqual(output.read_bytes(), orphan_data)
        self.assertFalse(output.with_suffix(".json.metadata.json").exists())

    def test_process_exit_after_data_publish_leaves_incomplete_record_untrusted(self):
        output = self.base / "process-interrupted.json"
        script = """
import os
from pathlib import Path
from collector.imu_collector import recording
original = recording._rename_no_replace
def publish_data_then_exit(source, destination):
    original(source, destination)
    if destination.name == 'process-interrupted.json':
        os._exit(77)
recording._rename_no_replace = publish_data_then_exit
recording.write_recording(Path(__import__('sys').argv[1]), 'json', {}, [], [], {})
"""
        result = subprocess.run(
            [sys.executable, "-c", script, str(output)],
            cwd=Path(__file__).resolve().parents[1],
            env={**os.environ, "PYTHONPATH": "collector:src"},
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 77, result.stderr)
        sidecar = output.with_suffix(".json.metadata.json")
        self.assertTrue(output.exists())
        self.assertFalse(sidecar.exists())
        self.assertEqual(len(list(self.base.glob(".*.partial"))), 1)
        preserved = output.read_bytes()
        with self.assertRaises(CaptureError):
            write_recording(output, "json", {}, [], [], {})
        self.assertEqual(output.read_bytes(), preserved)
        self.assertFalse(sidecar.exists())

    def test_write_failure_is_reported(self):
        output = self.base / "readonly" / "capture.json"
        with (
            mock.patch(
                "collector.imu_collector.recording.Path.mkdir",
                side_effect=PermissionError("denied"),
            ),
            self.assertRaises(CaptureError),
        ):
            write_recording(output, "json", {}, [], [], {})

    def test_keyboard_interrupt_does_not_publish_partial_capture(self):
        output = self.base / "interrupted.json"

        def write_then_interrupt(_value, stream, **_kwargs):
            stream.write('{"partial":')
            raise KeyboardInterrupt

        with (
            mock.patch(
                "collector.imu_collector.recording.json.dump", side_effect=write_then_interrupt
            ),
            self.assertRaises(KeyboardInterrupt),
        ):
            write_recording(output, "json", {}, [], [], {})
        self.assertFalse(output.exists())
        self.assertFalse(output.with_suffix(".json.metadata.json").exists())
        self.assertEqual(list(self.base.glob(".*.partial")), [])

    def test_cli_discover_capture_and_diagnostics_stay_in_simulated_sysfs(self):
        output = self.base / "cli-capture.json"
        config_path = _configuration(
            self.root,
            output,
            {
                "acceleration": str(self.acc),
                "angular_velocity": str(self.gyro),
                "temperature": str(self.tempdev),
            },
            duration_s=0.003,
            max_samples_per_sensor=2,
            capture_context={
                "experiment_label": "simulated-static-fixture",
                "installation_orientation": "flat-z-up",
            },
        )
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(main(["discover", "--root", str(self.root), "--json"]), 0)
            self.assertEqual(
                main(["capture", "--config", str(config_path), "--source-kind", "simulated"]), 0
            )
        sidecar = output.with_suffix(".json.metadata.json")
        self.assertTrue(sidecar.exists())
        self.assertEqual(
            json.loads(sidecar.read_text(encoding="utf-8"))["metadata"]["source"]["kind"],
            "simulated",
        )
        diagnostics_output = io.StringIO()
        with redirect_stdout(diagnostics_output):
            self.assertEqual(main(["diagnostics", str(output)]), 0)
        summary = json.loads(diagnostics_output.getvalue())
        self.assertEqual(summary["software"]["name"], "imu-collector")
        self.assertEqual(summary["software"]["build_commit"], "source-tree")
        self.assertEqual(summary["devices"]["acceleration"]["path"], str(self.acc))
        self.assertEqual(
            summary["configuration_snapshot"].get("capture_context"),
            {"experiment_label": "simulated-static-fixture", "installation_orientation": "flat-z-up"},
        )
        self.assertIn("sampling_frequency", summary["configuration_snapshot"]["effective_configuration"])
        self.assertFalse(summary["sampling_interpretation"]["hardware_output_frequency_proven"])
        self.assertFalse(
            summary["sampling_interpretation"]["hardware_sample_loss_or_duplicate_count_proven"]
        )
        self.assertIn(
            "acceleration",
            summary["sampling_interpretation"]["host_observation_time_range_ns"],
        )
        self.assertEqual(summary["data_file_sha256"], hashlib.sha256(output.read_bytes()).hexdigest())

        version_output = io.StringIO()
        with redirect_stdout(version_output):
            self.assertEqual(main(["version"]), 0)
        self.assertIn("build_commit=source-tree", version_output.getvalue())


if __name__ == "__main__":
    unittest.main()
