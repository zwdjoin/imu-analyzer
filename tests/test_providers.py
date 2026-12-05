import hashlib
import io
import json
import os
import struct

import numpy as np
import pytest

from imu_analyzer.csv_io import load_csv, save_csv
from imu_analyzer.events import recording_fingerprint
from imu_analyzer.models import ImuRecording, SensorAxis
from imu_analyzer.providers import (
    CaptureConfiguration,
    ConfigurationSetting,
    FakeProvider,
    IioBufferProvider,
    IioChannel,
    IioScanLayout,
    ProviderBatch,
    ProviderGap,
    RecordingAssembler,
    TemperatureBatch,
)
from imu_analyzer.providers import iio as iio_module
from imu_analyzer.serialization import recording_provenance_data, report_metadata
from imu_analyzer.temperature import TemperatureSeries


def _axis(times, unit, offset=0.0):
    values = np.asarray(times, dtype=float) + offset
    return SensorAxis(times, values, values + 1, values + 2, unit)


def test_fake_provider_preserves_independent_sensor_and_temperature_clocks(tmp_path):
    batch = ProviderBatch(
        sequence=0,
        acceleration=_axis([0, 0.01, 0.02], "m/s^2"),
        angular_velocity=_axis([0.003, 0.023], "deg/s"),
        temperature=TemperatureBatch([0.005, 0.025], [21.0, 21.2], "board_clock"),
        gaps=(ProviderGap("acceleration", "injected overrun", 0.03, 0.04, 1),),
        acceleration_clock="acc_sensor_clock",
        angular_velocity_clock="gyro_sensor_clock",
    )
    provider = FakeProvider([batch], source="fake:independent-clocks")
    requested = CaptureConfiguration((ConfigurationSetting("acc_odr_hz", 100.0, None, "Hz"),))
    effective = provider.start(requested)
    assert effective.settings[0].effective == 100.0
    assert effective.settings[0].effective_status == "simulated"
    assert provider.source_kind == "simulated"
    assembler = RecordingAssembler(
        source=provider.source,
        source_kind=provider.source_kind,
        configuration=effective,
    )
    assembler.append(provider.read_batch())
    assert provider.read_batch() is None
    provider.stop()

    recording = assembler.finish()
    destination = tmp_path / "capture.csv"
    save_csv(destination, recording)
    restored = load_csv(destination)

    np.testing.assert_array_equal(restored.acceleration.timestamps_s, [0, 0.01, 0.02])
    np.testing.assert_array_equal(restored.angular_velocity.timestamps_s, [0.003, 0.023])
    np.testing.assert_array_equal(restored.temperature.timestamps_s, [0.005, 0.025])
    np.testing.assert_array_equal(restored.temperature.temperature_c, [21.0, 21.2])
    assert restored.source_kind == "simulated"
    assert "acc_sensor_clock" in dict(restored.metadata)["source_clocks"]
    assert "injected overrun" in dict(restored.metadata)["sample_gaps"]
    assert recording_provenance_data(restored)["verification_status"] == "not_applicable"


def test_measured_classification_requires_explicit_declaration_and_basis(tmp_path):
    axis = _axis([0, 1], "g")
    with pytest.raises(ValueError, match="declaration and verification basis"):
        ImuRecording(axis, axis, "import.csv", source_kind="measured")
    recording = ImuRecording(
        axis,
        axis,
        "capture-001",
        source_kind="measured",
        source_declaration="operator states this came from device serial 123",
        source_verification_basis="capture log and device inventory reviewed",
    )
    provenance = recording_provenance_data(recording)
    assert provenance["kind"] == "measured"
    assert provenance["verification_status"] == "recorded_not_independently_audited"
    path = tmp_path / "measured-claim.csv"
    save_csv(path, recording)
    restored = load_csv(path)
    assert restored.source_kind == "measured"
    assert restored.source_declaration == recording.source_declaration
    assert restored.source_verification_basis == recording.source_verification_basis


def test_unmarked_non_simulator_source_remains_unspecified(tmp_path):
    axis = _axis([0, 1], "g")
    path = tmp_path / "legacy.csv"
    save_csv(path, ImuRecording(axis, axis, "unknown-import"))
    loaded = load_csv(path)
    assert loaded.source_kind == "unspecified"
    assert "no explicit source classification" in loaded.source_classification_basis


