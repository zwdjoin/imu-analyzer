import numpy as np
import pytest

from imu_analyzer.analysis import (
    calculate_recording_time_domain_features,
    calculate_sensor_time_domain_features,
)
from imu_analyzer.models import ImuRecording, SensorAxis


def axis(times, x, y=None, z=None, unit="m/s^2"):
    x = np.asarray(x, dtype=float)
    zeros = np.zeros_like(x)
    return SensorAxis(
        np.asarray(times, dtype=float),
        x,
        zeros if y is None else np.asarray(y, dtype=float),
        zeros if z is None else np.asarray(z, dtype=float),
        unit,
    )


def test_jerk_uses_actual_irregular_times_and_second_order_edges():
    times = np.array([0.0, 0.1, 0.4, 0.9, 1.0])
    acceleration = 3 * times**2 + 2 * times + 1
    result = calculate_sensor_time_domain_features(axis(times, acceleration)).channels["x"]
    expected_jerk = 6 * times + 2

    assert result.jerk_peak == pytest.approx(np.max(np.abs(expected_jerk)))
    assert result.jerk_rms == pytest.approx(np.sqrt(np.mean(expected_jerk**2)))
    assert result.jerk_unit == "m/s^3"


def test_peak_crest_factor_kurtosis_and_peak_prominence_have_explicit_formulas():
    result = calculate_sensor_time_domain_features(
        axis(np.arange(7), [0, 1, 0, -2, 0, 0.5, 0]), minimum_peak_prominence=1
    ).channels["x"]

    assert result.peak == 2
    assert result.rms == pytest.approx(np.sqrt(5.25 / 7))
    assert result.crest_factor == pytest.approx(2 / np.sqrt(5.25 / 7))
    values = np.array([0, 1, 0, -2, 0, 0.5, 0], dtype=float)
    centered = values - np.mean(values)
    assert result.pearson_kurtosis == pytest.approx(np.mean(centered**4) / np.mean(centered**2) ** 2)
    assert result.peak_count == 2


def test_decay_requires_a_sustained_ten_percent_tail_and_uses_real_time():
    result = calculate_sensor_time_domain_features(
        axis([0, 0.1, 0.2, 0.6, 1.0], [0, 10, 5, 0.9, 0.5])
    ).channels["x"]
    assert result.decay_time_s == pytest.approx(0.5)

    unsettled = calculate_sensor_time_domain_features(
        axis([0, 1, 2, 3], [0, 10, 0, 2])
    ).channels["x"]
    assert unsettled.decay_time_s is None


def test_energy_ratios_integrate_each_axis_over_actual_timestamps():
    result = calculate_sensor_time_domain_features(
        axis([0, 0.1, 0.4, 0.5], [2, 2, 2, 2], [1, 1, 1, 1])
    )
    assert result.axis_energy_ratio == pytest.approx({"x": 0.8, "y": 0.2, "z": 0})
    assert result.vector_magnitude.peak == pytest.approx(np.sqrt(5))


def test_zero_signal_marks_undefined_ratios_and_shape_features():
    result = calculate_sensor_time_domain_features(axis([0, 1, 2], [0, 0, 0]))
    x = result.channels["x"]
    assert result.axis_energy_ratio is None
    assert x.crest_factor is None
    assert x.pearson_kurtosis is None
    assert x.decay_time_s is None
    assert x.jerk_peak == 0


def test_selection_is_inclusive_and_requires_three_samples():
    sensor = axis(np.arange(5), np.arange(5))
    result = calculate_sensor_time_domain_features(sensor, 1, 3)
    assert result.channels["x"].duration_s == 2
    with pytest.raises(ValueError, match="three samples"):
        calculate_sensor_time_domain_features(sensor, 1, 2)
    with pytest.raises(ValueError, match="outside"):
        calculate_sensor_time_domain_features(sensor, -1, 2)


def test_recording_uses_independent_sensor_clocks_and_integrates_gyro_orientation():
    acceleration = axis([0, 0.25, 0.5, 0.75, 1], [0, 0, 0, 0, 0])
    gyro = axis([0, 0.2, 0.7, 1], [0, 0, 0, 0], z=[90, 90, 90, 90], unit="deg/s")
    recording = ImuRecording(acceleration, gyro, "synthetic")

    result = calculate_recording_time_domain_features(recording)
    assert result.acceleration.channels["x"].duration_s == 1
    assert result.angular_velocity.channels["z"].duration_s == 1
    assert result.net_orientation_change_deg == pytest.approx(90)
    assert result.orientation_status == "integrated_relative_rotation"


def test_orientation_supports_radians_and_explicitly_reports_unknown_units():
    times = [0, 0.5, 1]
    acceleration = axis(times, [0, 0, 0])
    radians = axis(times, [0, 0, 0], z=[np.pi / 2] * 3, unit="rad/s")
    assert calculate_recording_time_domain_features(
        ImuRecording(acceleration, radians, "synthetic")
    ).net_orientation_change_deg == pytest.approx(90)

    unknown = axis(times, [0, 0, 0], z=[1, 1, 1], unit="custom")
    result = calculate_recording_time_domain_features(
        ImuRecording(acceleration, unknown, "synthetic")
    )
    assert result.net_orientation_change_deg is None
    assert result.orientation_status == "unsupported_angular_velocity_unit"


def test_recording_features_can_use_explicit_aligned_dynamic_acceleration():
    times = [0, 0.25, 0.5, 0.75]
    acceleration = axis(times, [9, 9, 9, 9])
    gyro = axis(times, [0, 0, 0, 0], unit="deg/s")
    dynamic = axis(times, [0, 1, 0, -1])
    recording = ImuRecording(acceleration, gyro, "synthetic")

    result = calculate_recording_time_domain_features(recording, dynamic_acceleration=dynamic)
    assert result.acceleration_component == "explicit_dynamic"
    assert result.acceleration.channels["x"].peak == 1
    assert result.acceleration.vector_magnitude.peak == 1

    misaligned = axis([0, 0.2, 0.5, 0.75], [0, 1, 0, -1])
    with pytest.raises(ValueError, match="timestamps must match"):
        calculate_recording_time_domain_features(recording, dynamic_acceleration=misaligned)


def test_invalid_peak_prominence_is_rejected():
    with pytest.raises(ValueError, match="minimum_peak_prominence"):
        calculate_sensor_time_domain_features(axis([0, 1, 2], [0, 1, 0]), minimum_peak_prominence=-1)
