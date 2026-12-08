"""Fake-only tests for guarded IIO buffer planning and cleanup."""

import io
import subprocess
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from collector.imu_collector.iio_lifecycle import (
    AndroidInitHalController,
    IioBufferLifecycle,
    IioFdOwner,
    IioFdProbeResult,
    IioHalError,
    IioLifecycleError,
    IioLifecycleRecoveryError,
    IioOwnershipError,
    IioPlanError,
    IioPlanMismatchError,
    SystemdHalController,
    select_hal_controller,
)


class FakeStream(io.BytesIO):
    def __init__(self, content=b""):
        super().__init__(content)
        self.was_closed = False

    def fileno(self):
        return 321

    def close(self):
        self.was_closed = True
        super().close()


class FakeHal:
    def __init__(self, state="active"):
        self.current_state = state
        self.stop_calls = 0
        self.restore_calls = []

    def state(self):
        return self.current_state

    def stop_if_active(self):
        self.stop_calls += 1
        if self.current_state == "active":
            self.current_state = "inactive"
            return True
        return False

    def restore(self, was_active):
        self.restore_calls.append(was_active)
        if was_active:
            self.current_state = "active"
        return []


class FakeLifecycleOps:
    def __init__(self, hal):
        self.hal = hal
        self.writes = []
        self.fail_write_path = None
        self.partial_failure_path = None
        self.fail_restore_paths = set()
        self.incomplete_probe = False
        self.external_owners = ()
        self.streams = []
        self.identity_by_path = {}

    def read_text(self, path):
        return Path(path).read_text(encoding="ascii").strip()

    def write_text(self, path, value):
        path = Path(path)
        current = path.read_text(encoding="ascii").strip()
        restoring = (
            (path.name == "length" and value == "4")
            or (path.name == "watermark" and value == "1")
            or (path.name == "enable" and path.parent.name == "buffer" and value == "0")
        )
        if self.fail_write_path == str(path):
            raise OSError("injected write failure")
        if str(path) in self.fail_restore_paths and restoring:
            raise OSError("injected restore failure")
        self.writes.append((str(path), current, value))
        path.write_text(value + "\n", encoding="ascii")
        if self.partial_failure_path == str(path):
            raise OSError("injected failure after sysfs changed value")

    def is_writable(self, path):
        return Path(path).exists()

    def device_identity(self, path):
        return self.identity_by_path[str(path)]

    def probe_device_fds(self, devnode):
        if self.incomplete_probe:
            return IioFdProbeResult(False, error="injected /proc permission error")
        if self.hal.current_state == "active":
            owner = IioFdOwner(71, "sensor_hal_daemon", "19", str(devnode))
            return IioFdProbeResult(True, (owner,))
        return IioFdProbeResult(True, self.external_owners)

    def open_device(self, devnode):
        stream = FakeStream()
        self.streams.append(stream)
        return stream


class FakeAndroidInitOps:
    def __init__(self, value="running"):
        self.value = value
        self.calls = []

    def getprop(self, key, timeout_s):
        self.calls.append(("getprop", key, timeout_s))
        return self.value

    def setprop(self, key, value, timeout_s):
        self.calls.append(("setprop", key, value, timeout_s))
        if key == "ctl.stop":
            self.value = "stopped"
        elif key == "ctl.start":
            self.value = "running"


def _make_device(root, selector="iio:device17", sensor="accel"):
    path = root / selector
    path.mkdir(parents=True)
    (path / "name").write_text(f"asm330lhh_{sensor}\n", encoding="ascii")
    prefix = "in_accel" if sensor == "accel" else "in_anglvel"
    scale = "0.00980665" if sensor == "accel" else "0.001"
    (path / f"{prefix}_scale").write_text(f"{scale}\n", encoding="ascii")
    (path / f"{prefix}_offset").write_text("0\n", encoding="ascii")
    (path / f"{prefix}_sampling_frequency").write_text("104\n", encoding="ascii")
    (path / f"{prefix}_sampling_frequency_available").write_text(
        "26 52 104 208\n", encoding="ascii"
    )
    (path / "current_timestamp_clock").write_text("monotonic\n", encoding="ascii")
    (path / "buffer").mkdir()
    (path / "buffer" / "enable").write_text("0\n", encoding="ascii")
    (path / "buffer" / "length").write_text("4\n", encoding="ascii")
    (path / "buffer" / "watermark").write_text("1\n", encoding="ascii")
    (path / "scan_elements").mkdir()
    channel_names = [f"{prefix}_{axis}" for axis in "xyz"] + ["in_timestamp"]
    for index, channel in enumerate(channel_names):
        scan = path / "scan_elements"
        (scan / f"{channel}_en").write_text("0\n", encoding="ascii")
        (scan / f"{channel}_index").write_text(f"{index}\n", encoding="ascii")
        scan_type = "le:s64/64>>0" if channel == "in_timestamp" else "le:s16/16>>0"
        (scan / f"{channel}_type").write_text(f"{scan_type}\n", encoding="ascii")
        if channel != "in_timestamp":
            (path / f"{channel}_raw").write_text("0\n", encoding="ascii")
    return path


