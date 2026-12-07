from __future__ import annotations

import hashlib
import json
import struct

import numpy as np
import pytest

from imu_analyzer.csv_io import load_csv
from imu_analyzer.event_capture import (
    EventCaptureBuffer,
    EventTriggeredRecorder,
    PeakThresholdTrigger,
)
from imu_analyzer.models import SensorAxis
from imu_analyzer.providers import FakeProvider, ProviderBatch, ProviderGap, ProviderRawSample
from imu_analyzer.streaming import capture_stream


def _axis(time_values, value, unit):
    times = np.asarray(time_values, dtype=float)
    x = np.full(times.size, value, dtype=float)
    return SensorAxis(times, x, x * 0.5, x * -0.25, unit)


def _batch(sequence, start, value=0.1, *, gap=False):
    return ProviderBatch(
        sequence,
        _axis([start, start + 0.01], value, "g"),
        _axis([start + 0.002], value * 10, "deg/s"),
        gaps=(ProviderGap("stream", "fixture gap", missing_batches=1),) if gap else (),
        acceleration_clock="acc-clock",
        angular_velocity_clock="gyro-clock",
        clock_metadata=(("connection_epoch", "1"),),
    )


def test_event_buffer_preserves_pre_and_post_batches_on_receiver_clock():
    buffer = EventCaptureBuffer(pre_seconds=1.0, post_seconds=1.0)
    buffer.append(_batch(0, 10.0), received_monotonic_s=0.0)
    buffer.append(_batch(1, 10.02, gap=True), received_monotonic_s=0.5)
    assert buffer.trigger("event_1") is None
    assert buffer.append(_batch(2, 10.04), received_monotonic_s=1.0) is None
    capture = buffer.append(_batch(3, 10.06), received_monotonic_s=1.5)
    assert capture is not None
    assert [batch.sequence for batch in capture.batches] == [0, 1, 2, 3]
    assert capture.actual_pre_seconds == pytest.approx(0.5)
    assert capture.actual_post_seconds == pytest.approx(1.0)
    assert capture.pre_window_truncated
    assert not capture.post_window_truncated
    assert capture.batches[1].gaps[0].missing_samples is None
    assert capture.batches[1].acceleration_clock == "acc-clock"


def test_event_buffer_time_eviction_releases_estimated_byte_budget():
    buffer = EventCaptureBuffer(pre_seconds=0.1, post_seconds=0.0, max_bytes=5000)
    buffer.append(_batch(0, 10.0), received_monotonic_s=0.0)
    first_size = buffer._history_bytes
    buffer.append(_batch(1, 10.02), received_monotonic_s=1.0)
    assert buffer._history_bytes == buffer._history[0].payload_bytes
    assert buffer._history_bytes == first_size
    assert len(buffer._history) == 1


def test_event_buffer_marks_prehistory_post_end_and_resource_truncation():
    early = EventCaptureBuffer(pre_seconds=2.0, post_seconds=1.0)
    early.append(_batch(0, 0.0), received_monotonic_s=0)
    capture = early.trigger("early")
    assert capture is None
    incomplete = early.finish()
    assert incomplete is not None
    assert incomplete.pre_window_truncated
    assert incomplete.post_window_truncated
    assert incomplete.actual_post_seconds == 0

    limited = EventCaptureBuffer(
        pre_seconds=1.0, post_seconds=2.0, max_batches=2, max_samples=100
    )
    limited.append(_batch(0, 0.0), received_monotonic_s=0)
    limited.append(_batch(1, 0.02), received_monotonic_s=0.5)
    limited.trigger("limited")
    result = limited.append(_batch(2, 0.04), received_monotonic_s=0.75)
    assert result is not None
    assert result.resource_limit_reached
    assert result.post_window_truncated
    assert [batch.sequence for batch in result.batches] == [0, 1]

    byte_limited = EventCaptureBuffer(
        pre_seconds=0.0, post_seconds=2.0, max_batches=10, max_samples=100, max_bytes=3000
    )
    byte_limited.append(_batch(0, 0.0), received_monotonic_s=0)
    byte_limited.trigger("byte-limit")
    result = byte_limited.append(_batch(1, 0.02), received_monotonic_s=0.5)
    assert result is not None
    assert result.resource_limit_reached
    assert [batch.sequence for batch in result.batches] == [0]


