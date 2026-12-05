import numpy as np
import pytest

from imu_analyzer.calibration import Calibration, process_acceleration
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
