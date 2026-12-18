"""End-to-end C5 capture composition over synthetic IIO sysfs and streams."""

import csv
import hashlib
import io
import json
import signal
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from collector.imu_collector import cli
from collector.imu_collector.discovery import inspect_device
from collector.imu_collector.errors import CollectorError, ConfigurationError
from collector.imu_collector.iio_buffer import IioBatch, IioSample, IioScanLayout
from collector.imu_collector.iio_capture import (
    _operation_plan,
    _tcp_sender,
    execute_capture,
    load_iio_capture_config,
    make_lifecycle,
)
from collector.imu_collector.iio_lifecycle import IioFdProbeResult
from imu_wire.protocol import decode_samples


class FakeHal:
    def __init__(self):
        self.current_state = "active"

    def state(self):
        return self.current_state

    def stop_if_active(self):
        was_active = self.current_state == "active"
        self.current_state = "inactive"
        return was_active

    def restore(self, was_active):
        if was_active:
            self.current_state = "active"
        return []


class FakeStream(io.BytesIO):
    def __init__(self, data, fd):
        super().__init__(data)
        self.fd = fd

    def fileno(self):
        return self.fd


class FakeOps:
    def __init__(self, hal):
        self.hal = hal
        self.streams = []
        self.frame_repeats = 1

    def read_text(self, path):
        return Path(path).read_text(encoding="ascii").strip()

    def write_text(self, path, value):
        Path(path).write_text(value + "\n", encoding="ascii")

    def is_writable(self, path):
        return Path(path).exists()

    def device_identity(self, path):
        path = Path(path)
        return {
            "name": self.read_text(path / "name"),
            "driver": (path / "device" / "driver").resolve().name,
            "parent": str((path / "device").resolve()),
        }

    def probe_device_fds(self, _devnode):
        if self.hal.current_state == "active":
            from collector.imu_collector.iio_lifecycle import IioFdOwner

            return IioFdProbeResult(True, (IioFdOwner(52, "sensor_hal_daemon", "9", "/dev/fake"),))
        return IioFdProbeResult(True)

    def open_device(self, devnode):
        path = Path(str(devnode).replace("/dev/", self.sysfs_root + "/"))
        info = inspect_device(path)
        channels = {name for name, attrs in info.scan_elements.items() if attrs.get("en") == "1"}
        # Requested channels are configured immediately before open.
        layout = IioScanLayout.from_device_info(
            info,
            timestamp_unit="ns",
            clock_id="monotonic",
            enabled_channel_names=channels,
        )
        frames = []
        for frame_index in range(self.frame_repeats):
            frame = bytearray(layout.frame_size)
            for channel in layout.channels:
                value = (
                    1_000_000_000 + frame_index * 10_000_000
                    if channel.name == "in_timestamp"
                    else 10
                )
                start = channel.byte_offset
                end = start + channel.scan_type.storage_bytes
                frame[start:end] = value.to_bytes(
                    channel.scan_type.storage_bytes,
                    channel.scan_type.byteorder,
                    signed=channel.scan_type.signed,
                )
            frames.append(bytes(frame))
        stream = FakeStream(b"".join(frames), 200 + len(self.streams))
        self.streams.append(stream)
        return stream


class FakeClock:
    def __init__(self):
        self.value = 1.0

    def monotonic(self):
        return self.value


class FakePoller:
    def __init__(self, clock):
        self.clock = clock
        self.fds = []
        self.did_ready = False

    def register(self, fd, _events):
        self.fds.append(fd)

    def poll(self, _timeout_ms):
        if not self.did_ready:
            self.did_ready = True
            self.clock.value += 0.1
            return [(fd, 1) for fd in self.fds]
        self.clock.value += 2.0
        return []

    def unregister(self, fd):
        self.fds.remove(fd)


