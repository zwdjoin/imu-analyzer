import itertools
import json

import numpy as np
import pytest

from imu_analyzer.providers import (
    CaptureConfiguration,
    ConfigurationSetting,
    SysfsObservedSetting,
    SysfsPollingLayout,
    SysfsPollingProvider,
    SysfsRawChannel,
    load_sysfs_polling_layout,
)


def _channel(tmp_path, name, raw, unit, scale, *, scale_path=None, offset=0):
    raw_path = tmp_path / f"{name}_raw"
    raw_path.write_text(f"{raw}\n", encoding="ascii")
    return SysfsRawChannel(
        raw_path,
        unit,
        scale=scale if scale_path is None else None,
        scale_path=scale_path,
        offset=offset,
    )


def _layout(tmp_path):
    accel_scale = tmp_path / "accel_scale"
    gyro_scale = tmp_path / "gyro_scale"
    temperature_scale = tmp_path / "temp_scale"
    odr = tmp_path / "sampling_frequency"
    accel_scale.write_text("0.5\n", encoding="ascii")
    gyro_scale.write_text("0.000076\n", encoding="ascii")
    temperature_scale.write_text("0.01\n", encoding="ascii")
    odr.write_text("104\n", encoding="ascii")
    acceleration = tuple(
        _channel(tmp_path, f"acc_{axis}", value, "m/s^2", 1.0, scale_path=accel_scale)
        for axis, value in zip("xyz", (2, -4, 6), strict=True)
    )
    angular_velocity = tuple(
        _channel(tmp_path, f"gyro_{axis}", value, "rad/s", 1.0, scale_path=gyro_scale)
        for axis, value in zip("xyz", (100, -200, 300), strict=True)
    )
    temperature = _channel(
        tmp_path, "temperature", 2500, "degC", 1.0, scale_path=temperature_scale
    )
    return SysfsPollingLayout(
        acceleration=acceleration,
        angular_velocity=angular_velocity,
        temperature=temperature,
        observed_settings=(SysfsObservedSetting("acc_odr_hz", odr, "Hz"),),
        source_name="sysfs-iio:asm330lhh-profile",
    )


def _clock():
    counter = itertools.count(1_000_000_000, 10_000)
    return lambda: next(counter)


def test_sysfs_provider_reads_only_and_preserves_raw_converted_and_host_timing(tmp_path):
    layout = _layout(tmp_path)
    before = {path.name: path.read_text(encoding="ascii") for path in tmp_path.iterdir()}
    provider = SysfsPollingProvider(layout, poll_interval_s=1e-9, clock_ns=_clock())
    effective = provider.start(CaptureConfiguration((
        ConfigurationSetting("acc_odr_hz", 104, None, "Hz"),
        ConfigurationSetting("device_range_g", 2, None, "g"),
        ConfigurationSetting("sysfs.acceleration.x.scale", 0.45, None, "m/s^2/LSB"),
    )))

    assert provider.source_kind == "unspecified"
    settings = {setting.name: setting for setting in effective.settings}
    assert settings["acc_odr_hz"].requested == 104
    assert settings["acc_odr_hz"].effective == 104
    assert settings["acc_odr_hz"].effective_status == "observed"
    assert settings["device_range_g"].effective is None
    assert settings["device_range_g"].effective_status == "unknown"
    assert settings["sysfs.acceleration.x.scale"].requested == 0.45
    assert settings["sysfs.acceleration.x.scale"].effective == 0.5

    batch = provider.read_batch()
    provider.stop()

    assert batch.sequence == 0
    assert batch.acceleration_clock.startswith("CLOCK_MONOTONIC host observation")
    assert batch.angular_velocity_clock.startswith("CLOCK_MONOTONIC host observation")
    np.testing.assert_allclose(batch.acceleration.x, [1.0])
    np.testing.assert_allclose(batch.acceleration.y, [-2.0])
    np.testing.assert_allclose(batch.angular_velocity.x, [0.0076])
    np.testing.assert_allclose(batch.temperature.temperature_c, [25.0])
    capture = json.loads(dict(batch.clock_metadata)["sysfs_observation"])
    assert capture["sensor_timestamps_available"] is False
    assert capture["poll_interval_observed_ns"] is None
    assert capture["duplicate_sensor_sample_detection"].startswith("unavailable")
    assert capture["hardware_sample_loss_detection"].startswith("unavailable")
    assert capture["reads"][0]["raw"] == 2
    assert capture["reads"][0]["converted"] == 1.0
    assert capture["reads"][0]["ended_ns"] >= capture["reads"][0]["started_ns"]
    assert capture["reads"][0]["duration_ns"] == (
        capture["reads"][0]["ended_ns"] - capture["reads"][0]["started_ns"]
    )
    assert {path.name: path.read_text(encoding="ascii") for path in tmp_path.iterdir()} == before


