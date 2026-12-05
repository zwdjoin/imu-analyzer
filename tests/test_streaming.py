from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

import numpy as np
import pytest

from imu_analyzer.csv_io import load_csv
from imu_analyzer.models import SensorAxis
from imu_analyzer.providers import (
    CaptureConfiguration,
    FakeProvider,
    ProviderBatch,
    ProviderGap,
    TemperatureBatch,
)
from imu_analyzer.streaming import CaptureInterruptedError, StreamingCsvWriter, capture_stream


def _axis(times, unit, offset=0.0):
    values = np.asarray(times, dtype=float) + offset
    return SensorAxis(times, values, values + 1, values + 2, unit)


def _batch(sequence, start, *, include_temperature=True, gaps=()):
    return ProviderBatch(
        sequence,
        _axis([start, start + 0.01], "g"),
        _axis([start + 0.002], "deg/s"),
        TemperatureBatch([start + 0.003], [20 + start], "board_clock") if include_temperature else None,
        tuple(gaps),
        "acc_clock",
        "gyro_clock",
        (("epoch", str(sequence)),),
    )


def test_streaming_writer_preserves_clocks_temperature_provenance_and_log(tmp_path):
    destination = tmp_path / "capture.csv"
    writer = StreamingCsvWriter(
        destination,
        source="fake:stream",
        source_kind="simulated",
        configuration=CaptureConfiguration(),
    )
    writer.append(_batch(0, 0.0))
    writer.append(_batch(1, 0.02))
    assert writer.finalize() == destination

    recording = load_csv(destination)
    np.testing.assert_array_equal(recording.acceleration.timestamps_s, [0.0, 0.01, 0.02, 0.03])
    np.testing.assert_array_equal(recording.angular_velocity.timestamps_s, [0.002, 0.022])
    np.testing.assert_allclose(recording.temperature.timestamps_s, [0.003, 0.023])
    assert recording.source_kind == "simulated"
    metadata = dict(recording.metadata)
    assert json.loads(metadata["source_clocks"]) == {
        "acceleration": "acc_clock",
        "angular_velocity": "gyro_clock",
        "temperature": "board_clock",
    }
    log_reference = json.loads(metadata["capture_log"])
    assert log_reference["status"] == "present_not_verified"
    log_path = tmp_path / log_reference["path"]
    assert hashlib.sha256(log_path.read_bytes()).hexdigest() == log_reference["sha256"]
    lines = [json.loads(line) for line in log_path.read_text().splitlines()]
    assert len(lines) == 2
    assert lines[1]["clock_metadata"] == {"epoch": "1"}
    assert lines[1]["temperature_samples"] == [{"time_s": 0.023, "temperature_c": 20.02}]


def test_streaming_writer_records_batch_gaps_without_inventing_sample_counts(tmp_path):
    destination = tmp_path / "gaps.csv"
    writer = StreamingCsvWriter(
        destination,
        source="fake:gaps",
        source_kind="simulated",
        configuration=CaptureConfiguration(),
        max_gap_entries=1,
    )
    writer.append(_batch(0, 0.0, include_temperature=False))
    writer.append(_batch(
        3,
        0.04,
        include_temperature=False,
        gaps=(ProviderGap("angular_velocity", "injected overrun", missing_samples=2),),
    ))
    writer.finalize()

    metadata = dict(load_csv(destination).metadata)
    gaps = json.loads(metadata["sample_gaps"])
    assert len(gaps) == 1
    assert gaps[0]["reason"] == "provider batch sequence discontinuity"
    assert gaps[0]["missing_samples"] is None
    assert gaps[0]["missing_batches"] == 2
    assert metadata["sample_gap_count"] == "2"
    assert metadata["sample_gap_history_truncated"] == "true"
    log_reference = json.loads(metadata["capture_log"])
    log = json.loads((tmp_path / log_reference["path"]).read_text().splitlines()[1])
    assert log["gaps"][1]["missing_samples"] == 2


def test_capture_stream_stops_by_batch_limit_and_finalizes_existing_csv(tmp_path):
    provider = FakeProvider([_batch(0, 0.0), _batch(1, 0.02)], source="fake:run")
    result = capture_stream(provider, tmp_path / "limited.csv", max_batches=1)
    assert result.batch_count == 1
    assert result.acceleration_samples == 2
    assert result.angular_velocity_samples == 1
    assert result.temperature_samples == 1
    assert result.gap_count == 0
    assert load_csv(result.output).source_kind == "simulated"