def _virtual_layout():
    return IioScanLayout(
        frame_size=24,
        channels=(
            IioChannel("timestamp_ns", 0, "<q"),
            IioChannel("acc_x", 8, "<h", 0.001, 0.0, "g"),
            IioChannel("acc_y", 10, "<h", 0.001, 0.0, "g"),
            IioChannel("acc_z", 12, "<h", 0.001, 0.0, "g"),
            IioChannel("gyro_x", 14, "<h", 0.01, 0.0, "deg/s"),
            IioChannel("gyro_y", 16, "<h", 0.01, 0.0, "deg/s"),
            IioChannel("gyro_z", 18, "<h", 0.01, 0.0, "deg/s"),
            IioChannel("temperature_c", 20, "<f", 1.0, 0.0, "degC"),
        ),
        acceleration_unit="g",
        angular_velocity_unit="deg/s",
    )


def test_virtual_iio_decodes_scan_scaling_batches_and_keeps_config_unknown():
    payload = b"".join(
        struct.pack("<qhhhhhhf", index * 10_000_000, index, 2, 3, 4, 5, 6, 20 + index * 0.1)
        for index in range(4)
    )
    provider = IioBufferProvider(io.BytesIO(payload), _virtual_layout(), frames_per_batch=2)
    effective = provider.start(
        CaptureConfiguration((ConfigurationSetting("acc_odr_hz", 833, None, "Hz"),))
    )
    assert effective.settings[0].requested == 833
    assert effective.settings[0].effective is None
    assert effective.settings[0].effective_status == "unknown"
    assert provider.source_kind == "simulated"

    first = provider.read_batch()
    second = provider.read_batch()
    assert first.sequence == 0 and second.sequence == 1
    np.testing.assert_allclose(first.acceleration.timestamps_s, [0.0, 0.01])
    np.testing.assert_allclose(first.acceleration.x, [0.0, 0.001])
    np.testing.assert_allclose(first.angular_velocity.z, [0.06, 0.06])
    np.testing.assert_allclose(second.temperature.temperature_c, [20.2, 20.3], atol=1e-5)
    assert first.acceleration_clock == "iio_scan_timestamp_ns"
    assert provider.read_batch() is None
    provider.stop()


def test_iio_layout_rejects_mixed_axis_units():
    with pytest.raises(ValueError, match="one consistent unit"):
        IioScanLayout(
            frame_size=16,
            channels=(
                IioChannel("timestamp_ns", 0, "<q"),
                IioChannel("acc_x", 8, "<h", 1.0, 0.0, "g"),
                IioChannel("acc_y", 10, "<h", 1.0, 0.0, "m/s^2"),
                IioChannel("acc_z", 12, "<h", 1.0, 0.0, "g"),
            ),
        )


def test_iio_layout_and_batch_memory_are_bounded():
    with pytest.raises(ValueError, match="frame size from 1 to 65536"):
        IioScanLayout(
            frame_size=1024 * 1024 * 1024,
            channels=(IioChannel("timestamp_ns", 0, "<q"),),
        )
    with pytest.raises(ValueError, match="between 1 and 256"):
        IioBufferProvider(io.BytesIO(), _virtual_layout(), frames_per_batch=257)


def test_iio_device_provider_uses_read_only_nonblocking_and_retains_partial_frames(
    tmp_path, monkeypatch
):
    read_fd, write_fd = os.pipe()
    os.set_blocking(read_fd, False)
    observed_flags = []
    def open_pipe(path, flags):
        observed_flags.append(flags)
        return os.dup(read_fd)

    monkeypatch.setattr(iio_module.os, "open", open_pipe)
    provider = iio_module.IioDeviceProvider(
        tmp_path / "explicit-buffer", _virtual_layout(), read_timeout_s=0.01
    )
    try:
        provider.start(CaptureConfiguration())
        assert observed_flags == [iio_module.os.O_RDONLY | iio_module.os.O_NONBLOCK]
        payload = struct.pack("<qhhhhhhf", 1_000_000, 1, 2, 3, 4, 5, 6, 20.0)
        os.write(write_fd, payload[:5])
        with pytest.raises(TimeoutError, match="no complete scan frame"):
            provider.read_batch()
        os.write(write_fd, payload[5:])
        batch = provider.read_batch()
        np.testing.assert_allclose(batch.acceleration.x, [0.001])
    finally:
        provider.stop()
        os.close(read_fd)
        os.close(write_fd)


def test_virtual_iio_rejects_truncated_frames_and_nonmonotonic_clock():
    truncated = IioBufferProvider(io.BytesIO(b"\x00"), _virtual_layout())
    truncated.start(CaptureConfiguration())
    with pytest.raises(ValueError, match="truncated scan frame"):
        truncated.read_batch()

    payload = struct.pack("<qhhhhhhf", 10, 0, 0, 0, 0, 0, 0, 20.0)
    payload += struct.pack("<qhhhhhhf", 10, 0, 0, 0, 0, 0, 0, 20.0)
    provider = IioBufferProvider(io.BytesIO(payload), _virtual_layout())
    provider.start(CaptureConfiguration())
    with pytest.raises(ValueError, match="timestamps must increase"):
        provider.read_batch()