def test_event_buffer_requires_monotonic_receiver_time_and_sequence():
    buffer = EventCaptureBuffer(pre_seconds=0.0, post_seconds=0.0)
    buffer.append(_batch(0, 0.0), received_monotonic_s=1)
    with pytest.raises(ValueError, match="arrival time must increase"):
        buffer.append(_batch(1, 0.02), received_monotonic_s=1)
    with pytest.raises(ValueError, match="sequence must increase"):
        buffer.append(_batch(0, 0.03), received_monotonic_s=2)


def test_rejected_oversized_batch_does_not_advance_buffer_order():
    buffer = EventCaptureBuffer(pre_seconds=0.0, post_seconds=0.0, max_samples=2)
    with pytest.raises(ValueError, match="exceeds the event buffer"):
        buffer.append(_batch(0, 0.0), received_monotonic_s=1)
    larger_limit = EventCaptureBuffer(pre_seconds=0.0, post_seconds=0.0, max_samples=100)
    capture = larger_limit.append(_batch(0, 0.1), received_monotonic_s=2)
    assert capture is None


def test_event_buffer_counts_and_budgets_raw_collector_samples():
    batch = ProviderBatch(
        0,
        raw_samples=(
            ProviderRawSample("acceleration", 0, 1, "acc-clock", (("x", 1), ("y", 2), ("z", 3))),
            ProviderRawSample("acceleration", 1, 2, "acc-clock", (("x", 4), ("y", 5), ("z", 6))),
        ),
    )
    buffer = EventCaptureBuffer(pre_seconds=0.0, post_seconds=0.0, max_samples=1)
    with pytest.raises(ValueError, match="exceeds the event buffer"):
        buffer.append(batch, received_monotonic_s=0.0)


def test_event_finalization_failure_does_not_mask_stream_failure(tmp_path, monkeypatch):
    buffer = EventCaptureBuffer(pre_seconds=0.0, post_seconds=1.0)
    recorder = EventTriggeredRecorder(
        buffer,
        PeakThresholdTrigger(sensor="acceleration", threshold=1.0),
        lambda event_id: tmp_path / f"capture.{event_id}.csv",
    )
    # Seed one batch to make the event recorder produce an incomplete window;
    # the stream then fails before any main recording is available to finalize.
    batches = [_batch(0, 2.0, 2.0)]
    original_finish = recorder.finish

    def fail_finish():
        original_finish()
        raise OSError("event disk failed")

    monkeypatch.setattr(recorder, "finish", fail_finish)
    # The provider error occurs immediately, so no event capture has been
    # started; force the failure path after a buffered trigger through a reader.
    class OneThenBroken(FakeProvider):
        def __init__(self):
            super().__init__(batches, source="fake:failure")
            self._reads = 0

        def read_batch(self):
            self._reads += 1
            if self._reads == 1:
                return super().read_batch()
            raise OSError("source disconnected")

    from imu_analyzer.streaming import CaptureInterruptedError

    with pytest.raises(CaptureInterruptedError, match="source disconnected") as raised:
        capture_stream(OneThenBroken(), tmp_path / "main.csv", event_recorder=recorder)
    assert any(
        "event-window finalization also failed" in note
        for note in raised.value.__cause__.__notes__
    )