def _device(root, selector, prefix, unit_scale):
    path = root / selector
    path.mkdir(parents=True)
    (path / "name").write_text(f"asm330_{prefix}\n", encoding="ascii")
    (path / "sampling_frequency").write_text("104\n", encoding="ascii")
    (path / "sampling_frequency_available").write_text("26 52 104 208\n", encoding="ascii")
    (path / "current_timestamp_clock").write_text("monotonic\n", encoding="ascii")
    scan = path / "scan_elements"
    scan.mkdir()
    for index, channel in enumerate([f"{prefix}_{axis}" for axis in "xyz"] + ["in_timestamp"]):
        (scan / f"{channel}_en").write_text("0\n", encoding="ascii")
        (scan / f"{channel}_index").write_text(f"{index}\n", encoding="ascii")
        scan_type = "le:s64/64>>0" if channel == "in_timestamp" else "le:s16/16>>0"
        (scan / f"{channel}_type").write_text(scan_type + "\n", encoding="ascii")
        if channel != "in_timestamp":
            (path / f"{channel}_raw").write_text("0\n", encoding="ascii")
            (path / f"{channel}_scale").write_text(unit_scale + "\n", encoding="ascii")
    (path / "buffer").mkdir()
    (path / "buffer" / "enable").write_text("0\n", encoding="ascii")
    (path / "buffer" / "length").write_text("4\n", encoding="ascii")
    (path / "buffer" / "watermark").write_text("1\n", encoding="ascii")
    return path


