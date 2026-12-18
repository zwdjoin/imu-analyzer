"""Simulated scan-layout and buffer-reader tests; no system IIO path is opened."""

import io
import os
import struct
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, mock

from collector.imu_collector.iio_buffer import (
    BufferOwnershipReport,
    IioBufferError,
    IioBufferProvider,
    IioScanLayout,
    IioScanType,
    UnsafeBufferAccessError,
    inspect_buffer_state,
)


def _elements(timestamp_type="le:s64/64>>0"):
    return {
        "in_accel_x": {"en": "1", "index": "0", "type": "le:s12/16>>4"},
        "in_accel_y": {"en": "1", "index": "1", "type": "le:s16/16>>0"},
        "in_accel_z": {"en": "1", "index": "2", "type": "le:s16/16>>0"},
        "in_gyro_x": {"en": "1", "index": "3", "type": "be:s16/16>>0"},
        "in_gyro_y": {"en": "1", "index": "4", "type": "be:s16/16>>0"},
        "in_gyro_z": {"en": "1", "index": "5", "type": "be:s16/16>>0"},
        "in_aux": {"en": "1", "index": "6", "type": "le:u8/8>>0"},
        "in_timestamp": {"en": "1", "index": "7", "type": timestamp_type},
        "in_inactive": {"en": "0", "index": "8", "type": "le:s32/32>>0"},
    }


def _layout(timestamp_unit="ns", clock_id="iio-clock-A"):
    names = [name for name, attributes in _elements().items() if attributes["en"] == "1"]
    transforms = {name: (0.5, 1.0) for name in names if name.startswith(("in_accel", "in_gyro"))}
    units = {
        "in_accel_x": "m/s^2",
        "in_accel_y": "m/s^2",
        "in_accel_z": "m/s^2",
        "in_gyro_x": "rad/s",
        "in_gyro_y": "rad/s",
        "in_gyro_z": "rad/s",
    }
    return IioScanLayout.from_scan_elements(
        _elements(),
        timestamp_unit=timestamp_unit,
        clock_id=clock_id,
        scale_offset=transforms,
        units=units,
    )


def _units():
    return {
        **{f"in_accel_{axis}": "m/s^2" for axis in "xyz"},
        **{f"in_gyro_{axis}": "rad/s" for axis in "xyz"},
    }


def _single_sensor_layout(sensor, clock_id):
    prefix = "in_accel_" if sensor == "acceleration" else "in_gyro_"
    elements = {
        name: dict(attributes)
        for name, attributes in _elements().items()
        if name.startswith(prefix) or name == "in_timestamp"
    }
    for index, attributes in enumerate(elements.values()):
        attributes["index"] = str(index)
    units = {name: unit for name, unit in _units().items() if name.startswith(prefix)}
    scale_offset = {name: (0.5, 1.0) for name in units}
    return IioScanLayout.from_scan_elements(
        elements,
        timestamp_unit="ns",
        clock_id=clock_id,
        units=units,
        scale_offset=scale_offset,
    )


def _frame(timestamp, *, layout=None, accel_x=0xFFF0, gyro_x=-2, aux=7):
    layout = layout or _layout()
    data = bytearray(layout.frame_size)
    offsets = {channel.name: channel.byte_offset for channel in layout.channels}
    values = {
        "in_accel_x": ("<H", accel_x),
        "in_accel_y": ("<h", 2),
        "in_accel_z": ("<h", 3),
        "in_gyro_x": (">h", gyro_x),
        "in_gyro_y": (">h", 5),
        "in_gyro_z": (">h", 6),
        "in_timestamp": ("<q", timestamp),
    }
    for name, (format_string, value) in values.items():
        if name in offsets:
            struct.pack_into(format_string, data, offsets[name], value)
    if "in_aux" in offsets:
        data[offsets["in_aux"]] = aux
    return bytes(data)


