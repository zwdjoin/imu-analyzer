"""C5 plan/config tests use synthetic sysfs trees only."""

import json
import math
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from collector.imu_collector.errors import ConfigurationError
from collector.imu_collector.iio_capture import (
    _operation_plan,
    _read_discovered_numeric_attribute,
    build_lifecycle_request,
    build_plan_spec,
    load_iio_capture_config,
)
from collector.imu_collector.iio_lifecycle import LocalIioLifecycleOps


def _make_device(root: Path, selector: str, sensor: str, name: str | None = None):
    path = root / selector
    path.mkdir(parents=True)
    (path / "name").write_text(name or sensor, encoding="ascii")
    (path / "sampling_frequency").write_text("104\n", encoding="ascii")
    (path / "sampling_frequency_available").write_text("26 52 104 208\n", encoding="ascii")
    (path / "current_timestamp_clock").write_text("monotonic\n", encoding="ascii")
    scan = path / "scan_elements"
    scan.mkdir()
    if sensor == "acceleration":
        prefix = "in_accel"
        unit_scale = "0.00980665"
    else:
        prefix = "in_anglvel"
        unit_scale = "0.000076"
    for index, axis in enumerate("xyz"):
        raw_name = f"{prefix}_{axis}"
        (path / f"{raw_name}_raw").write_text("0\n", encoding="ascii")
        (path / f"{raw_name}_scale").write_text(unit_scale, encoding="ascii")
        (path / f"{raw_name}_offset").write_text("2\n", encoding="ascii")
        (scan / f"{raw_name}_en").write_text("0\n", encoding="ascii")
        (scan / f"{raw_name}_index").write_text(f"{index}\n", encoding="ascii")
        (scan / f"{raw_name}_type").write_text("le:s16/16>>0\n", encoding="ascii")
    timestamp_index = 3
    for suffix, value in (("en", "0"), ("index", str(timestamp_index)), ("type", "le:s64/64>>0")):
        (scan / f"in_timestamp_{suffix}").write_text(value + "\n", encoding="ascii")
    return path


def _config(path: Path, root: Path, acc: Path, gyro: Path, **overrides):
    document = {
        "schema_version": 1,
        "sysfs_root": str(root),
        "output": str(path.parent / "recording.csv"),
        "duration_s": 10,
        "max_samples_per_sensor": 1200,
        "buffer_length": 512,
        "watermark": 64,
        "devices": {
            "acceleration": {"path": str(acc), "expected_sampling_frequency_hz": 104},
            "angular_velocity": {"path": str(gyro), "expected_sampling_frequency_hz": 104},
        },
    }
    document.update(overrides)
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