def test_capture_stream_writes_triggered_event_using_existing_csv_and_metadata(tmp_path):
    clock_values = iter([0.0, 0.25, 0.5, 0.75])
    buffer = EventCaptureBuffer(pre_seconds=0.25, post_seconds=0.25)
    trigger = PeakThresholdTrigger(sensor="acceleration", threshold=1.0)
    recorder = EventTriggeredRecorder(
        buffer,
        trigger,
        lambda event_id: tmp_path / f"capture.{event_id}.csv",
    )
    batches = [
        _batch(0, 2.0, 0.1),
        _batch(1, 2.02, 2.0),
        _batch(2, 2.04, 0.1),
        _batch(3, 2.06, 0.1),
    ]
    result = capture_stream(
        FakeProvider(batches, source="fake:event"),
        tmp_path / "continuous.csv",
        max_batches=4,
        event_recorder=recorder,
        receiver_clock=lambda: next(clock_values),
        source_declaration="synthetic fixture declared by test",
        source_verification_basis="test fixture generator and seed",
    )
    assert result.batch_count == 4
    assert len(recorder.saved) == 1
    recording = load_csv(recorder.saved[0])
    metadata = dict(recording.metadata)
    event = json.loads(metadata["event_capture"])
    provenance = json.loads(metadata["report_metadata"])
    continuous = load_csv(tmp_path / "continuous.csv")
    continuous_metadata = json.loads(dict(continuous.metadata)["report_metadata"])
    assert recording.source_kind == "simulated"
    assert recording.source_declaration == "synthetic fixture declared by test"
    assert recording.source_verification_basis == "test fixture generator and seed"
    assert provenance["software"]["name"] == "imu-analyzer"
    assert provenance["build"]["package_version"]
    assert continuous_metadata["build"] == provenance["build"]
    assert recording.acceleration.sample_count == 6
    assert event["event_id"] == "threshold-00001"
    assert event["trigger_sensor"] == "acceleration"
    assert event["trigger_unit"] == "g"
    assert event["behavior_inference"] == "unknown/not_inferred"
    assert event["batch_sequences"] == [0, 1, 2]
    assert event["window_basis"] == "receiver_monotonic_batch_arrival"
    assert not event["post_window_truncated"]


def test_iio_cli_accepts_source_provenance_without_claiming_measured(tmp_path):
    from imu_analyzer.cli import run

    layout = {
        "frame_size": 24,
        "channels": [
            {"role": "timestamp_ns", "byte_offset": 0, "struct_format": "<q"},
            {"role": "acc_x", "byte_offset": 8, "struct_format": "<h", "scale": 0.001, "unit": "g"},
            {"role": "acc_y", "byte_offset": 10, "struct_format": "<h", "scale": 0.001, "unit": "g"},
            {"role": "acc_z", "byte_offset": 12, "struct_format": "<h", "scale": 0.001, "unit": "g"},
            {"role": "gyro_x", "byte_offset": 14, "struct_format": "<h", "scale": 0.01, "unit": "deg/s"},
            {"role": "gyro_y", "byte_offset": 16, "struct_format": "<h", "scale": 0.01, "unit": "deg/s"},
            {"role": "gyro_z", "byte_offset": 18, "struct_format": "<h", "scale": 0.01, "unit": "deg/s"},
            {"role": "temperature_c", "byte_offset": 20, "struct_format": "<f", "unit": "degC"},
        ],
    }
    layout_path = tmp_path / "layout.json"
    layout_path.write_text(json.dumps(layout), encoding="utf-8")
    scan_path = tmp_path / "scan.bin"
    scan_path.write_bytes(struct.pack("<qhhhhhhf", 1_000_000_000, 10, 20, 30, 4, 5, 6, 22.0))
    output = tmp_path / "capture.csv"
    assert run([
        "capture-iio", str(scan_path), str(layout_path), str(output), "--max-batches", "1",
        "--source-declaration", "operator says this is a bench device",
        "--source-verification-basis", "asset label checked before capture",
    ]) == 0
    recording = load_csv(output)
    assert recording.source_kind == "unspecified"
    assert recording.source_declaration == "operator says this is a bench device"
    assert recording.source_verification_basis == "asset label checked before capture"
    assert "report_metadata" in dict(recording.metadata)