def _request(path, sensor="accel"):
    prefix = "in_accel" if sensor == "accel" else "in_anglvel"
    physical_unit = "m/s^2" if sensor == "accel" else "rad/s"
    channels = [f"{prefix}_{axis}" for axis in "xyz"] + ["in_timestamp"]
    return {
        "path": str(path),
        "device_name": f"asm330lhh_{sensor}",
        "expected_driver": "st_asm330lhh_i2c",
        "expected_parent": "/sys/devices/platform/i2c-7/7-006a",
        "channels": channels,
        "length": 256,
        "watermark": 16,
        "timestamp_unit": "ns",
        "clock_id": "CLOCK_MONOTONIC",
        "units": {f"{prefix}_{axis}": physical_unit for axis in "xyz"},
        "scale_offset_paths": {
            f"{prefix}_{axis}": {
                "scale": str(path / f"{prefix}_scale"),
                "offset": str(path / f"{prefix}_offset"),
            }
            for axis in "xyz"
        },
        "sampling_frequency_path": f"{prefix}_sampling_frequency",
        "sampling_frequency_available_path": f"{prefix}_sampling_frequency_available",
        "requested_frequency_hz": 104,
        "effective_frequency_hz": 104,
        "sampling_frequency_available": "26 52 104 208",
    }