def test_sysfs_provider_reports_failed_axis_without_fabricating_vector(tmp_path):
    layout = _layout(tmp_path)
    layout.acceleration[1].raw_path.unlink()
    provider = SysfsPollingProvider(layout, poll_interval_s=1e-9, clock_ns=_clock())
    provider.start(CaptureConfiguration())

    batch = provider.read_batch()
    provider.stop()

    assert batch.acceleration is None
    assert batch.angular_velocity is not None
    assert any(gap.sensor == "acceleration" for gap in batch.gaps)
    capture = json.loads(dict(batch.clock_metadata)["sysfs_observation"])
    assert capture["failed_reads"]["acceleration"][0]["channel"] == "acceleration.y"
    assert "FileNotFoundError" in capture["failed_reads"]["acceleration"][0]["error"]


def test_sysfs_profile_loader_requires_explicit_axes_and_rejects_unknown_fields(tmp_path):
    profile = tmp_path / "profile.json"
    channel = {"raw_path": str(tmp_path / "raw"), "unit": "m/s^2", "scale": 1.0}
    profile.write_text(json.dumps({
        "acceleration": {"x": channel, "y": channel, "z": channel},
        "angular_velocity": {"x": {**channel, "unit": "rad/s"}, "y": {**channel, "unit": "rad/s"}, "z": {**channel, "unit": "rad/s"}},
        "unexpected": True,
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="documented fields"):
        load_sysfs_polling_layout(profile)


def test_sysfs_provider_refuses_temperature_transform_not_in_degc(tmp_path):
    layout = _layout(tmp_path)
    bad_temperature = SysfsRawChannel(tmp_path / "temp_raw", "K", scale=1.0)
    with pytest.raises(ValueError, match="must produce degC"):
        SysfsPollingLayout(
            layout.acceleration,
            layout.angular_velocity,
            temperature=bad_temperature,
        )


def test_capture_sysfs_reuses_streaming_outputs_and_keeps_source_unspecified(tmp_path, capsys):
    from imu_analyzer.cli import run

    layout = _layout(tmp_path)
    profile_path = tmp_path / "profile.json"
    profile_path.write_text(json.dumps({
        "source_name": layout.source_name,
        "acceleration": {
            axis: {
                "raw_path": str(channel.raw_path),
                "unit": channel.unit,
                "scale_path": str(channel.scale_path),
            }
            for axis, channel in zip("xyz", layout.acceleration, strict=True)
        },
        "angular_velocity": {
            axis: {
                "raw_path": str(channel.raw_path),
                "unit": channel.unit,
                "scale_path": str(channel.scale_path),
            }
            for axis, channel in zip("xyz", layout.angular_velocity, strict=True)
        },
        "temperature": {
            "raw_path": str(layout.temperature.raw_path),
            "unit": layout.temperature.unit,
            "scale_path": str(layout.temperature.scale_path),
        },
        "observed_settings": [{
            "name": "acc_odr_hz",
            "path": str(layout.observed_settings[0].path),
            "unit": "Hz",
        }],
    }), encoding="utf-8")
    output = tmp_path / "capture.csv"

    assert run([
        "capture-sysfs", str(profile_path), str(output), "--max-batches", "2", "--poll-interval", "0.000001"
    ]) == 0

    summary = json.loads(capsys.readouterr().out)
    assert summary["recording_kind"] == "unspecified"
    assert summary["sensor_timestamps_available"] is False
    assert summary["device_settings_written"] is False
    rows = output.read_text(encoding="utf-8").splitlines()
    assert len(rows) == 3
    sidecar = json.loads(output.with_suffix(".csv.json").read_text(encoding="utf-8"))
    assert sidecar["recording_kind"] == "unspecified"
    assert sidecar["source_classification_basis"] == "sysfs raw paths do not independently verify physical source"
    log_path = tmp_path / sidecar["capture_log"]["path"]
    record = json.loads(log_path.read_text(encoding="utf-8").splitlines()[0])
    observation = json.loads(record["clock_metadata"]["sysfs_observation"])
    assert observation["reads"][0]["raw"] == 2
    assert observation["reads"][0]["converted"] == 1.0


def test_sysfs_provider_rejects_nonpositive_poll_interval(tmp_path):
    layout = _layout(tmp_path)
    with pytest.raises(ValueError, match="poll interval"):
        SysfsPollingProvider(layout, poll_interval_s=0)


@pytest.mark.parametrize("value", ["nan", "inf", "-inf"])
def test_sysfs_provider_rejects_nonfinite_observed_setting(tmp_path, value):
    layout = _layout(tmp_path)
    setting_path = layout.observed_settings[0].path
    setting_path.write_text(value, encoding="ascii")
    provider = SysfsPollingProvider(layout)

    with pytest.raises(ValueError, match="non-finite sysfs setting"):
        provider.start(CaptureConfiguration())
