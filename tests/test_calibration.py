import numpy as np
import pytest

from imu_analyzer.calibration import (
    Calibration,
    calibrate_sensor,
    fit_calibration,
    process_acceleration,
)
from imu_analyzer.models import SensorAxis


def test_calibration_bias_rotation_and_dynamic_component_preserve_raw():
    raw = SensorAxis(
        [0, .1, .2],
        [1.1, 1.1, 1.1],
        [2.0, 3.0, 2.0],
        [3.0, 3.0, 4.0],
        "m/s^2",
    )
    calibration = Calibration(
        bias=[1.0, 2.0, 3.0],
        transform=[[0, -1, 0], [1, 0, 0], [0, 0, 1]],
        reference="static six-position calibration set v1",
    )
    original = np.column_stack((raw.x, raw.y, raw.z)).copy()

    result = process_acceleration(raw, calibration, static_reference=[0, 0, 0])

    np.testing.assert_allclose(
        np.column_stack((result.calibrated.x, result.calibrated.y, result.calibrated.z)),
        [[0, .1, 0], [-1, .1, 0], [0, .1, 1]],
    )
    assert result.dynamic is not None
    np.testing.assert_array_equal(result.dynamic.x, result.calibrated.x)
    np.testing.assert_array_equal(np.column_stack((raw.x, raw.y, raw.z)), original)
    assert result.calibration_reference == "static six-position calibration set v1"
    assert result.static_reference == "explicit 3-vector"


def test_calibration_accepts_small_invertible_counts_to_si_transform():
    calibration = Calibration(
        bias=[0, 0, 0],
        transform=np.eye(3) * 1e-5,
        reference="raw-counts-to-si fixture",
        input_unit="counts",
        output_unit="m/s^2",
    )

    np.testing.assert_allclose(calibration.transform, np.eye(3) * 1e-5)
    sensor = SensorAxis([0], [1000], [2000], [3000], "counts")
    assert calibrate_sensor(sensor, calibration).unit == "m/s^2"
    with pytest.raises(ValueError, match="calibration expects counts"):
        calibrate_sensor(
            SensorAxis([0], [1], [2], [3], "g"),
            calibration,
        )


def test_dynamic_separation_accepts_timestamp_aligned_reference_only():
    raw = SensorAxis([0, .1], [1, 2], [0, 0], [0, 0], "m/s^2")
    reference = SensorAxis([0, .1], [1, 1], [0, 0], [0, 0], "m/s^2")
    calibration = Calibration([0, 0, 0], np.eye(3), "fixture")

    result = process_acceleration(raw, calibration, static_reference=reference)

    assert result.dynamic is not None
    np.testing.assert_array_equal(result.dynamic.x, [0, 1])
    mismatched = SensorAxis([0, .2], [1, 1], [0, 0], [0, 0], "m/s^2")
    with pytest.raises(ValueError, match="timestamps must exactly match"):
        process_acceleration(raw, calibration, static_reference=mismatched)


@pytest.mark.parametrize(
    "bias,matrix,reference",
    [
        ([0, 0], np.eye(3), "test"),
        ([0, 0, 0], np.zeros((3, 3)), "test"),
        ([0, np.nan, 0], np.eye(3), "test"),
        ([0, 0, 0], np.eye(3), ""),
    ],
)
def test_calibration_rejects_invalid_explicit_parameters(bias, matrix, reference):
    with pytest.raises(ValueError):
        Calibration(bias, matrix, reference)


def test_multi_pose_fit_recovers_bias_transform_and_residuals():
    expected = 9.80665 * np.vstack((np.eye(3), -np.eye(3)))
    transform = np.array([[1.02, 0.01, 0.0], [-0.02, 0.98, 0.01], [0.0, 0.03, 1.01]])
    bias = np.array([0.12, -0.2, 0.4])
    measured = expected @ np.linalg.inv(transform.T) + bias

    fit = fit_calibration(
        measured,
        expected,
        reference="six-face fixture, 9.80665 m/s^2",
    )

    np.testing.assert_allclose(fit.calibration.bias, bias, atol=1e-12)
    np.testing.assert_allclose(fit.calibration.transform, transform, atol=1e-12)
    assert fit.pose_count == 6
    assert fit.residual_rms == pytest.approx(0, abs=1e-12)
    assert fit.maximum_residual == pytest.approx(0, abs=1e-12)
    assert fit.condition_number < 6
    np.testing.assert_allclose(fit.residuals, np.zeros((6, 3)), atol=1e-12)