class TestIioBufferLifecycle(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.sysfs_root = Path(self.temp.name) / "sys" / "bus" / "iio" / "devices"
        self.sysfs_root.mkdir(parents=True)
        self.device = _make_device(self.sysfs_root)
        self.hal = FakeHal("active")
        self.ops = FakeLifecycleOps(self.hal)
        self.ops.identity_by_path[str(self.device)] = {
            "name": "asm330lhh_accel",
            "driver": "st_asm330lhh_i2c",
            "parent": "/sys/devices/platform/i2c-7/7-006a",
        }
        self.request = {
            "schema_version": 1,
            "sysfs_root": str(self.sysfs_root),
            "devices": [_request(self.device)],
        }

    def lifecycle(self):
        return IioBufferLifecycle(self.request, ops=self.ops, hal=self.hal)

    def test_plan_is_read_only_and_digest_covers_controls_and_rate_readback(self):
        lifecycle = self.lifecycle()
        before = {
            path: Path(path).read_text(encoding="ascii")
            for path in (
                self.device / "buffer" / "enable",
                self.device / "buffer" / "length",
                self.device / "buffer" / "watermark",
                self.device / "in_accel_sampling_frequency",
            )
        }
        plan = lifecycle.plan_dict()
        digest = lifecycle.plan_sha256
        self.assertEqual(self.ops.writes, [])
        self.assertEqual(plan["devices"][0]["requested_frequency_hz"], 104.0)
        self.assertEqual(plan["devices"][0]["effective_frequency_hz"], 104.0)
        self.assertEqual(plan["devices"][0]["sampling_frequency_available"], "26 52 104 208")
        self.assertTrue(plan["devices"][0]["rate_eligible"])
        write_paths = {item["path"] for item in plan["devices"][0]["attributes"]["write_plan"]}
        self.assertTrue(all("sampling_frequency" not in path for path in write_paths))
        self.assertEqual(lifecycle.plan_sha256, digest)
        for path, value in before.items():
            self.assertEqual(Path(path).read_text(encoding="ascii"), value)

    def test_wrong_digest_does_not_stop_hal_or_write_sysfs(self):
        lifecycle = self.lifecycle()
        lifecycle.plan_dict()
        with self.assertRaises(IioPlanMismatchError):
            lifecycle.apply("0" * 64, lambda _event: None)
        self.assertEqual(self.hal.stop_calls, 0)
        self.assertEqual(self.ops.writes, [])

    def test_apply_writes_only_allowlisted_attributes_and_restore_restarts_original_hal(self):
        lifecycle = self.lifecycle()
        plan = lifecycle.plan_dict()
        journal = []
        sessions = lifecycle.apply(lifecycle.plan_sha256, journal.append)
        self.assertEqual(len(sessions), 1)
        device_path, fd, provider = sessions[0]
        self.assertEqual(device_path, str(self.device))
        self.assertEqual(fd, 321)
        self.assertEqual(provider.layout.clock_id, "CLOCK_MONOTONIC")
        self.assertEqual(self.hal.current_state, "inactive")
        allowed = ("/scan_elements/", "/buffer/length", "/buffer/watermark", "/buffer/enable")
        self.assertTrue(
            all(any(path_part in path for path_part in allowed) for path, _, _ in self.ops.writes)
        )
        self.assertTrue(all("sampling_frequency" not in path for path, _, _ in self.ops.writes))
        self.assertEqual(
            [Path(event["path"]).name for event in journal if event["event"] == "before_write"][-1],
            "enable",
        )
        enabled_positions = [
            index
            for index, (path, _, value) in enumerate(self.ops.writes)
            if path.endswith("/buffer/enable") and value == "1"
        ]
        non_enable_positions = [
            index
            for index, (path, _, _) in enumerate(self.ops.writes)
            if not path.endswith("/buffer/enable")
        ]
        self.assertTrue(enabled_positions)
        self.assertGreater(min(enabled_positions), max(non_enable_positions))
        self.assertEqual(self.device.joinpath("buffer", "enable").read_text().strip(), "1")
        self.assertEqual(lifecycle.restore(journal.append), [])
        self.assertTrue(self.ops.streams[0].was_closed)
        self.assertEqual(self.device.joinpath("buffer", "enable").read_text().strip(), "0")
        self.assertEqual(self.device.joinpath("buffer", "length").read_text().strip(), "4")
        self.assertEqual(self.device.joinpath("buffer", "watermark").read_text().strip(), "1")
        self.assertEqual(self.hal.current_state, "active")
        self.assertEqual(self.hal.restore_calls, [True])
        self.assertFalse(plan["devices"][0]["rate_eligible"] is False)

    def test_originally_inactive_hal_is_never_started_during_recovery(self):
        self.hal.current_state = "inactive"
        lifecycle = self.lifecycle()
        sessions = lifecycle.apply(lifecycle.plan_sha256, lambda _event: None)
        self.assertEqual(self.hal.stop_calls, 0)
        self.assertEqual(lifecycle.restore(), [])
        self.assertEqual(self.hal.current_state, "inactive")
        self.assertEqual(self.hal.restore_calls, [False])
        sessions[0][2].stop()

    def test_enabled_buffer_mirror_bad_identity_and_incomplete_proc_fail_closed(self):
        (self.device / "buffer" / "enable").write_text("1\n", encoding="ascii")
        with self.assertRaises(IioOwnershipError):
            self.lifecycle().plan_dict()
        (self.device / "buffer" / "enable").write_text("0\n", encoding="ascii")
        mirror_request = {
            **self.request,
            "devices": [{**self.request["devices"][0], "device_name": "accel_mirror"}],
        }
        with self.assertRaises(IioOwnershipError):
            IioBufferLifecycle(mirror_request, ops=self.ops, hal=self.hal).plan_dict()
        self.ops.identity_by_path[str(self.device)]["driver"] = "unexpected"
        with self.assertRaises(IioOwnershipError):
            self.lifecycle().plan_dict()
        self.ops.identity_by_path[str(self.device)]["driver"] = "st_asm330lhh_i2c"
        self.ops.incomplete_probe = True
        with self.assertRaises(IioOwnershipError):
            self.lifecycle().plan_dict()
        self.assertEqual(self.ops.writes, [])

    def test_non_hal_fd_owner_refuses_plan_without_hal_side_effect(self):
        self.ops.external_owners = (IioFdOwner(82, "other-daemon", "4", "/dev/iio:device17"),)
        self.hal.current_state = "inactive"
        with self.assertRaises(IioOwnershipError):
            self.lifecycle().plan_dict()
        self.assertEqual(self.hal.stop_calls, 0)
        self.assertEqual(self.ops.writes, [])

    def test_unavailable_or_changed_timestamp_clock_fails_closed(self):
        (self.device / "current_timestamp_clock").unlink()
        with self.assertRaises(IioPlanError):
            self.lifecycle().plan_dict()
        (self.device / "current_timestamp_clock").write_text("boottime\n", encoding="ascii")
        with self.assertRaises(IioPlanError):
            self.lifecycle().plan_dict()
        self.assertEqual(self.ops.writes, [])

    def test_rate_mismatch_is_reported_in_plan_but_cannot_be_applied(self):
        self.request["devices"][0]["requested_frequency_hz"] = 208
        lifecycle = self.lifecycle()
        plan = lifecycle.plan_dict()
        self.assertFalse(plan["devices"][0]["rate_eligible"])
        with self.assertRaises(IioPlanError):
            lifecycle.apply(lifecycle.plan_sha256, lambda _event: None)
        self.assertEqual(self.hal.stop_calls, 0)
        self.assertEqual(self.ops.writes, [])

    def test_write_failure_rolls_back_attributes_and_restores_hal(self):
        lifecycle = self.lifecycle()
        lifecycle.plan_dict()
        self.ops.fail_write_path = str(self.device / "buffer" / "watermark")
        with self.assertRaises(IioLifecycleError):
            lifecycle.apply(lifecycle.plan_sha256, lambda _event: None)
        self.assertEqual(self.device.joinpath("buffer", "enable").read_text().strip(), "0")
        self.assertEqual(self.device.joinpath("buffer", "length").read_text().strip(), "4")
        self.assertEqual(self.device.joinpath("buffer", "watermark").read_text().strip(), "1")
        self.assertEqual(self.hal.current_state, "active")

    def test_restore_failure_is_distinct_and_keeps_hal_stopped(self):
        lifecycle = self.lifecycle()
        lifecycle.plan_dict()
        self.ops.fail_write_path = str(self.device / "buffer" / "watermark")
        self.ops.fail_restore_paths.add(str(self.device / "buffer" / "length"))
        with self.assertRaises(IioLifecycleRecoveryError) as raised:
            lifecycle.apply(lifecycle.plan_sha256, lambda _event: None)
        self.assertTrue(raised.exception.recovery_errors)
        self.assertEqual(lifecycle.restore(), list(raised.exception.recovery_errors))
        self.assertEqual(self.hal.current_state, "inactive")

    def add_second_device(self):
        second = _make_device(self.sysfs_root, selector="iio:device18", sensor="gyro")
        self.request["devices"].append(_request(second, sensor="gyro"))
        self.ops.identity_by_path[str(second)] = {
            "name": "asm330lhh_gyro",
            "driver": "st_asm330lhh_i2c",
            "parent": "/sys/devices/platform/i2c-7/7-006a",
        }
        return second

    def assert_restored(self, device):
        self.assertEqual((device / "buffer" / "enable").read_text().strip(), "0")
        self.assertEqual((device / "buffer" / "length").read_text().strip(), "4")
        self.assertEqual((device / "buffer" / "watermark").read_text().strip(), "1")
        self.assertTrue(
            all(p.read_text().strip() == "0" for p in device.glob("scan_elements/*_en"))
        )

    def test_second_device_configuration_failure_restores_both_without_any_enable(self):
        second = self.add_second_device()
        lifecycle = self.lifecycle()
        self.ops.fail_write_path = str(second / "buffer" / "watermark")
        with self.assertRaises(IioLifecycleError):
            lifecycle.apply(lifecycle.plan_sha256, lambda _: None)
        self.assertFalse(any(Path(path).name == "enable" for path, *_ in self.ops.writes))
        for device in (self.device, second):
            self.assert_restored(device)
        self.assertEqual(self.hal.current_state, "active")

    def test_second_enable_partial_failure_disables_both_devices(self):
        second = self.add_second_device()
        lifecycle = self.lifecycle()
        self.ops.partial_failure_path = str(second / "buffer" / "enable")
        original_write = self.ops.write_text

        def write(path, value):
            if value == "0" and path.name == "enable":
                self.ops.partial_failure_path = None
            original_write(path, value)

        with (
            patch.object(self.ops, "write_text", side_effect=write),
            self.assertRaisesRegex(IioLifecycleError, "after sysfs changed"),
        ):
            lifecycle.apply(lifecycle.plan_sha256, lambda _: None)
        for device in (self.device, second):
            enable = str(device / "buffer" / "enable")
            self.assertIn((enable, "0", "1"), self.ops.writes)
            self.assertIn((enable, "1", "0"), self.ops.writes)
            self.assert_restored(device)
        self.assertEqual(self.hal.current_state, "active")

    def test_all_devices_configure_in_phases_and_verify_before_first_enable(self):
        second = self.add_second_device()
        lifecycle = self.lifecycle()
        self.ops.writes.clear()
        original_write = self.ops.write_text

        def write(path, value):
            if path.name == "enable":
                for device in (self.device, second):
                    self.assertEqual((device / "buffer" / "length").read_text().strip(), "256")
                    self.assertEqual((device / "buffer" / "watermark").read_text().strip(), "16")
                    self.assertTrue(
                        all(p.read_text().strip() == "1" for p in device.glob("scan_elements/*_en"))
                    )
            original_write(path, value)

        with patch.object(self.ops, "write_text", side_effect=write):
            lifecycle.apply(lifecycle.plan_sha256, lambda _: None)
        self.assertEqual(
            [
                Path(path).name if Path(path).parent.name == "buffer" else "scan"
                for path, *_ in self.ops.writes
            ],
            ["scan"] * 8 + ["length"] * 2 + ["watermark"] * 2 + ["enable"] * 2,
        )
        self.assertEqual(lifecycle.restore(), [])

    def test_implicit_change_to_unplanned_control_blocks_enable_and_hal_restart(self):
        second = self.add_second_device()
        (second / "buffer" / "watermark").write_text("16\n")
        lifecycle = self.lifecycle()
        original_write = self.ops.write_text

        def write(path, value):
            original_write(path, value)
            if path == second / "buffer" / "length" and value == "256":
                (second / "buffer" / "watermark").write_text("8\n")

        with (
            patch.object(self.ops, "write_text", side_effect=write),
            self.assertRaisesRegex(IioLifecycleRecoveryError, "verify restored.*watermark"),
        ):
            lifecycle.apply(lifecycle.plan_sha256, lambda _: None)
        self.assertFalse(any(Path(path).name == "enable" for path, *_ in self.ops.writes))
        self.assert_restored(self.device)
        self.assertEqual(self.hal.restore_calls, [])

    def test_rebound_device_is_isolated_before_any_recovery_write(self):
        second = self.add_second_device()
        lifecycle = self.lifecycle()
        lifecycle.apply(lifecycle.plan_sha256, lambda _: None)
        self.ops.identity_by_path[str(second)]["parent"] = "/sys/devices/replacement"
        writes_before = len(self.ops.writes)
        errors = lifecycle.restore()
        self.assertTrue(
            any(str(second) in error and "identity changed" in error for error in errors)
        )
        self.assertTrue(
            all(
                Path(path).is_relative_to(self.device)
                for path, *_ in self.ops.writes[writes_before:]
            )
        )
        self.assert_restored(self.device)
        self.assertEqual((second / "buffer" / "enable").read_text().strip(), "1")
        self.assertEqual(self.hal.restore_calls, [])

    def test_control_drift_is_not_overwritten_with_stale_confirmed_before(self):
        second = self.add_second_device()
        lifecycle = self.lifecycle()
        original_write = self.ops.write_text
        length = second / "buffer" / "length"

        def write(path, value):
            original_write(path, value)
            if path == self.device / "buffer" / "length" and value == "256":
                length.write_text("512\n")

        with (
            patch.object(self.ops, "write_text", side_effect=write),
            self.assertRaisesRegex(IioLifecycleRecoveryError, "control changed before write"),
        ):
            lifecycle.apply(lifecycle.plan_sha256, lambda _: None)
        self.assertFalse(any(path == str(length) for path, *_ in self.ops.writes))
        self.assertEqual(length.read_text().strip(), "512")
        self.assert_restored(self.device)
        self.assertEqual(self.hal.restore_calls, [])

    def test_fd_owner_before_recovery_isolates_device(self):
        second = self.add_second_device()
        lifecycle = self.lifecycle()
        lifecycle.apply(lifecycle.plan_sha256, lambda _: None)
        owner = IioFdOwner(88, "other", "4", str(second))
        with patch.object(
            self.ops,
            "probe_device_fds",
            side_effect=lambda path: IioFdProbeResult(
                True,
                (owner,) if path.name == second.name else (),
            ),
        ):
            errors = lifecycle.restore()
        self.assertTrue(
            any(str(second) in error and "another process" in error for error in errors)
        )
        self.assert_restored(self.device)
        self.assertEqual((second / "buffer" / "enable").read_text().strip(), "1")
        self.assertEqual(self.hal.restore_calls, [])

    def test_late_fd_owner_blocks_hal_restart_even_if_local_readers_closed(self):
        second = self.add_second_device()
        lifecycle = self.lifecycle()
        lifecycle.apply(lifecycle.plan_sha256, lambda _: None)
        owner = IioFdOwner(88, "other", "4", str(second))
        empty = IioFdProbeResult(True)
        with patch.object(
            self.ops,
            "probe_device_fds",
            side_effect=[
                empty,
                empty,
                empty,
                IioFdProbeResult(True, (owner,)),
            ],
        ):
            self.assertTrue(any("verify released" in error for error in lifecycle.restore()))
        for device in (self.device, second):
            self.assert_restored(device)
        self.assertTrue(all(stream.closed for stream in self.ops.streams))
        self.assertEqual(self.hal.restore_calls, [])

    def test_close_failure_isolates_only_that_device_and_preserves_recovery_result(self):
        second = self.add_second_device()
        lifecycle = self.lifecycle()
        lifecycle.apply(lifecycle.plan_sha256, lambda _: None)
        failed_stream = self.ops.streams[1]
        with patch.object(
            failed_stream, "close", side_effect=OSError("close uncertainty")
        ) as close:
            writes_before = len(self.ops.writes)
            errors = lifecycle.restore()
            self.assertEqual(lifecycle.restore(), errors)
            close.assert_called_once()
        self.assertFalse(failed_stream.closed)
        self.assertTrue(self.ops.streams[0].closed)
        self.assertIn(str(second), errors[0])
        self.assertIn("close uncertainty", errors[0])
        self.assertTrue(
            all(
                Path(path).is_relative_to(self.device)
                for path, *_ in self.ops.writes[writes_before:]
            )
        )
        self.assert_restored(self.device)
        self.assertEqual((second / "buffer" / "enable").read_text().strip(), "1")
        self.assertIn(second / "buffer" / "enable", lifecycle._enabled_paths)
        self.assertEqual([item[0] for item in lifecycle._opened], [second])
        self.assertEqual(self.hal.restore_calls, [])

    def test_both_devices_report_independent_configuration_restore_failures(self):
        second = self.add_second_device()
        lifecycle = self.lifecycle()
        lifecycle.apply(lifecycle.plan_sha256, lambda _: None)
        paths = [str(device / "buffer" / "length") for device in (self.device, second)]
        self.ops.fail_restore_paths.update(paths)
        errors = lifecycle.restore()
        self.assertEqual(len(errors), 3)
        self.assertTrue(all(any(path in error for error in errors) for path in paths))
        self.assertTrue(all(stream.closed for stream in self.ops.streams))
        self.assertEqual(self.hal.restore_calls, [])

    def test_one_device_config_restore_failure_still_restores_other_device(self):
        second = self.add_second_device()
        lifecycle = self.lifecycle()
        lifecycle.apply(lifecycle.plan_sha256, lambda _: None)
        self.ops.fail_restore_paths.add(str(second / "buffer" / "enable"))
        self.assertTrue(lifecycle.restore())
        self.assert_restored(self.device)
        self.assertEqual((second / "buffer" / "length").read_text().strip(), "256")
        self.assertEqual(self.hal.restore_calls, [])


class TestAndroidInitHalController(TestCase):
    def test_only_fixed_sensor_hal_is_stopped_and_original_active_state_restored(self):
        ops = FakeAndroidInitOps("running")
        states = iter([0.0, 0.0, 0.0, 0.0, 0.0])
        controller = AndroidInitHalController(
            ops,
            timeout_s=1,
            poll_interval_s=0.01,
            monotonic=lambda: next(states),
            sleep=lambda _seconds: None,
        )
        self.assertEqual(controller.state(), "active")
        self.assertTrue(controller.stop_if_active())
        self.assertEqual(controller.state(), "inactive")
        self.assertEqual(controller.restore(True), [])
        self.assertEqual(ops.value, "running")
        set_calls = [call for call in ops.calls if call[0] == "setprop"]
        self.assertEqual(
            set_calls,
            [
                ("setprop", "ctl.stop", "sensor_hal_daemon", 1),
                ("setprop", "ctl.start", "sensor_hal_daemon", 1),
            ],
        )

    def test_unknown_hal_state_fails_closed(self):
        ops = FakeAndroidInitOps("restarting")
        controller = AndroidInitHalController(ops)
        with self.assertRaises(IioHalError):
            controller.state()
        self.assertFalse(any(call[0] == "setprop" for call in ops.calls))

    def test_originally_stopped_service_is_not_started(self):
        ops = FakeAndroidInitOps("stopped")
        controller = AndroidInitHalController(ops)
        self.assertFalse(controller.stop_if_active())
        self.assertEqual(controller.restore(False), [])
        self.assertEqual(ops.value, "stopped")
        self.assertFalse(any(call[0] == "setprop" for call in ops.calls))


class FakeSystemd:
    def __init__(self):
        self.current_state = "active"
        self.pids = "71"
        self.calls = []
        self.fail = {}
        self.no_transition = set()
        self.after_stop_timeout = []
        self.pending_states = []

    def __call__(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        if argv == ["pidof", "sensor_hal_daemon"]:
            return subprocess.CompletedProcess(argv, 0 if self.pids else 1, self.pids, "")
        command, unit = argv[-2:]
        assert argv[:-2] == ["systemctl", "--system", "--no-ask-password"]
        assert unit == "sensor_hal_daemon.service"
        failure = self.fail.get(command)
        if failure == "timeout":
            if command == "stop":
                self.pending_states = list(self.after_stop_timeout)
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        if isinstance(failure, FileNotFoundError):
            self.current_state, self.pids = "inactive", ""
            raise failure
        if failure:
            return subprocess.CompletedProcess(argv, failure, "", "command failed")
        if command == "is-active":
            if self.pending_states:
                self.current_state = self.pending_states.pop(0)
                if self.current_state == "inactive":
                    self.pids = ""
            return subprocess.CompletedProcess(
                argv, 0 if self.current_state == "active" else 3, self.current_state, ""
            )
        assert command in {"start", "stop"}, command
        if command not in self.no_transition:
            self.current_state = "active" if command == "start" else "inactive"
            self.pids = "71" if command == "start" else ""
        return subprocess.CompletedProcess(argv, 0, "", "")

    @property
    def mutations(self):
        return [argv[-2] for argv, _ in self.calls if argv[-2] in {"start", "stop"}]


class TestSystemdHalController(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.proc = self.root / "proc"
        (self.proc / "1").mkdir(parents=True)
        (self.proc / "1" / "comm").write_text("systemd\n", encoding="ascii")
        (self.proc / "71").mkdir()
        self.cgroup = self.proc / "71" / "cgroup"
        self.cgroup.write_text("0::/system.slice/sensor_hal_daemon.service\n", encoding="ascii")
        self.manager = FakeSystemd()
        patcher = patch("subprocess.run", side_effect=self.manager)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.hal = select_hal_controller(timeout_s=2, proc_root=self.proc)
        self.assertIsInstance(self.hal, SystemdHalController)

    def lifecycle(self):
        sysfs = self.root / "iio"
        device = _make_device(sysfs)
        ops = FakeLifecycleOps(self.manager)
        ops.identity_by_path[str(device)] = {
            "name": "asm330lhh_accel",
            "driver": "st_asm330lhh_i2c",
            "parent": "/sys/devices/platform/i2c-7/7-006a",
        }
        lifecycle = IioBufferLifecycle(
            {"schema_version": 1, "sysfs_root": str(sysfs), "devices": [_request(device)]},
            ops=ops,
            hal=self.hal,
        )
        return lifecycle, ops, device

    def test_active_state_and_pid_bound_into_read_only_plan(self):
        lifecycle, ops, _ = self.lifecycle()
        self.assertEqual(
            lifecycle.plan_dict()["hal"],
            {
                "backend": "systemd",
                "service": "sensor_hal_daemon.service",
                "initial_state": "active",
                "pids": [71],
                "timeout_s": 2,
            },
        )
        self.assertEqual(self.manager.mutations, [])
        self.assertEqual(ops.writes, [])
        timeouts = [kwargs["timeout"] for _, kwargs in self.manager.calls]
        self.assertTrue(all(0 < value <= 2 for value in timeouts))
        self.assertLessEqual(timeouts[1], timeouts[0])

    def test_v1_systemd_cgroup(self):
        self.cgroup.write_text(
            "4:name=systemd:/system.slice/sensor_hal_daemon.service\n0::/\n",
            encoding="ascii",
        )
        self.assertEqual(self.hal.state(), "active")

    def test_inactive_state_stays_inactive(self):
        self.manager.current_state = "inactive"
        self.manager.pids = ""
        self.assertEqual(self.hal.state(), "inactive")
        self.assertFalse(self.hal.stop_if_active())
        self.assertEqual(self.hal.restore(False), [])
        self.assertEqual(self.manager.mutations, [])

    def test_active_without_process_is_unknown_and_blocks_plan(self):
        self.manager.pids = ""
        self.assertEqual(self.hal.state(), "unknown")
        lifecycle, ops, _ = self.lifecycle()
        with self.assertRaisesRegex(IioOwnershipError, "pidof"):
            lifecycle.plan_dict()
        self.assertEqual(ops.writes, [])
        self.assertEqual(self.manager.mutations, [])

    def test_inactive_with_residual_process_is_unknown(self):
        self.manager.current_state = "inactive"
        self.assertEqual(self.hal.state(), "unknown")
        self.assertIn("pidof", self.hal.state_error)

    def test_cgroup_mismatch_or_missing_pid_is_unknown(self):
        self.cgroup.write_text(
            "0::/system.slice/sensor_hal_daemon.service.other\n", encoding="ascii"
        )
        self.assertEqual(self.hal.state(), "unknown")
        self.assertIn("outside", self.hal.state_error)
        self.manager.pids = "91"
        self.assertEqual(self.hal.state(), "unknown")

    def test_is_active_timeout_and_command_failure(self):
        for error in ("timeout", 4, 127):
            with self.subTest(error=error):
                self.manager.fail["is-active"] = error
                self.assertEqual(self.hal.state(), "unknown")
                self.assertEqual(self.manager.mutations, [])

    def test_replaced_pid_is_not_stopped(self):
        self.assertEqual(self.hal.state(), "active")
        replacement = self.proc / "72"
        replacement.mkdir()
        (replacement / "cgroup").write_bytes(self.cgroup.read_bytes())
        self.manager.pids = "72"
        with self.assertRaisesRegex(IioHalError, "PIDs changed"):
            self.hal.stop_if_active()
        self.assertEqual(self.manager.mutations, [])

    def test_same_name_fd_owner_must_be_an_attested_pid(self):
        lifecycle, _, _ = self.lifecycle()
        replacement = self.proc / "72"
        replacement.mkdir()
        (replacement / "cgroup").write_bytes(self.cgroup.read_bytes())
        self.manager.pids = "72"
        with self.assertRaisesRegex(IioOwnershipError, "non-HAL process"):
            lifecycle.plan_dict()
        self.assertEqual(self.manager.mutations, [])

    def test_stop_command_failure_blocks_iio_and_rolls_back_service(self):
        lifecycle, ops, _ = self.lifecycle()
        self.manager.fail["stop"] = 1
        with self.assertRaisesRegex(IioHalError, "systemctl stop"):
            lifecycle.apply(lifecycle.plan_sha256, lambda _: None)
        self.assertEqual(ops.writes, [])
        self.assertEqual(self.manager.current_state, "active")
        self.assertEqual(self.manager.mutations, ["stop", "start"])

    def test_stop_timeout_requests_recovery_even_if_service_still_active(self):
        lifecycle, ops, _ = self.lifecycle()
        self.manager.fail["stop"] = "timeout"
        with self.assertRaisesRegex(IioHalError, "systemctl stop"):
            lifecycle.apply(lifecycle.plan_sha256, lambda _: None)
        self.assertEqual(ops.writes, [])
        self.assertEqual(self.manager.mutations, ["stop", "start"])

    def test_timed_out_stop_recovers_after_manager_transition(self):
        lifecycle, ops, _ = self.lifecycle()
        self.manager.fail["stop"] = "timeout"
        self.manager.after_stop_timeout = ["deactivating", "inactive"]
        with self.assertRaisesRegex(IioHalError, "systemctl stop"):
            lifecycle.apply(lifecycle.plan_sha256, lambda _: None)
        self.assertEqual(ops.writes, [])
        self.assertEqual(self.manager.current_state, "active")
        self.assertEqual(self.manager.mutations, ["stop", "start"])

    def test_stop_without_dispatch_does_not_claim_external_service_change(self):
        lifecycle, ops, _ = self.lifecycle()
        self.manager.fail["stop"] = FileNotFoundError("systemctl absent at launch")
        with self.assertRaisesRegex(IioLifecycleRecoveryError, "before any stop request"):
            lifecycle.apply(lifecycle.plan_sha256, lambda _: None)
        self.assertEqual(ops.writes, [])
        self.assertEqual(self.manager.mutations, ["stop"])

    def test_unexpected_buffer_enable_blocks_settings_restore_and_hal_restart(self):
        lifecycle, ops, device = self.lifecycle()
        lifecycle.apply(lifecycle.plan_sha256, lambda _: None)
        (device / "buffer" / "enable").write_text("2\n", encoding="ascii")
        writes_before = list(ops.writes)
        errors = lifecycle.restore()
        self.assertTrue(any("unexpected buffer enable" in error for error in errors))
        self.assertEqual(ops.writes, writes_before)
        self.assertEqual(self.manager.current_state, "inactive")
        self.assertEqual(self.manager.mutations, ["stop"])

    def test_successful_stop_command_without_transition_fails_confirmation(self):
        self.manager.no_transition.add("stop")
        with self.assertRaisesRegex(IioHalError, "did not confirm inactive"):
            self.hal.stop_if_active()

    def test_recovery_failure_is_reported(self):
        self.assertTrue(self.hal.stop_if_active())
        self.manager.fail["start"] = 1
        self.assertIn("systemctl start", self.hal.restore(True)[0])
        self.assertEqual(self.manager.current_state, "inactive")

    def test_abnormal_exit_restores_original_active_service(self):
        lifecycle, ops, device = self.lifecycle()
        ops.fail_write_path = str(device / "buffer" / "watermark")
        with self.assertRaises(IioLifecycleError):
            lifecycle.apply(lifecycle.plan_sha256, lambda _: None)
        self.assertEqual((device / "buffer" / "enable").read_text().strip(), "0")
        self.assertEqual((device / "buffer" / "length").read_text().strip(), "4")
        self.assertEqual(self.manager.current_state, "active")
        self.assertEqual(self.manager.mutations, ["stop", "start"])

    def test_android_selection_remains_available(self):
        (self.proc / "1" / "comm").write_text("init\n", encoding="ascii")
        controller = select_hal_controller(timeout_s=4, proc_root=self.proc)
        self.assertIsInstance(controller, AndroidInitHalController)
        self.assertEqual(controller.timeout_s, 4)
        self.assertEqual(self.manager.calls, [])