class TestIioIdentity(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bus = self.root / "bus" / "iio" / "devices"
        self.bus.mkdir(parents=True)
        self.parent = self.root / "devices" / "platform" / "i2c-7" / "7-006a"
        self.parent.mkdir(parents=True)
        self.driver = self.root / "bus" / "i2c" / "drivers" / "st_asm330lhh_i2c"
        self.driver.mkdir(parents=True)
        (self.parent / "driver").symlink_to(self.driver)

    def device(self, index, sensor, name, *, parent=None, explicit=False):
        parent = self.parent if parent is None else parent
        selector = f"iio:device{index}"
        link = self.bus / selector
        if explicit:
            _make_device(self.bus, selector, sensor, name)
            (link / "device").symlink_to(parent)
        else:
            canonical = _make_device(parent, selector, sensor, name)
            link.symlink_to(canonical)
        return link

    def pair(
        self, *, explicit=False, gyro_parent=None, gyro_name="asm330lhh_gyro", **config_options
    ):
        acc = self.device(13, "acceleration", "asm330lhh_accel", explicit=explicit)
        gyro = self.device(21, "angular_velocity", gyro_name, parent=gyro_parent, explicit=explicit)
        path = _config(self.root / "capture.json", self.bus, acc, gyro, **config_options)
        return acc, gyro, load_iio_capture_config(path)

    def assert_identity(self, config, acc, gyro):
        request = build_lifecycle_request(config)
        self.assertEqual([item["path"] for item in request["devices"]], [str(acc), str(gyro)])
        for item in request["devices"]:
            self.assertEqual(item["expected_parent"], str(self.parent))
            self.assertEqual(item["expected_driver"], self.driver.name)
            identity = LocalIioLifecycleOps().device_identity(Path(item["path"]))
            self.assertEqual(
                identity,
                {
                    "name": item["device_name"],
                    "driver": self.driver.name,
                    "parent": str(self.parent),
                },
            )

    def test_standard_explicit_device_links(self):
        acc, gyro, config = self.pair(explicit=True)
        self.assert_identity(config, acc, gyro)

    def test_qualcomm_bus_links_with_direct_physical_parent(self):
        acc, gyro, config = self.pair()
        self.assert_identity(config, acc, gyro)

    def test_missing_driver_does_not_inherit_controller_driver(self):
        _, _, config = self.pair()
        (self.parent / "driver").unlink()
        (self.parent.parent / "driver").symlink_to(self.driver)
        with self.assertRaisesRegex(ConfigurationError, "cannot resolve IIO sensor/parent/driver"):
            build_lifecycle_request(config)

    def test_incorrect_driver(self):
        _, _, config = self.pair(identity_profile="asm330lhh_i2c")
        wrong = self.driver.with_name("other_driver")
        wrong.mkdir()
        (self.parent / "driver").unlink()
        (self.parent / "driver").symlink_to(wrong)
        with self.assertRaisesRegex(ConfigurationError, "expected driver st_asm330lhh_i2c"):
            build_lifecycle_request(config)

    def test_same_sensor_names_on_non_bsp_driver_keep_standard_support(self):
        _, _, config = self.pair(explicit=True)
        standard_driver = self.driver.with_name("st_asm330lhh_spi")
        standard_driver.mkdir()
        (self.parent / "driver").unlink()
        (self.parent / "driver").symlink_to(standard_driver)
        request = build_lifecycle_request(config)
        self.assertTrue(
            all(d["expected_driver"] == standard_driver.name for d in request["devices"])
        )

    def other_parent(self):
        other = self.parent.with_name("7-006b")
        other.mkdir()
        (other / "driver").symlink_to(self.driver)
        return other

    def test_same_driver_on_different_physical_parents_is_rejected(self):
        _, _, config = self.pair(gyro_parent=self.other_parent())
        with self.assertRaisesRegex(ConfigurationError, "share the same physical I2C parent"):
            build_lifecycle_request(config)

    def test_conflicting_explicit_and_ancestry_parents_are_rejected(self):
        acc, _, config = self.pair()
        (acc / "device").symlink_to(self.other_parent())
        with self.assertRaisesRegex(ConfigurationError, "ambiguous IIO parent"):
            build_lifecycle_request(config)

    def test_broken_explicit_link_does_not_fall_back_to_ancestry(self):
        acc, _, config = self.pair()
        (acc / "device").symlink_to(self.root / "missing")
        with self.assertRaisesRegex(ConfigurationError, "cannot resolve IIO sensor/parent/driver"):
            build_lifecycle_request(config)

    def test_missing_sensor_identity(self):
        acc, _, config = self.pair()
        (acc / "name").unlink()
        with self.assertRaisesRegex(ConfigurationError, "sensor/parent/driver"):
            build_lifecycle_request(config)

    def test_wrong_role_name_is_rejected(self):
        _, _, config = self.pair(gyro_name="asm330lhh_accel")
        with self.assertRaisesRegex(ConfigurationError, "expected angular_velocity sensor name"):
            build_lifecycle_request(config)

    def test_explicit_profile_rejects_entirely_different_hardware(self):
        acc, gyro, _ = self.pair()
        wrong = self.driver.with_name("other_driver")
        wrong.mkdir()
        (self.parent / "driver").unlink()
        (self.parent / "driver").symlink_to(wrong)
        (acc / "name").write_text("generic_acc", encoding="ascii")
        (gyro / "name").write_text("generic_gyro", encoding="ascii")
        config = _config(
            self.root / "capture.json", self.bus, acc, gyro, identity_profile="asm330lhh_i2c"
        )
        with self.assertRaisesRegex(ConfigurationError, "expected driver st_asm330lhh_i2c"):
            build_lifecycle_request(load_iio_capture_config(config))


class TestIioCaptureConfigAndPlan(TestCase):
    def test_unreadable_scale_attribute_is_a_plan_blocker(self):
        blockers = []
        with patch.object(Path, "read_text", side_effect=PermissionError("denied")):
            value = _read_discovered_numeric_attribute(
                "/sys/bus/iio/devices/iio:device9/in_accel_scale",
                name="in_accel_scale",
                blockers=blockers,
            )
        self.assertIsNone(value)
        self.assertEqual(len(blockers), 1)
        self.assertIn("cannot read discovered sysfs attribute", blockers[0])

    def test_config_rejects_cjk_and_unbounded_or_inconsistent_resource_values(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            acc = root / "acc"
            gyro = root / "gyro"
            config_path = _config(root / "config.json", root, acc, gyro)
            text = config_path.read_text(encoding="utf-8").replace('"schema_version"', '"采集"')
            config_path.write_text(text, encoding="utf-8")
            with self.assertRaises(ConfigurationError):
                load_iio_capture_config(config_path)

            _config(root / "config.json", root, acc, gyro, duration_s=3601)
            with self.assertRaises(ConfigurationError):
                load_iio_capture_config(root / "config.json")
            _config(root / "config.json", root, acc, gyro, buffer_length=32, watermark=64)
            with self.assertRaisesRegex(ConfigurationError, "watermark"):
                load_iio_capture_config(root / "config.json")

    def test_hal_timeout_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = _config(root / "capture.json", root, root / "acc", root / "gyro")
            self.assertEqual(load_iio_capture_config(config).hal_timeout_s, 8.0)
            document = json.loads(config.read_text())
            document["hal_timeout_s"] = 2.5
            config.write_text(json.dumps(document))
            self.assertEqual(load_iio_capture_config(config).hal_timeout_s, 2.5)
            for invalid in (0, -1, 61, True, "8"):
                with self.subTest(invalid=invalid):
                    document["hal_timeout_s"] = invalid
                    config.write_text(json.dumps(document))
                    with self.assertRaisesRegex(ConfigurationError, "hal_timeout_s"):
                        load_iio_capture_config(config)

    def test_plan_reads_dynamic_devices_and_desired_scan_layout_without_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sysfs = root / "iio"
            sysfs.mkdir()
            acc = _make_device(sysfs, "iio:device8", "acceleration")
            gyro = _make_device(sysfs, "iio:device2", "angular_velocity")
            original = {
                str(path): path.read_text(encoding="ascii")
                for device in (acc, gyro)
                for path in (device / "scan_elements").iterdir()
            }
            config_path = _config(root / "capture.json", sysfs, acc, gyro)
            config = load_iio_capture_config(config_path)
            plan = build_plan_spec(config)
            json.dumps(plan, allow_nan=False)
            self.assertEqual(plan["source_kind"], "unspecified")
            self.assertEqual(
                {Path(item["path"]).name for item in plan["devices"]},
                {"iio:device8", "iio:device2"},
            )
            self.assertTrue(all("in_timestamp" in item["channels"] for item in plan["devices"]))
            self.assertTrue(all(item["scan_frame_bytes"] >= 16 for item in plan["devices"]))
            self.assertEqual(plan["execution_blockers"], [])
            selector_config = load_iio_capture_config(
                config_path,
                device_overrides={
                    "acceleration": "iio:device8",
                    "angular_velocity": "angular_velocity",
                },
            )
            override_plan = build_plan_spec(selector_config)
            self.assertEqual(
                {item["path"] for item in override_plan["devices"]},
                {str(acc), str(gyro)},
            )
            gyro_plan = next(
                item for item in plan["devices"] if "angular_velocity" in item["sensor_roles"]
            )
            factor = 180.0 / math.pi
            self.assertAlmostEqual(gyro_plan["scale_offset"]["in_anglvel_x"][0], 0.000076 * factor)
            self.assertEqual(gyro_plan["scale_offset"]["in_anglvel_x"][1], 2.0)
            self.assertEqual(gyro_plan["units"]["in_anglvel_x"], "deg/s")
            self.assertEqual(gyro_plan["source_scale_offset"]["in_anglvel_x"], [0.000076, 2.0])
            self.assertEqual(
                original,
                {
                    str(path): path.read_text(encoding="ascii")
                    for device in (acc, gyro)
                    for path in (device / "scan_elements").iterdir()
                },
            )

    def test_lifecycle_mapping_preserves_raw_units_and_read_only_rate_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sysfs = root / "iio"
            sysfs.mkdir()
            acc = _make_device(sysfs, "iio:device8", "acceleration")
            gyro = _make_device(sysfs, "iio:device2", "angular_velocity")
            hardware_parent = root / "hardware" / "asm330"
            driver = root / "drivers" / "test_iio_driver"
            hardware_parent.mkdir(parents=True)
            driver.mkdir(parents=True)
            for device in (acc, gyro):
                (device / "device").symlink_to(hardware_parent)
                (hardware_parent / "driver").unlink(missing_ok=True)
                (hardware_parent / "driver").symlink_to(driver)
            config_path = _config(root / "capture.json", sysfs, acc, gyro)
            config = load_iio_capture_config(config_path)
            request = build_lifecycle_request(config)
            self.assertEqual(len(request["devices"]), 2)
            gyro_request = next(
                item for item in request["devices"] if item["device_name"] == "angular_velocity"
            )
            self.assertEqual(gyro_request["units"]["in_anglvel_x"], "rad/s")
            self.assertEqual(gyro_request["sampling_frequency_path"], "sampling_frequency")
            self.assertEqual(
                gyro_request["sampling_frequency_available_path"],
                "sampling_frequency_available",
            )
            self.assertNotIn("sampling_frequency", str(gyro_request.get("write_paths", [])))

    def test_sensor_specific_effective_sampling_frequency_paths_are_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sysfs = root / "iio"
            sysfs.mkdir()
            acc = _make_device(sysfs, "iio:device8", "acceleration")
            gyro = _make_device(sysfs, "iio:device2", "angular_velocity")
            for device in (acc, gyro):
                (device / "sampling_frequency").unlink()
                (device / "sampling_frequency_available").unlink()
            (acc / "in_accel_sampling_frequency").write_text("104\n", encoding="ascii")
            (acc / "in_accel_sampling_frequency_available").write_text(
                "52 104 208\n", encoding="ascii"
            )
            (gyro / "in_anglvel_sampling_frequency").write_text("104\n", encoding="ascii")
            (gyro / "in_anglvel_sampling_frequency_available").write_text(
                "52 104 208\n", encoding="ascii"
            )
            hardware_parent = root / "hardware" / "asm330"
            driver = root / "drivers" / "test_iio_driver"
            hardware_parent.mkdir(parents=True)
            driver.mkdir(parents=True)
            (hardware_parent / "driver").symlink_to(driver)
            for device in (acc, gyro):
                (device / "device").symlink_to(hardware_parent)
            config_path = _config(root / "capture.json", sysfs, acc, gyro)
            config = load_iio_capture_config(config_path)
            request = build_lifecycle_request(config)
            paths = {
                item["device_name"]: item["sampling_frequency_path"] for item in request["devices"]
            }
            self.assertEqual(paths["acceleration"], "in_accel_sampling_frequency")
            self.assertEqual(paths["angular_velocity"], "in_anglvel_sampling_frequency")

    def test_multi_role_device_with_distinct_rate_attribute_pairs_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sysfs = root / "iio"
            sysfs.mkdir()
            device = _make_device(sysfs, "iio:device8", "acceleration")
            (device / "sampling_frequency").unlink()
            (device / "sampling_frequency_available").unlink()
            scan = device / "scan_elements"
            for index, axis in enumerate("xyz", start=3):
                channel = f"in_anglvel_{axis}"
                (device / f"{channel}_raw").write_text("0\n", encoding="ascii")
                (device / f"{channel}_scale").write_text("0.000076\n", encoding="ascii")
                (scan / f"{channel}_en").write_text("0\n", encoding="ascii")
                (scan / f"{channel}_index").write_text(f"{index}\n", encoding="ascii")
                (scan / f"{channel}_type").write_text("le:s16/16>>0\n", encoding="ascii")
            (scan / "in_timestamp_index").write_text("6\n", encoding="ascii")
            (device / "in_accel_sampling_frequency").write_text("104\n", encoding="ascii")
            (device / "in_accel_sampling_frequency_available").write_text(
                "52 104 208\n", encoding="ascii"
            )
            (device / "in_anglvel_sampling_frequency").write_text("104\n", encoding="ascii")
            (device / "in_anglvel_sampling_frequency_available").write_text(
                "52 104 208\n", encoding="ascii"
            )
            parent = root / "hardware" / "asm330"
            driver = root / "drivers" / "test_iio_driver"
            parent.mkdir(parents=True)
            driver.mkdir(parents=True)
            (parent / "driver").symlink_to(driver)
            (device / "device").symlink_to(parent)
            config_path = _config(
                root / "capture.json",
                sysfs,
                device,
                device,
                devices={
                    "acceleration": {
                        "path": str(device),
                        "expected_sampling_frequency_hz": 104,
                    },
                    "angular_velocity": {
                        "path": str(device),
                        "expected_sampling_frequency_hz": 104,
                    },
                },
            )
            with self.assertRaisesRegex(ConfigurationError, "different per-sensor"):
                build_lifecycle_request(load_iio_capture_config(config_path))

    def test_operation_digest_covers_output_and_capture_limits(self):
        class StubLifecycle:
            def plan_dict(self):
                return {"devices": [], "write_policy": {"allowed": ["buffer/enable"]}}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            acc = _make_device(root, "iio:device8", "acceleration")
            gyro = _make_device(root, "iio:device2", "angular_velocity")
            config_path = _config(root / "capture.json", root, acc, gyro)
            config = load_iio_capture_config(config_path)
            first = _operation_plan(config, StubLifecycle())
            second = _operation_plan(
                load_iio_capture_config(config_path, output_override=root / "other.csv"),
                StubLifecycle(),
            )
            changed_limits_path = _config(
                root / "changed-limits.json",
                root,
                acc,
                gyro,
                duration_s=9,
                max_output_bytes=1_000_000,
            )
            changed_limits = _operation_plan(
                load_iio_capture_config(changed_limits_path), StubLifecycle()
            )
            self.assertNotEqual(first["plan_sha256"], second["plan_sha256"])
            self.assertNotEqual(first["plan_sha256"], changed_limits["plan_sha256"])

    def test_operation_digest_excludes_live_output_preflight_but_keeps_it_visible(self):
        class StubLifecycle:
            def plan_dict(self):
                return {"devices": [], "write_policy": {"allowed": ["buffer/enable"]}}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            acc = _make_device(root, "iio:device8", "acceleration")
            gyro = _make_device(root, "iio:device2", "angular_velocity")
            config_path = _config(root / "capture.json", root, acc, gyro)
            config = load_iio_capture_config(config_path)
            lifecycle = StubLifecycle()
            with patch(
                "collector.imu_collector.iio_capture.shutil.disk_usage",
                return_value=SimpleNamespace(free=2_000_000_000),
            ):
                first = _operation_plan(config, lifecycle)
            with patch(
                "collector.imu_collector.iio_capture.shutil.disk_usage",
                return_value=SimpleNamespace(free=1_500_000_000),
            ):
                second = _operation_plan(config, lifecycle)

            self.assertEqual(first["plan_sha256"], second["plan_sha256"])
            self.assertEqual(first["capture"]["output_preflight"]["free_bytes"], 2_000_000_000)
            self.assertEqual(second["capture"]["output_preflight"]["free_bytes"], 1_500_000_000)

    def test_mirror_selection_odr_mismatch_and_missing_rate_range_block_plan(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sysfs = root / "iio"
            sysfs.mkdir()
            acc = _make_device(sysfs, "iio:device8", "acceleration", name="asm330-accel-mirror")
            gyro = _make_device(sysfs, "iio:device2", "angular_velocity")
            config_path = _config(root / "capture.json", sysfs, acc, gyro)
            plan = build_plan_spec(load_iio_capture_config(config_path))
            self.assertTrue(any("mirror" in item for item in plan["execution_blockers"]))

            (acc / "name").write_text("asm330-accel", encoding="ascii")
            _config(
                root / "capture.json",
                sysfs,
                acc,
                gyro,
                devices={
                    "acceleration": {"path": str(acc), "expected_sampling_frequency_hz": 208},
                    "angular_velocity": {"path": str(gyro), "expected_sampling_frequency_hz": 104},
                },
            )
            plan = build_plan_spec(load_iio_capture_config(root / "capture.json"))
            self.assertTrue(
                any("no ODR write is permitted" in item for item in plan["execution_blockers"])
            )

            (acc / "sampling_frequency_available").unlink()
            plan = build_plan_spec(load_iio_capture_config(root / "capture.json"))
            self.assertTrue(
                any(
                    "not confirmed in sampling_frequency_available" in item
                    for item in plan["execution_blockers"]
                )
            )