def test_temperature_multi_pose_fit_recovers_input_bias_drift():
    expected_one_temperature = 9.80665 * np.vstack((np.eye(3), -np.eye(3)))
    expected = np.vstack((expected_one_temperature, expected_one_temperature))
    temperatures = np.repeat([10.0, 30.0], 6)
    reference_temperature = 20.0
    transform = np.array([[1.02, 0.01, 0.0], [-0.02, 0.98, 0.01], [0.0, 0.03, 1.01]])
    bias = np.array([0.12, -0.2, 0.4])
    temperature_coefficient = np.array([0.003, -0.001, 0.002])
    measured = (
        expected @ np.linalg.inv(transform.T)
        + bias
        + (temperatures - reference_temperature)[:, None] * temperature_coefficient
    )

    fit = fit_calibration(
        measured,
        expected,
        reference="six-face multi-temperature fixture",
        input_unit="counts",
        output_unit="m/s^2",
        temperatures_c=temperatures,
        reference_temperature_c=reference_temperature,
    )

    np.testing.assert_allclose(fit.calibration.bias, bias, atol=1e-12)
    np.testing.assert_allclose(fit.calibration.transform, transform, atol=1e-12)
    np.testing.assert_allclose(fit.calibration.temperature_coefficient, temperature_coefficient, atol=1e-12)
    assert fit.calibration.reference_temperature_c == reference_temperature
    assert fit.residual_rms == pytest.approx(0, abs=1e-12)


def test_calibrate_sensor_applies_explicit_per_sample_temperatures():
    from imu_analyzer.calibration import Calibration, calibrate_sensor

    sensor = SensorAxis(
        [0.0, 0.5, 1.0],
        [1.0, 1.0, 1.0],
        [2.0, 2.0, 2.0],
        [3.0, 3.0, 3.0],
        "g",
    )
    coefficient = np.array([0.1, -0.2, 0.3])
    calibration = Calibration(
        np.zeros(3), np.eye(3), "thermal fixture", temperature_coefficient=coefficient,
        reference_temperature_c=20,
    )
    corrected = calibrate_sensor(sensor, calibration, temperatures_c=[10, 20, 30])
    np.testing.assert_allclose(
        np.column_stack((corrected.x, corrected.y, corrected.z)),
        [[2, 0, 6], [1, 2, 3], [0, 4, 0]],
    )
    with pytest.raises(ValueError, match="one finite value per sensor sample"):
        calibrate_sensor(sensor, calibration, temperatures_c=[10, np.nan, 30])
    with pytest.raises(ValueError, match="either temperature_c or temperatures_c"):
        calibrate_sensor(sensor, calibration, temperature_c=20, temperatures_c=[10, 20, 30])


@pytest.mark.parametrize(
    "measured,expected",
    [
        (np.ones((3, 3)), np.ones((3, 3))),
        (np.column_stack((np.arange(4), np.arange(4), np.zeros(4))), np.ones((4, 3))),
        (np.full((4, 3), np.nan), np.ones((4, 3))),
        (np.ones((4, 3)), np.ones((5, 3))),
    ],
)
def test_multi_pose_fit_rejects_underdetermined_or_invalid_data(measured, expected):
    with pytest.raises(ValueError):
        fit_calibration(measured, expected, reference="fixture")


def test_multi_pose_fit_rejects_full_rank_but_ill_conditioned_poses():
    measured = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1e-9]])
    expected = measured.copy()

    assert np.linalg.matrix_rank(np.column_stack((measured, np.ones(4)))) == 4
    with pytest.raises(ValueError, match="ill-conditioned"):
        fit_calibration(measured, expected, reference="ill-conditioned fixture")