def test_capture_stream_cancellation_keeps_recorded_samples(tmp_path):
    stop_event = threading.Event()

    class CancellingProvider:
        source = "fake:cancel"
        source_kind = "simulated"

        def __init__(self):
            self.sequence = 0

        def start(self, requested):
            return requested

        def read_batch(self, max_samples=256):
            batch = _batch(self.sequence, self.sequence * 0.02)
            self.sequence += 1
            if self.sequence == 2:
                stop_event.set()
            return batch

        def stop(self):
            pass

    result = capture_stream(
        CancellingProvider(), tmp_path / "cancelled.csv", stop_event=stop_event
    )
    assert result.batch_count == 2
    recording = load_csv(result.output)
    assert recording.acceleration.sample_count == 4
    assert dict(recording.metadata)["capture_status"] == "complete"


class _FailingProvider:
    source = "tcp://fixture:1234"
    source_kind = "unspecified"

    def __init__(self):
        self._started = False
        self._sent = False

    def start(self, requested):
        self._started = True
        return requested

    def read_batch(self, max_samples=256):
        assert self._started
        if not self._sent:
            self._sent = True
            return _batch(0, 0.0)
        raise ConnectionError("injected disconnect exhaustion")

    def stop(self):
        self._started = False


def test_capture_stream_preserves_partial_file_and_marks_interruption(tmp_path):
    destination = tmp_path / "partial.csv"
    with pytest.raises(CaptureInterruptedError, match="partial capture saved") as error:
        capture_stream(_FailingProvider(), destination)
    assert error.value.output == destination
    recording = load_csv(destination)
    metadata = dict(recording.metadata)
    assert metadata["capture_status"] == "interrupted"
    assert metadata["capture_error"] == "injected disconnect exhaustion"
    assert recording.source_kind == "unspecified"


def test_streaming_writer_rejects_unit_clock_changes_and_existing_files(tmp_path):
    destination = tmp_path / "capture.csv"
    writer = StreamingCsvWriter(
        destination,
        source="fake:validation",
        source_kind="simulated",
        configuration=CaptureConfiguration(),
    )
    writer.append(_batch(0, 0.0))
    with pytest.raises(ValueError, match="acceleration unit"):
        writer.append(ProviderBatch(
            1,
            _axis([0.02], "m/s^2"),
            _axis([0.021], "deg/s"),
            acceleration_clock="acc_clock",
            angular_velocity_clock="gyro_clock",
        ))
    writer.abort()
    assert not destination.exists()
    assert not list(tmp_path.glob("*.partial"))

    writer = StreamingCsvWriter(
        destination,
        source="fake:validation",
        source_kind="simulated",
        configuration=CaptureConfiguration(),
    )
    writer.append(_batch(0, 0.0))
    writer.finalize()
    with pytest.raises(FileExistsError, match="already exists"):
        StreamingCsvWriter(
            destination,
            source="fake:validation",
            source_kind="simulated",
            configuration=CaptureConfiguration(),
        )


def test_streaming_writer_rejects_blank_measured_provenance(tmp_path):
    with pytest.raises(ValueError, match="non-empty string"):
        StreamingCsvWriter(
            tmp_path / "blank-source.csv",
            source="tcp://device.example:9100",
            source_kind="measured",
            source_declaration="   ",
            source_verification_basis="site observation",
            configuration=CaptureConfiguration(),
        )
    assert not (tmp_path / "blank-source.csv.capture.lock").exists()


def test_streaming_writer_hashes_large_capture_log_without_read_bytes(tmp_path, monkeypatch):
    writer = StreamingCsvWriter(
        tmp_path / "large-log.csv",
        source="fake:large-log",
        source_kind="simulated",
        configuration=CaptureConfiguration(),
    )
    writer.append(ProviderBatch(
        0,
        _axis([0.0], "g"),
        _axis([0.001], "deg/s"),
        clock_metadata=(("fixture", "x" * (2 * 1024 * 1024)),),
    ))
    monkeypatch.setattr(Path, "read_bytes", lambda _self: (_ for _ in ()).throw(AssertionError()))
    assert writer.finalize().is_file()