class ChunkedStream:
    def __init__(self, content, chunk_size=3, block_after=False):
        self.content = bytearray(content)
        self.chunk_size = chunk_size
        self.block_after = block_after
        self.blocked = False

    def read(self, size=-1):
        if not self.content:
            if self.block_after and not self.blocked:
                self.blocked = True
                raise BlockingIOError
            return b""
        count = min(len(self.content), self.chunk_size, size if size >= 0 else self.chunk_size)
        result = bytes(self.content[:count])
        del self.content[:count]
        return result

    def close(self):
        self.content.clear()


class TestIioBuffer(TestCase):
    def test_scan_layout_parses_byte_order_shift_sign_alignment_and_padding(self):
        layout = _layout()
        offsets = {channel.name: channel.byte_offset for channel in layout.channels}
        assert offsets == {
            "in_accel_x": 0,
            "in_accel_y": 2,
            "in_accel_z": 4,
            "in_gyro_x": 6,
            "in_gyro_y": 8,
            "in_gyro_z": 10,
            "in_aux": 12,
            "in_timestamp": 16,
        }
        assert layout.frame_size == 24
        decoded = layout.decode(_frame(1_234_000_000))
        assert decoded.sensor_timestamp_ns == 1_234_000_000
        assert decoded.values_by_channel["in_accel_x"] == -1
        assert decoded.values_by_channel["in_gyro_x"] == -2
        assert decoded.values_by_channel["in_aux"] == 7

    def test_unsigned_and_big_endian_types_decode_without_sign_extension(self):
        scan_type = IioScanType.parse("be:u16/16>>0")
        assert scan_type.decode(memoryview(b"\xff\xfe"), 0) == 65534

    def test_scan_type_rejects_unsupported_or_impossible_storage(self):
        for value in ("xx:s16/16>>0", "le:s12/24>>0", "le:u0/8>>0", "le:s12/16>>5", "le:s16/12>>0"):
            with self.subTest(value=value), self.assertRaises(IioBufferError):
                IioScanType.parse(value)

    def test_scan_layout_rejects_missing_clock_timestamp_and_duplicate_indices(self):
        elements = _elements()
        with self.assertRaisesRegex(IioBufferError, "clock_id"):
            IioScanLayout.from_scan_elements(elements, timestamp_unit="ns", clock_id="")
        no_timestamp = dict(elements)
        del no_timestamp["in_timestamp"]
        with self.assertRaisesRegex(IioBufferError, "timestamp"):
            IioScanLayout.from_scan_elements(
                no_timestamp, timestamp_unit="ns", clock_id="clock", units=_units()
            )
        duplicate = dict(elements)
        duplicate["in_aux"] = {"en": "1", "index": "0", "type": "le:u8/8>>0"}
        with self.assertRaisesRegex(IioBufferError, "indices"):
            IioScanLayout.from_scan_elements(
                duplicate, timestamp_unit="ns", clock_id="clock", units=_units()
            )

    def test_scan_layout_rejects_partial_sensor_axes_and_invalid_enabled_flag(self):
        incomplete = _elements()
        incomplete["in_accel_y"]["en"] = "0"
        with self.assertRaisesRegex(IioBufferError, "incomplete"):
            IioScanLayout.from_scan_elements(
                incomplete, timestamp_unit="ns", clock_id="clock", units=_units()
            )
        invalid = _elements()
        invalid["in_aux"]["en"] = "yes"
        with self.assertRaisesRegex(IioBufferError, "_en"):
            IioScanLayout.from_scan_elements(
                invalid, timestamp_unit="ns", clock_id="clock", units=_units()
            )
        invalid["in_aux"]["en"] = True
        with self.assertRaisesRegex(IioBufferError, "_en"):
            IioScanLayout.from_scan_elements(
                invalid, timestamp_unit="ns", clock_id="clock", units=_units()
            )

    def test_timestamp_seconds_are_explicitly_converted_to_nanoseconds(self):
        elements = _elements(timestamp_type="le:s64/64>>0")
        units = {f"in_accel_{axis}": "m/s^2" for axis in "xyz"}
        units.update({f"in_gyro_{axis}": "rad/s" for axis in "xyz"})
        layout = IioScanLayout.from_scan_elements(
            elements,
            timestamp_unit="s",
            clock_id="monotonic-raw",
            scale_offset={name: (1.0, 0.0) for name in units},
            units=units,
        )
        data = bytearray(layout.frame_size)
        channel = next(item for item in layout.channels if item.sensor == "timestamp")
        struct.pack_into("<q", data, channel.byte_offset, 42)
        assert layout.decode(bytes(data)).sensor_timestamp_ns == 42_000_000_000

    def test_requested_layout_can_enable_selected_channels_without_mutating_metadata(self):
        # Provide channel metadata needed for scale/unit conversion.
        channels = {
            "acceleration": {
                axis: type(
                    "Channel",
                    (),
                    {
                        "raw_path": f"/sys/bus/iio/devices/iio:device0/in_accel_{axis}_raw",
                        "scale_path": None,
                        "offset_path": None,
                        "unit": "m/s^2",
                    },
                )
                for axis in "xyz"
            },
            "angular_velocity": {},
        }
        elements = {
            **_elements(),
            "in_accel_x": {**_elements()["in_accel_x"], "en": "0"},
            "in_accel_y": {**_elements()["in_accel_y"], "en": "0"},
            "in_accel_z": {**_elements()["in_accel_z"], "en": "0"},
            "in_gyro_x": {**_elements()["in_gyro_x"], "en": "0"},
            "in_gyro_y": {**_elements()["in_gyro_y"], "en": "0"},
            "in_gyro_z": {**_elements()["in_gyro_z"], "en": "0"},
            "in_timestamp": {**_elements()["in_timestamp"], "en": "0"},
        }
        device = SimpleNamespace(
            path="/sys/bus/iio/devices/iio:device0",
            scan_elements=elements,
            channels=channels,
            temperature=None,
        )
        elements_before = {name: dict(attrs) for name, attrs in device.scan_elements.items()}
        enabled = {"in_accel_x", "in_accel_y", "in_accel_z", "in_timestamp"}
        with self.assertRaisesRegex(IioBufferError, "channels are incomplete"):
            IioScanLayout.from_device_info(
                device,
                timestamp_unit="ns",
                clock_id="CLOCK_MONOTONIC",
                enabled_channel_names={"in_accel_x", "in_timestamp"},
            )
        # Channel completeness is validated without changing the read-only source metadata.
        self.assertEqual(device.scan_elements, elements_before)

        layout = IioScanLayout.from_device_info(
            device, timestamp_unit="ns", clock_id="CLOCK_MONOTONIC", enabled_channel_names=enabled
        )
        self.assertEqual(set(layout.sensor_channels["acceleration"]), {"x", "y", "z"})
        self.assertEqual(layout.sensor_channels["angular_velocity"], {})
        self.assertEqual(device.scan_elements, elements_before)

    def test_buffer_reader_handles_fragmented_frames_preserves_clock_and_source(self):
        layout = _layout()
        provider = IioBufferProvider(
            ChunkedStream(_frame(100) + _frame(200)), layout, frames_per_batch=2
        )
        assert provider.source_kind == "simulated"
        assert provider.metadata["clock_id"] == "iio-clock-A"
        provider.start()
        batch = provider.read_batch(max_frames=2)
        assert batch.scan_count == 2
        assert batch.first_scan_sequence == 0
        acceleration = [sample for sample in batch.samples if sample.sensor == "acceleration"]
        gyro = [sample for sample in batch.samples if sample.sensor == "angular_velocity"]
        assert [item.sequence for item in acceleration] == [0, 1]
        assert [item.sensor_timestamp_ns for item in gyro] == [100, 200]
        assert acceleration[0].raw["x"] == -1
        assert acceleration[0].physical["x"] == 0.0
        assert gyro[0].raw["x"] == -2
        assert gyro[0].physical["x"] == -0.5
        assert batch.gaps == ()
        assert provider.read_batch() is None

    def test_duplicate_timestamp_creates_sensor_gaps_without_samples(self):
        provider = IioBufferProvider(io.BytesIO(_frame(100) + _frame(100) + _frame(101)), _layout())
        provider.start()
        first = provider.read_batch(max_frames=2)
        assert first.scan_count == 2
        assert len(first.samples) == 2
        assert len(first.gaps) == 2
        assert all(gap.reason.startswith("non-monotonic") for gap in first.gaps)
        second = provider.read_batch()
        assert second.scan_count == 1
        assert [sample.sequence for sample in second.samples] == [2, 2]

    def test_timestamp_interval_statistics_are_bounded_and_samples_keep_host_read_times(self):
        provider = IioBufferProvider(
            io.BytesIO(_frame(100) + _frame(200) + _frame(300)),
            _layout(),
            expected_frequency_hz=20_000_000,
        )
        provider.start()
        batch = provider.read_batch(max_frames=3)
        self.assertEqual(batch.scan_count, 3)
        sample = batch.samples[0]
        self.assertLessEqual(sample.host_read_start_monotonic_ns, sample.host_read_end_monotonic_ns)
        self.assertEqual(sample.host_observed_monotonic_ns, sample.host_read_end_monotonic_ns)
        stats = provider.diagnostics["timestamp_statistics"]["acceleration"]
        self.assertEqual(stats["timestamp_count"], 3)
        self.assertEqual(stats["interval_count"], 2)
        self.assertEqual(stats["interval_min_ns"], 100)
        self.assertEqual(stats["interval_max_ns"], 100)
        self.assertEqual(stats["intervals_over_1_5_expected_period"], 2)
        self.assertAlmostEqual(
            provider.diagnostics["timestamp_frequency_hz"]["acceleration"], 10_000_000
        )

    def test_stop_reports_partial_scan_as_terminal_gap_instead_of_silently_dropping(self):
        frame = _frame(100)
        provider = IioBufferProvider(
            ChunkedStream(frame[:5], chunk_size=5, block_after=True), _layout(), owns_stream=True
        )
        provider.start()
        with self.assertRaises(TimeoutError):
            provider.read_batch()
        provider.stop()
        self.assertEqual(provider.diagnostics["truncated_scan_bytes"], 5)
        self.assertEqual(len(provider.terminal_gaps), 2)
        self.assertTrue(all("incomplete scan" in gap.reason for gap in provider.terminal_gaps))

    def test_invalid_timestamp_is_counted_as_a_gap_without_a_sample(self):
        provider = IioBufferProvider(io.BytesIO(_frame(-1)), _layout())
        provider.start()
        batch = provider.read_batch()
        self.assertEqual(batch.samples, ())
        self.assertEqual([gap.sensor_timestamp_ns for gap in batch.gaps], [None, None])
        self.assertEqual(provider.diagnostics["invalid_scan_frames"], 1)

    def test_partial_nonblocking_frame_is_retained_then_completed(self):
        frame = _frame(5)
        stream = ChunkedStream(frame[:4], chunk_size=4, block_after=True)
        provider = IioBufferProvider(stream, _layout())
        provider.start()
        with self.assertRaisesRegex(TimeoutError, "complete scan frame"):
            provider.read_batch()
        stream.content.extend(frame[4:])
        batch = provider.read_batch()
        assert batch is not None
        assert len(batch.samples) == 2

    def test_none_from_nonblocking_fileio_is_temporary_no_data(self):
        frame = _frame(6)

        class NoneOnceStream:
            def __init__(self):
                self.content = bytearray(frame[:5])
                self.return_none = True

            def read(self, size=-1):
                if self.content:
                    count = min(size, len(self.content))
                    result = bytes(self.content[:count])
                    del self.content[:count]
                    return result
                if self.return_none:
                    self.return_none = False
                    return None
                return b""

            def close(self):
                self.content.clear()

        stream = NoneOnceStream()
        provider = IioBufferProvider(stream, _layout())
        provider.start()
        with self.assertRaisesRegex(TimeoutError, "complete scan frame"):
            provider.read_batch()
        stream.content.extend(frame[5:])
        batch = provider.read_batch()
        self.assertEqual(batch.scan_count, 1)
        self.assertEqual(len(batch.samples), 2)

    def test_nonblocking_fileio_pipe_keeps_partial_scan_until_complete(self):
        read_fd, write_fd = os.pipe()
        os.set_blocking(read_fd, False)
        stream = os.fdopen(read_fd, "rb", buffering=0)
        provider = IioBufferProvider(stream, _layout(), owns_stream=True)
        provider.start()
        frame = _frame(7)
        try:
            with self.assertRaises(TimeoutError):
                provider.read_batch()
            os.write(write_fd, frame[:7])
            with self.assertRaises(TimeoutError):
                provider.read_batch()
            os.write(write_fd, frame[7:])
            batch = provider.read_batch()
            self.assertEqual(batch.scan_count, 1)
            self.assertEqual(len(batch.samples), 2)
        finally:
            provider.stop()
            os.close(write_fd)

    def test_truncated_eof_and_oversized_stream_reads_fail_without_samples(self):
        provider = IioBufferProvider(io.BytesIO(_frame(5)[:7]), _layout())
        provider.start()
        with self.assertRaisesRegex(IioBufferError, "truncated"):
            provider.read_batch()
        self.assertEqual(provider.diagnostics["truncated_scan_bytes"], 7)

        class Oversized:
            def read(self, size=-1):
                return b"x" * (size + 1)

        oversized = IioBufferProvider(Oversized(), _layout())
        oversized.start()
        with self.assertRaisesRegex(IioBufferError, "oversized"):
            oversized.read_batch()

    def test_separate_sensor_streams_keep_distinct_timestamps_and_clock_ids(self):
        accel_layout = _single_sensor_layout("acceleration", "accel-clock")
        gyro_layout = _single_sensor_layout("angular_velocity", "gyro-clock")
        acceleration = IioBufferProvider(
            io.BytesIO(
                _frame(10, layout=accel_layout)
                + _frame(20, layout=accel_layout)
                + _frame(30, layout=accel_layout)
            ),
            accel_layout,
        )
        gyroscope = IioBufferProvider(
            io.BytesIO(_frame(12, layout=gyro_layout) + _frame(32, layout=gyro_layout)),
            gyro_layout,
        )
        acceleration.start()
        gyroscope.start()
        accel_batch = acceleration.read_batch(max_frames=3)
        gyro_batch = gyroscope.read_batch(max_frames=2)
        self.assertEqual(
            [sample.sensor_timestamp_ns for sample in accel_batch.samples], [10, 20, 30]
        )
        self.assertEqual([sample.sensor_timestamp_ns for sample in gyro_batch.samples], [12, 32])
        self.assertEqual({sample.sensor_clock for sample in accel_batch.samples}, {"accel-clock"})
        self.assertEqual({sample.sensor_clock for sample in gyro_batch.samples}, {"gyro-clock"})

    def test_batch_limit_bounds_returned_scan_frames(self):
        layout = _layout()
        stream = ChunkedStream(b"".join(_frame(index + 1) for index in range(300)), chunk_size=4096)
        provider = IioBufferProvider(stream, layout, frames_per_batch=256)
        provider.start()
        first = provider.read_batch(max_frames=10_000)
        second = provider.read_batch(max_frames=10_000)
        self.assertEqual(first.scan_count, 256)
        self.assertEqual(second.scan_count, 44)

    def test_unknown_disabled_or_conflicting_buffer_refuses_open(self):
        for report in (
            BufferOwnershipReport.unknown(),
            BufferOwnershipReport(False, "imu-collector", True, False, "fixture"),
            BufferOwnershipReport(True, None, None, None, "owner unknown"),
            BufferOwnershipReport(True, "imu-collector", True, True, "HAL conflict"),
        ):
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "fake-buffer"
                path.write_bytes(_frame(1))
                with (
                    self.subTest(report=report),
                    mock.patch("collector.imu_collector.iio_buffer.os.open") as open_mock,
                ):
                    with self.assertRaises(UnsafeBufferAccessError):
                        IioBufferProvider.open_readonly(
                            path, _layout(), report, device_name="primary"
                        )
                    open_mock.assert_not_called()

    def test_readonly_device_open_uses_only_nonblocking_read_flag(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "simulated-buffer"
            path.write_bytes(_frame(1))
            original_open = os.open
            flags_seen = []

            def observed_open(filename, flags, *args, **kwargs):
                flags_seen.append(flags)
                return original_open(filename, flags, *args, **kwargs)

            with mock.patch("collector.imu_collector.iio_buffer.os.open", observed_open):
                report = BufferOwnershipReport(
                    True, "imu-collector", True, False, "synthetic isolated fixture"
                )
                provider = IioBufferProvider.open_readonly(
                    path, _layout(), report, device_name="synthetic-primary"
                )
                try:
                    self.assertEqual(flags_seen, [os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)])
                    provider.start()
                    self.assertEqual(len(provider.read_batch().samples), 2)
                finally:
                    provider.stop()

    def test_mirror_path_or_name_refuses_read_even_with_safe_report(self):
        report = BufferOwnershipReport(True, "imu-collector", True, False, "fixture")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mirror-buffer"
            path.write_bytes(_frame(1))
            with self.assertRaisesRegex(UnsafeBufferAccessError, "mirror"):
                IioBufferProvider.open_readonly(path, _layout(), report, device_name="primary")

    def test_sysfs_buffer_inspection_is_read_only_and_owner_remains_unknown(self):
        with tempfile.TemporaryDirectory() as directory:
            enable = Path(directory) / "buffer" / "enable"
            enable.parent.mkdir()
            enable.write_text("1\n", encoding="ascii")
            report = inspect_buffer_state(Path(directory))
            self.assertIs(report.buffer_enabled, True)
            self.assertIsNone(report.owner)
            self.assertIsNone(report.exclusive)
            self.assertEqual(enable.read_text(encoding="ascii"), "1\n")
            with self.assertRaisesRegex(UnsafeBufferAccessError, "ownership"):
                report.require_safe_read()

    def test_failed_close_is_reported_on_every_stop_without_retry(self):
        for releases_stream in (False, True):
            with self.subTest(releases_stream=releases_stream):
                stream = io.BytesIO()
                calls = []

                def close(calls=calls, releases_stream=releases_stream, stream=stream):
                    calls.append(True)
                    if releases_stream:
                        io.BytesIO.close(stream)
                    raise OSError("injected close failure")

                stream.close = close
                provider = IioBufferProvider(stream, _layout(), owns_stream=True)
                provider.start()
                for _ in range(2):
                    with self.assertRaisesRegex(IioBufferError, "injected close failure"):
                        provider.stop()
                with self.assertRaisesRegex(IioBufferError, "injected close failure"):
                    provider.start()
                self.assertEqual(calls, [True])
                self.assertEqual(stream.closed, releases_stream)
                io.BytesIO.close(stream)

    def test_provider_stops_and_closes_only_owned_stream(self):
        owned = ChunkedStream(b"")
        provider = IioBufferProvider(owned, _layout(), owns_stream=True)
        provider.start()
        with mock.patch.object(owned, "close", wraps=owned.close) as close:
            provider.stop()
            provider.stop()
        close.assert_called_once()
        assert provider._closed is True
        with self.assertRaisesRegex(RuntimeError, "closed"):
            provider.start()

        borrowed = ChunkedStream(b"")
        other = IioBufferProvider(borrowed, _layout())
        other.stop()
        assert borrowed.content == bytearray()