def test_event_capture_preserves_caller_classification_basis(tmp_path):
    from imu_analyzer.providers import CaptureConfiguration

    recorder = EventTriggeredRecorder(
        EventCaptureBuffer(pre_seconds=0.0, post_seconds=0.0),
        PeakThresholdTrigger(sensor="acceleration", threshold=1.0),
        lambda event_id: tmp_path / f"{event_id}.csv",
    )
    recorder.start(
        "sensor:test", "unspecified", CaptureConfiguration(),
        source_classification_basis="validated against device asset log",
    )
    saved = recorder.on_batch(_batch(0, 0.0, 2.0), received_monotonic_s=0.0)
    assert saved is not None
    recording = load_csv(saved)
    assert recording.source_kind == "unspecified"
    assert recording.source_classification_basis == "validated against device asset log"


def test_capture_stream_uses_one_build_metadata_snapshot_for_all_outputs(tmp_path, monkeypatch):
    from imu_analyzer import streaming

    snapshots = []

    def changing_metadata():
        snapshots.append(len(snapshots) + 1)
        return {"software": {"version": "test"}, "build": {"source_revision": str(snapshots[-1])}}

    monkeypatch.setattr(streaming, "report_metadata", changing_metadata)
    recorder = EventTriggeredRecorder(
        EventCaptureBuffer(pre_seconds=0.0, post_seconds=0.0),
        PeakThresholdTrigger(sensor="acceleration", threshold=1.0),
        lambda event_id: tmp_path / f"{event_id}.csv",
    )
    capture_stream(
        FakeProvider([_batch(0, 0.0, 2.0)], source="fake:snapshot"),
        tmp_path / "continuous.csv",
        max_batches=1,
        event_recorder=recorder,
    )
    continuous = load_csv(tmp_path / "continuous.csv")
    event = load_csv(recorder.saved[0])
    continuous_provenance = json.loads(dict(continuous.metadata)["report_metadata"])
    event_provenance = json.loads(dict(event.metadata)["report_metadata"])
    assert snapshots == [1]
    assert continuous_provenance == event_provenance
    assert continuous_provenance["build"]["source_revision"] == "1"


def test_capture_stream_samples_receiver_time_before_incremental_disk_write(tmp_path, monkeypatch):
    from imu_analyzer.streaming import StreamingCsvWriter

    fake_time = [0.0]
    observed = []
    original_append = StreamingCsvWriter.append

    def delayed_append(writer, batch):
        original_append(writer, batch)
        fake_time[0] += 5.0

    monkeypatch.setattr(StreamingCsvWriter, "append", delayed_append)

    class ObservedBuffer(EventCaptureBuffer):
        def append(self, batch, *, received_monotonic_s=None):
            observed.append(received_monotonic_s)
            return super().append(batch, received_monotonic_s=received_monotonic_s)

    recorder = EventTriggeredRecorder(
        ObservedBuffer(pre_seconds=0.0, post_seconds=0.0),
        PeakThresholdTrigger(sensor="acceleration", threshold=100.0),
        lambda event_id: tmp_path / f"capture.{event_id}.csv",
    )
    capture_stream(
        FakeProvider([_batch(i, float(i), 0.1) for i in range(3)]),
        tmp_path / "continuous.csv",
        event_recorder=recorder,
        receiver_clock=lambda: fake_time[0],
    )
    assert observed == [0.0, 5.0, 10.0]


def test_event_trigger_rearms_only_after_hysteresis_release():
    trigger = PeakThresholdTrigger(sensor="angular_velocity", threshold=10.0)
    assert trigger(_batch(0, 0.0, 0.5)) is None
    assert trigger(_batch(1, 0.02, 2.0)) == "threshold-00001"
    assert trigger(_batch(2, 0.04, 1.0)) is None
    assert trigger(_batch(3, 0.06, 0.2)) is None
    assert trigger(_batch(4, 0.08, 2.0)) == "threshold-00002"