def test_configuration_values_are_not_fabricated():
    with pytest.raises(ValueError, match="unknown effective configuration"):
        ConfigurationSetting("scale", 2, 2, "g", "unknown")
    with pytest.raises(ValueError, match="requires a value"):
        ConfigurationSetting("scale", 2, None, "g", "observed")


def test_recording_assembler_marks_sequence_gaps_without_filling_samples():
    assembler = RecordingAssembler(
        source="fake:drop-fixture",
        source_kind="simulated",
        configuration=CaptureConfiguration(),
    )
    assembler.append(ProviderBatch(0, _axis([0, 0.01], "g"), _axis([0.002], "deg/s")))
    assembler.append(ProviderBatch(3, _axis([0.04], "g"), _axis([0.042], "deg/s")))
    recording = assembler.finish()
    assert recording.acceleration.sample_count == 3
    assert recording.angular_velocity.sample_count == 2
    gap_data = json.loads(dict(recording.metadata)["sample_gaps"])
    assert gap_data[0]["sensor"] == "stream"
    assert gap_data[0]["missing_samples"] is None
    assert gap_data[0]["missing_batches"] == 2


def test_recording_assembler_rejects_unit_changes_between_batches():
    assembler = RecordingAssembler(
        source="fake:unit-change",
        source_kind="simulated",
        configuration=CaptureConfiguration(),
    )
    assembler.append(ProviderBatch(0, _axis([0.0], "g"), _axis([0.001], "deg/s")))
    with pytest.raises(ValueError, match="acceleration unit cannot change"):
        assembler.append(
            ProviderBatch(1, _axis([0.01], "m/s^2"), _axis([0.011], "deg/s"))
        )


def test_recording_assembler_rejects_clock_identity_changes():
    assembler = RecordingAssembler(
        source="fake:clock-change",
        source_kind="simulated",
        configuration=CaptureConfiguration(),
    )
    assembler.append(ProviderBatch(
        0,
        _axis([0.0], "g"),
        _axis([0.001], "deg/s"),
        acceleration_clock="clock-a",
        angular_velocity_clock="gyro-clock",
    ))
    with pytest.raises(ValueError, match="acceleration source clock cannot change"):
        assembler.append(ProviderBatch(
            1,
            _axis([0.01], "g"),
            _axis([0.011], "deg/s"),
            acceleration_clock="clock-b",
            angular_velocity_clock="gyro-clock",
        ))


def test_clock_metadata_is_preserved_per_batch_without_overwrite():
    assembler = RecordingAssembler(
        source="fake:clock-metadata",
        source_kind="simulated",
        configuration=CaptureConfiguration(),
    )
    assembler.append(ProviderBatch(
        0,
        _axis([0.0], "g"),
        _axis([0.001], "deg/s"),
        clock_metadata=(("clock_epoch", "epoch-a"),),
    ))
    assembler.append(ProviderBatch(
        1,
        _axis([0.01], "g"),
        _axis([0.011], "deg/s"),
        clock_metadata=(("clock_epoch", "epoch-b"),),
    ))
    recording = assembler.finish()
    metadata = json.loads(dict(recording.metadata)["source_clock_metadata"])
    assert metadata == [
        {"sequence": 0, "metadata": {"clock_epoch": "epoch-a"}},
        {"sequence": 1, "metadata": {"clock_epoch": "epoch-b"}},
    ]


def test_report_metadata_includes_build_identity_or_explicit_unknown(monkeypatch):
    monkeypatch.delenv("IMU_ANALYZER_BUILD_COMMIT", raising=False)
    monkeypatch.delenv("GITHUB_SHA", raising=False)
    metadata = report_metadata()
    assert metadata["software"]["version"]
    assert "build_commit" in metadata["build"]
    assert "build_commit_basis" in metadata["build"]
    assert "source_tree_clean" in metadata["build"]


def test_recording_fingerprint_includes_provenance_and_independent_temperature():
    axis = _axis([0, 1], "g")
    base = ImuRecording(axis, axis, "capture", source_kind="unspecified")
    measured_claim = ImuRecording(
        axis,
        axis,
        "capture",
        source_kind="measured",
        source_declaration="declared by operator",
        source_verification_basis="device session record",
    )
    assert recording_fingerprint(base) != recording_fingerprint(measured_claim)

    with_temperature = ImuRecording(
        axis,
        axis,
        "capture",
        temperature=TemperatureSeries(
            [0.1, 0.9], [20.0, 21.0], "temperature.csv", hashlib.sha256(b"temp").hexdigest()
        ),
    )
    assert recording_fingerprint(base) != recording_fingerprint(with_temperature)