class TestIioCaptureRuntime(TestCase):
    def capture_fixture(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        sysfs = root / "iio"
        sysfs.mkdir()
        acc = _device(sysfs, "iio:device9", "in_accel", "0.00980665")
        gyro = _device(sysfs, "iio:device3", "in_anglvel", "0.000076")
        parent = root / "sensor"
        driver = root / "test_iio_driver"
        parent.mkdir()
        driver.mkdir()
        (parent / "driver").symlink_to(driver)
        for device in (acc, gyro):
            (device / "device").symlink_to(parent)
        config_path = root / "capture.json"
        config_path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "sysfs_root": str(sysfs),
                    "output": str(root / "capture.csv"),
                    "duration_s": 1,
                    "max_samples_per_sensor": 10,
                    "max_output_bytes": 1_000_000,
                    "buffer_length": 8,
                    "watermark": 2,
                    "devices": {
                        "acceleration": {"path": str(acc), "expected_sampling_frequency_hz": 104},
                        "angular_velocity": {
                            "path": str(gyro),
                            "expected_sampling_frequency_hz": 104,
                        },
                    },
                }
            ),
            encoding="utf-8",
        )
        config = load_iio_capture_config(config_path)
        hal = FakeHal()
        ops = FakeOps(hal)
        ops.sysfs_root = str(sysfs)
        lifecycle = make_lifecycle(config, ops=ops, hal=hal)
        return config, lifecycle, ops, hal, (acc, gyro)

    def test_safe_disk_space_change_reuses_approval_digest_and_rechecks_space(self):
        config, lifecycle, _, _, _ = self.capture_fixture()
        with patch(
            "collector.imu_collector.iio_capture.shutil.disk_usage",
            return_value=SimpleNamespace(free=2_000_000),
        ):
            displayed_plan = _operation_plan(config, lifecycle)

        with (
            patch(
                "collector.imu_collector.iio_capture.shutil.disk_usage",
                side_effect=[
                    SimpleNamespace(free=1_500_000),
                    SimpleNamespace(free=1_250_000),
                ],
            ),
            patch.object(lifecycle, "apply") as apply,
        ):
            result = execute_capture(
                config,
                displayed_plan["plan_sha256"],
                lifecycle=lifecycle,
                stop_requested=lambda: True,
            )

        self.assertEqual(result["result"], "interrupted")
        apply.assert_not_called()
        self.assertFalse(config.output.exists())

    def test_capture_rejects_space_below_limit_after_plan_confirmation(self):
        config, lifecycle, _, _, _ = self.capture_fixture()
        with patch(
            "collector.imu_collector.iio_capture.shutil.disk_usage",
            return_value=SimpleNamespace(free=2_000_000),
        ):
            displayed_plan = _operation_plan(config, lifecycle)

        with (
            patch(
                "collector.imu_collector.iio_capture.shutil.disk_usage",
                return_value=SimpleNamespace(free=500_000),
            ),
            patch.object(lifecycle, "apply") as apply,
            self.assertRaisesRegex(ConfigurationError, "output preflight failed"),
        ):
            execute_capture(config, displayed_plan["plan_sha256"], lifecycle=lifecycle)

        apply.assert_not_called()

    def test_capture_rejects_output_created_after_plan_confirmation(self):
        for sidecar, dangling_symlink in (
            (False, False),
            (True, False),
            (False, True),
            (True, True),
        ):
            with self.subTest(sidecar=sidecar, dangling_symlink=dangling_symlink):
                config, lifecycle, _, _, _ = self.capture_fixture()
                displayed_plan = _operation_plan(config, lifecycle)
                destination = (
                    config.output.with_suffix(config.output.suffix + ".metadata.json")
                    if sidecar
                    else config.output
                )
                if dangling_symlink:
                    destination.symlink_to(destination.with_name(destination.name + ".missing"))
                else:
                    destination.write_text("operator data\n", encoding="utf-8")

                with (
                    patch.object(lifecycle, "apply") as apply,
                    self.assertRaisesRegex(ConfigurationError, "output preflight failed"),
                ):
                    execute_capture(config, displayed_plan["plan_sha256"], lifecycle=lifecycle)

                apply.assert_not_called()

    def run_with_sigterm(self, when):
        config, lifecycle, ops, hal, devices = self.capture_fixture()
        clock = FakeClock()
        sender = Mock()
        sender.finish.return_value = {"state": "stopped"}

        def snapshot():
            if when == "before_cleanup":
                signal.raise_signal(signal.SIGTERM)
            return {"state": "running"}

        def finish(*, timeout_s):
            self.assertGreater(timeout_s, 0)
            self.assertTrue(all(stream.closed for stream in ops.streams))
            self.assertEqual(hal.current_state, "inactive")
            signal.raise_signal(signal.SIGTERM)
            return {"state": "stopped"}

        sender.snapshot.side_effect = snapshot
        sender.finish.side_effect = finish

        class SignalPoller(FakePoller):
            def poll(self, timeout_ms):
                if when == "during_capture":
                    if self.did_ready:
                        signal.raise_signal(signal.SIGTERM)
                        return [(fd, 1) for fd in self.fds]
                    return super().poll(timeout_ms)[:1]
                return super().poll(timeout_ms)

        def capture(config, digest, **kwargs):
            return execute_capture(
                config,
                digest,
                **kwargs,
                poller_factory=lambda: SignalPoller(clock),
                monotonic=clock.monotonic,
            )

        original = signal.signal(signal.SIGTERM, lambda *_: self.fail("SIGTERM handler missing"))
        self.addCleanup(signal.signal, signal.SIGTERM, original)
        handler_before_cli = signal.getsignal(signal.SIGTERM)
        digest = _operation_plan(config, lifecycle)["plan_sha256"]
        with (
            patch("collector.imu_collector.iio_capture.make_lifecycle", return_value=lifecycle),
            patch("collector.imu_collector.iio_capture.execute_capture", side_effect=capture),
            patch("collector.imu_collector.iio_capture._tcp_sender", return_value=sender),
            patch.object(cli, "_json_print") as output,
        ):
            code = cli.main(
                [
                    "capture-iio-buffer",
                    "--config",
                    str(config.config_path),
                    "--execute",
                    "--confirm-plan-sha256",
                    digest,
                ]
            )
        self.assertEqual(code, 128 + signal.SIGTERM)
        self.assertIs(signal.getsignal(signal.SIGTERM), handler_before_cli)
        result = output.call_args.args[0]["capture"]
        self.assertEqual(result["result"], "interrupted")
        expected_samples = {"acceleration": 1}
        if when != "during_capture":
            expected_samples["angular_velocity"] = 1
        self.assertEqual(result["samples"], expected_samples)
        recorded = json.loads(Path(result["files"]["sidecar"]).read_text())
        self.assertEqual(recorded["diagnostics"]["capture_status"], "partial_interrupted")
        self.assertEqual(recorded["diagnostics"]["stop_reason"], "SIGTERM")
        self.assertEqual(recorded["diagnostics"]["lifecycle_recovery_errors"], [])
        sender.finish.assert_called_once()
        self.assertEqual(hal.current_state, "active")
        for device in devices:
            self.assertEqual((device / "buffer" / "enable").read_text().strip(), "0")

    def test_sigterm_during_capture_publishes_partial_recording_and_restores(self):
        self.run_with_sigterm("during_capture")

    def test_sigterm_at_cleanup_boundary_and_during_cleanup_is_non_interrupting(self):
        self.run_with_sigterm("before_cleanup")

    def test_sigterm_during_hal_stop_rolls_back_without_configuring_or_opening_devices(self):
        config, lifecycle, ops, hal, _ = self.capture_fixture()
        digest = _operation_plan(config, lifecycle)["plan_sha256"]
        original_stop = hal.stop_if_active

        def stop():
            result = original_stop()
            signal.raise_signal(signal.SIGTERM)
            return result

        original = signal.signal(signal.SIGTERM, lambda *_: self.fail("SIGTERM handler missing"))
        self.addCleanup(signal.signal, signal.SIGTERM, original)
        with (
            patch.object(hal, "stop_if_active", side_effect=stop),
            patch.object(ops, "write_text") as write,
            patch.object(ops, "open_device") as open_device,
            patch("collector.imu_collector.iio_capture.make_lifecycle", return_value=lifecycle),
            patch.object(cli, "_json_print") as output,
        ):
            code = cli.main(
                [
                    "capture-iio-buffer",
                    "--config",
                    str(config.config_path),
                    "--execute",
                    "--confirm-plan-sha256",
                    digest,
                ]
            )
        self.assertEqual(code, 128 + signal.SIGTERM)
        self.assertEqual(hal.current_state, "active")
        write.assert_not_called()
        open_device.assert_not_called()
        result = output.call_args.args[0]["capture"]
        self.assertEqual(result["result"], "interrupted")
        self.assertEqual(result["diagnostics"]["lifecycle_recovery_errors"], [])
        self.assertIsNone(result["files"])

    def test_capture_can_run_in_worker_thread_without_registering_signal_handler(self):
        config, lifecycle, _, _, _ = self.capture_fixture()
        digest = _operation_plan(config, lifecycle)["plan_sha256"]
        clock = FakeClock()

        def capture(config, digest, **kwargs):
            return execute_capture(
                config,
                digest,
                **kwargs,
                poller_factory=lambda: FakePoller(clock),
                monotonic=clock.monotonic,
            )

        with (
            patch("collector.imu_collector.iio_capture.make_lifecycle", return_value=lifecycle),
            patch("collector.imu_collector.iio_capture.execute_capture", side_effect=capture),
            patch.object(cli, "_json_print"),
            ThreadPoolExecutor() as worker,
        ):
            result = worker.submit(
                cli.main,
                [
                    "capture-iio-buffer",
                    "--config",
                    str(config.config_path),
                    "--execute",
                    "--confirm-plan-sha256",
                    digest,
                ],
            )
            self.assertEqual(result.result(timeout=10), 0)

    def test_hal_restore_failure_is_preserved_in_recording(self):
        config, lifecycle, ops, hal, _ = self.capture_fixture()
        clock = FakeClock()
        with (
            patch.object(hal, "restore", return_value=["could not restore Sensor HAL: injected"]),
            self.assertRaisesRegex(CollectorError, "restoration failed"),
        ):
            execute_capture(
                config,
                _operation_plan(config, lifecycle)["plan_sha256"],
                lifecycle=lifecycle,
                poller_factory=lambda: FakePoller(clock),
                monotonic=clock.monotonic,
            )
        self.assertTrue(all(stream.closed for stream in ops.streams))
        self.assertEqual(hal.current_state, "inactive")
        metadata = json.loads(config.output.with_suffix(".csv.metadata.json").read_text())
        self.assertEqual(metadata["diagnostics"]["capture_status"], "partial_failed")
        self.assertEqual(
            metadata["diagnostics"]["lifecycle_recovery_errors"],
            ["could not restore Sensor HAL: injected"],
        )

    def check_close_failure_diagnostics(self, failure, expected_error):
        config, lifecycle, ops, hal, (acc, gyro) = self.capture_fixture()
        clock = FakeClock()
        original_open = ops.open_device
        failed_close = Mock(side_effect=failure)

        def open_device(devnode):
            stream = original_open(devnode)
            if devnode.name == gyro.name:
                stream.close = failed_close
            return stream

        with (
            patch.object(ops, "open_device", side_effect=open_device),
            self.assertRaises(expected_error) as raised,
        ):
            execute_capture(
                config,
                _operation_plan(config, lifecycle)["plan_sha256"],
                lifecycle=lifecycle,
                poller_factory=lambda: FakePoller(clock),
                monotonic=clock.monotonic,
            )
        failed_close.assert_called_once()
        self.assertEqual(hal.current_state, "inactive")
        self.assertEqual((acc / "buffer" / "enable").read_text().strip(), "0")
        self.assertEqual((gyro / "buffer" / "enable").read_text().strip(), "1")
        metadata = json.loads(config.output.with_suffix(".csv.metadata.json").read_text())
        diag = metadata["diagnostics"]
        self.assertEqual(diag["capture_status"], "partial_failed")
        self.assertTrue(
            any(
                str(gyro) in error and "fixture close failure" in error
                for error in diag["lifecycle_recovery_errors"]
            )
        )
        io.BytesIO.close(ops.streams[1])
        return raised.exception

    def test_failed_provider_close_is_preserved_in_recording_and_isolates_device(self):
        self.check_close_failure_diagnostics(OSError("fixture close failure"), CollectorError)

    def test_sigint_during_close_keeps_other_device_cleanup_and_propagates_interrupt(self):
        interrupted = self.check_close_failure_diagnostics(
            KeyboardInterrupt("fixture close failure"), KeyboardInterrupt
        )
        self.assertIsInstance(interrupted.__cause__, CollectorError)
        with (
            patch.object(cli, "_iio_plan_or_capture_with_sigterm_cleanup", side_effect=interrupted),
            patch("sys.stderr", new_callable=io.StringIO) as stderr,
        ):
            self.assertEqual(cli.main(["capture-iio-buffer", "--config", "fixture.json"]), 130)
        self.assertIn("restoration failed", stderr.getvalue())
        self.assertIn("fixture close failure", stderr.getvalue())

    def test_synthetic_iio_capture_records_samples_and_restores_everything(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sysfs_root = root / "sys" / "bus" / "iio" / "devices"
            sysfs_root.mkdir(parents=True)
            acc = _device(sysfs_root, "iio:device9", "in_accel", "0.00980665")
            gyro = _device(sysfs_root, "iio:device3", "in_anglvel", "0.000076")
            parent = root / "hardware" / "sensor"
            driver = root / "drivers" / "test_iio_driver"
            parent.mkdir(parents=True)
            driver.mkdir(parents=True)
            (parent / "driver").symlink_to(driver)
            for device in (acc, gyro):
                (device / "device").symlink_to(parent)
            config_path = root / "capture.json"
            config_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "sysfs_root": str(sysfs_root),
                        "output": str(root / "capture.csv"),
                        "duration_s": 1,
                        "max_samples_per_sensor": 10,
                        "max_output_bytes": 1_000_000,
                        "buffer_length": 8,
                        "watermark": 2,
                        "devices": {
                            "acceleration": {
                                "path": str(acc),
                                "expected_sampling_frequency_hz": 104,
                            },
                            "angular_velocity": {
                                "path": str(gyro),
                                "expected_sampling_frequency_hz": 104,
                            },
                        },
                    }
                ),
                encoding="utf-8",
            )
            config = load_iio_capture_config(config_path)
            hal = FakeHal()
            ops = FakeOps(hal)
            ops.sysfs_root = str(sysfs_root)
            lifecycle = make_lifecycle(config, ops=ops, hal=hal)
            digest = _operation_plan(config, lifecycle)["plan_sha256"]
            clock = FakeClock()
            result = execute_capture(
                config,
                digest,
                lifecycle=lifecycle,
                poller_factory=lambda: FakePoller(clock),
                monotonic=clock.monotonic,
            )
            self.assertEqual(result["result"], "ok")
            self.assertEqual(result["samples"], {"acceleration": 1, "angular_velocity": 1})
            self.assertEqual(hal.current_state, "active")
            self.assertTrue(all(stream.closed for stream in ops.streams))
            data_path = Path(result["files"]["data"])
            sidecar_path = Path(result["files"]["sidecar"])
            data = data_path.read_bytes()
            metadata = json.loads(sidecar_path.read_text(encoding="utf-8"))
            self.assertEqual(metadata["data_file_sha256"], hashlib.sha256(data).hexdigest())
            self.assertEqual(metadata["diagnostics"]["capture_status"], "complete")
            self.assertIn("deg/s", data.decode("utf-8"))
            for device in (acc, gyro):
                self.assertEqual((device / "buffer" / "enable").read_text().strip(), "0")
                self.assertEqual((device / "buffer" / "length").read_text().strip(), "4")

            tcp_config = replace(
                config, tcp_host="127.0.0.1", tcp_port=9101, device_id="synthetic-fixture"
            )
            sender = _tcp_sender(tcp_config, lifecycle.plan_dict(), source_kind="simulated")
            self.assertEqual(
                {stream.sensor: stream.unit for stream in sender.encoder.streams},
                {"acceleration": "m/s^2", "angular_velocity": "deg/s"},
            )
            batch = IioBatch(
                0,
                1,
                (
                    IioSample(
                        "angular_velocity",
                        0,
                        1_000_000_000,
                        "CLOCK_MONOTONIC",
                        {"x": 10, "y": 10, "z": 10},
                        {"x": 1.0, "y": 1.0, "z": 1.0},
                        "deg/s",
                    ),
                ),
                (),
            )
            payload = sender.encoder.encode_batch(batch)
            decoded = decode_samples(payload, sender.encoder.streams)
            self.assertEqual(decoded.blocks[0].samples[0].timestamp_ns, 1_000_000_000)
            self.assertEqual(decoded.blocks[0].samples[0].raw_values, (10, 10, 10))

    def test_sample_cap_is_exact_in_csv_and_tcp_batches(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sysfs_root = root / "sys" / "bus" / "iio" / "devices"
            sysfs_root.mkdir(parents=True)
            acc = _device(sysfs_root, "iio:device9", "in_accel", "0.00980665")
            gyro = _device(sysfs_root, "iio:device3", "in_anglvel", "0.000076")
            parent = root / "hardware" / "sensor"
            driver = root / "drivers" / "test_iio_driver"
            parent.mkdir(parents=True)
            driver.mkdir(parents=True)
            (parent / "driver").symlink_to(driver)
            for device in (acc, gyro):
                (device / "device").symlink_to(parent)
            config_path = root / "capture.json"
            config_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "sysfs_root": str(sysfs_root),
                        "output": str(root / "capture.csv"),
                        "duration_s": 1,
                        "max_samples_per_sensor": 1,
                        "max_output_bytes": 1_000_000,
                        "buffer_length": 8,
                        "watermark": 2,
                        "tcp_host": "127.0.0.1",
                        "tcp_port": 9101,
                        "device_id": "synthetic-cap-test",
                        "devices": {
                            "acceleration": {
                                "path": str(acc),
                                "expected_sampling_frequency_hz": 104,
                            },
                            "angular_velocity": {
                                "path": str(gyro),
                                "expected_sampling_frequency_hz": 104,
                            },
                        },
                    }
                ),
                encoding="utf-8",
            )
            config = load_iio_capture_config(config_path)
            hal = FakeHal()
            ops = FakeOps(hal)
            ops.sysfs_root = str(sysfs_root)
            ops.frame_repeats = 4
            lifecycle = make_lifecycle(config, ops=ops, hal=hal)
            digest = _operation_plan(config, lifecycle)["plan_sha256"]
            clock = FakeClock()

            class CapturingSender:
                def __init__(self):
                    self.batches = []

                def start(self):
                    pass

                def submit(self, batch):
                    self.batches.append(batch)

                def snapshot(self):
                    return {"state": "running"}

                def finish(self, timeout_s):
                    self.timeout_s = timeout_s
                    return {"state": "stopped"}

            sender = CapturingSender()
            with patch("collector.imu_collector.iio_capture._tcp_sender", return_value=sender):
                result = execute_capture(
                    config,
                    digest,
                    lifecycle=lifecycle,
                    poller_factory=lambda: FakePoller(clock),
                    monotonic=clock.monotonic,
                )

            self.assertEqual(result["samples"], {"acceleration": 1, "angular_velocity": 1})
            self.assertEqual(result["gaps"], {"acceleration": 3, "angular_velocity": 3})
            with Path(result["files"]["data"]).open(newline="", encoding="utf-8") as stream:
                rows = list(csv.reader(stream))[1:]
            self.assertEqual(sum(row[0] == "sample" for row in rows), 2)
            self.assertEqual(
                sum(row[0] == "gap" and row[-1] == "capture_sample_limit" for row in rows), 6
            )
            self.assertEqual(sum(len(batch.samples) for batch in sender.batches), 2)
            self.assertEqual(sum(len(batch.gaps) for batch in sender.batches), 6)
            self.assertEqual(hal.current_state, "active")