def test_event_capture_cli_requires_all_trigger_window_inputs(tmp_path, capsys):
    from imu_analyzer.cli import run

    result = run([
        "capture-tcp", "127.0.0.1", "9100", str(tmp_path / "capture.csv"),
        "--max-batches", "1", "--event-trigger-threshold", "1",
    ])
    assert result == 2
    assert "requires --event-trigger-sensor" in capsys.readouterr().err


def test_capture_tcp_cli_saves_separate_triggered_event_window(tmp_path, monkeypatch, capsys):
    from imu_analyzer import providers
    from imu_analyzer.cli import run

    batches = [_batch(0, 3.0, 2.0), _batch(1, 3.02, 0.1)]
    monkeypatch.setattr(
        providers,
        "TcpJsonProvider",
        lambda *_args, **_kwargs: FakeProvider(batches, source="fake:cli-event"),
    )
    output = tmp_path / "stream.csv"
    result = run([
        "capture-tcp", "127.0.0.1", "9100", str(output), "--max-batches", "2",
        "--event-trigger-sensor", "acceleration", "--event-trigger-threshold", "1",
        "--event-pre-seconds", "0", "--event-post-seconds", "0",
    ])
    assert result == 0
    summary = json.loads(capsys.readouterr().out)
    event_path = tmp_path / "stream.threshold-00001.csv"
    assert summary["event_outputs"] == [str(event_path)]
    assert output.exists()
    event = json.loads(dict(load_csv(event_path).metadata)["event_capture"])
    assert event["trigger_threshold"] == 1
    assert event["batch_sequences"] == [0]


def test_virtual_iio_cli_records_decoded_scan_without_claiming_measured(tmp_path, capsys):
    from imu_analyzer.cli import run

    scan = tmp_path / "scan.bin"
    scan.write_bytes(b"".join(
        struct.pack("<qhhhhhhf", i * 10_000_000, i, 2, 3, 4, 5, 6, 20.0 + i)
        for i in range(2)
    ))
    channels = [
        "timestamp_ns:0:<q:1:0:s",
        "acc_x:8:<h:0.001:0:g", "acc_y:10:<h:0.001:0:g", "acc_z:12:<h:0.001:0:g",
        "gyro_x:14:<h:0.01:0:deg/s", "gyro_y:16:<h:0.01:0:deg/s",
        "gyro_z:18:<h:0.01:0:deg/s", "temperature_c:20:<f:1:0:degC",
    ]
    args = ["capture-iio-virtual", str(scan), str(tmp_path / "iio.csv"), "--frame-size", "24"]
    for channel in channels:
        args.extend(["--channel", channel])
    assert run(args) == 0
    summary = json.loads(capsys.readouterr().out)
    recording = load_csv(tmp_path / "iio.csv")
    assert summary["source_kind"] == "simulated"
    assert recording.source_kind == "simulated"
    assert recording.acceleration.sample_count == 2
    assert recording.acceleration.unit == "g"
    np.testing.assert_allclose(recording.acceleration.x, [0.0, 0.001])
    assert recording.angular_velocity.unit == "deg/s"
    assert recording.temperature is not None
    metadata = dict(recording.metadata)
    layout_json = metadata["iio_scan_layout"]
    assert len(metadata["iio_scan_layout_sha256"]) == 64
    assert hashlib.sha256(layout_json.encode()).hexdigest() == metadata["iio_scan_layout_sha256"]
    assert json.loads(layout_json)["channels"][1]["unit"] == "g"


def test_virtual_iio_cli_rejects_temperature_not_converted_to_celsius(tmp_path, capsys):
    from imu_analyzer.cli import run

    scan = tmp_path / "scan.bin"
    scan.write_bytes(struct.pack("<qhhhhhhf", 0, 0, 0, 0, 0, 0, 0, 293.15))
    channels = [
        "timestamp_ns:0:<q:1:0:s",
        "acc_x:8:<h:0.001:0:g", "acc_y:10:<h:0.001:0:g", "acc_z:12:<h:0.001:0:g",
        "gyro_x:14:<h:0.01:0:deg/s", "gyro_y:16:<h:0.01:0:deg/s",
        "gyro_z:18:<h:0.01:0:deg/s", "temperature_c:20:<f:1:0:K",
    ]
    args = ["capture-iio-virtual", str(scan), str(tmp_path / "bad.csv"), "--frame-size", "24"]
    for channel in channels:
        args.extend(["--channel", channel])
    assert run(args) == 2
    assert "must provide values in degC" in capsys.readouterr().err


def test_capture_iio_cli_reads_selected_buffer_without_marking_fixture_measured(tmp_path, capsys):
    from imu_analyzer.cli import run

    device = tmp_path / "iio-buffer.bin"
    payload = b"".join(
        struct.pack("<qhhhhhhf", i * 10_000_000, i, 2, 3, 4, 5, 6, 20.0 + i)
        for i in range(2)
    )
    device.write_bytes(payload)
    layout = tmp_path / "layout.json"
    layout.write_text(json.dumps({
        "frame_size": 24,
        "channels": [
            {"role": "timestamp_ns", "byte_offset": 0, "struct_format": "<q"},
            {"role": "acc_x", "byte_offset": 8, "struct_format": "<h", "scale": 0.001, "unit": "g"},
            {"role": "acc_y", "byte_offset": 10, "struct_format": "<h", "scale": 0.001, "unit": "g"},
            {"role": "acc_z", "byte_offset": 12, "struct_format": "<h", "scale": 0.001, "unit": "g"},
            {"role": "gyro_x", "byte_offset": 14, "struct_format": "<h", "scale": 0.01, "unit": "deg/s"},
            {"role": "gyro_y", "byte_offset": 16, "struct_format": "<h", "scale": 0.01, "unit": "deg/s"},
            {"role": "gyro_z", "byte_offset": 18, "struct_format": "<h", "scale": 0.01, "unit": "deg/s"},
            {"role": "temperature_c", "byte_offset": 20, "struct_format": "<f", "unit": "degC"},
        ],
    }), encoding="utf-8")
    output = tmp_path / "capture.csv"
    assert run([
        "capture-iio", str(device), str(layout), str(output), "--max-batches", "1",
        "--request-config", "acc_odr_hz=833:Hz",
        "--event-trigger-sensor", "acceleration", "--event-trigger-threshold", "0.0005",
        "--event-pre-seconds", "0", "--event-post-seconds", "0",
    ]) == 0
    summary = json.loads(capsys.readouterr().out)
    recording = load_csv(output)
    configuration = json.loads(dict(recording.metadata)["capture_configuration"])
    metadata = dict(recording.metadata)
    assert summary["source_kind"] == "unspecified"
    assert recording.source_kind == "unspecified"
    assert recording.source_classification_basis == "IIO device path does not independently verify physical source"
    assert configuration == [{
        "name": "acc_odr_hz", "requested": 833, "effective": None,
        "effective_status": "unknown", "unit": "Hz",
    }]
    layout_json = metadata["iio_scan_layout"]
    assert hashlib.sha256(layout_json.encode()).hexdigest() == metadata["iio_scan_layout_sha256"]
    assert json.loads(layout_json)["frame_size"] == 24
    event_path = tmp_path / "capture.threshold-00001.csv"
    assert summary["event_outputs"] == [str(event_path)]
    event_recording = load_csv(event_path)
    event_metadata = dict(event_recording.metadata)
    assert event_recording.source_kind == "unspecified"
    assert hashlib.sha256(event_metadata["iio_scan_layout"].encode()).hexdigest() == (
        event_metadata["iio_scan_layout_sha256"]
    )
    assert json.loads(event_metadata["event_capture"])["trigger_unit"] == "g"
    assert recording.acceleration.unit == "g"
    np.testing.assert_allclose(recording.acceleration.x, [0.0, 0.001])
    assert device.read_bytes() == payload
