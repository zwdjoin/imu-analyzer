"""Explicit sensor calibration and acceleration component derivation."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from .models import FloatArray, SensorAxis


@dataclass(frozen=True, slots=True)
class Calibration:
    """Bias and sensor-to-analysis-frame transform learned or supplied explicitly."""

    bias: FloatArray
    transform: FloatArray
    reference: str

    def __post_init__(self) -> None:
        bias = np.array(self.bias, dtype=np.float64, copy=True)
        transform = np.array(self.transform, dtype=np.float64, copy=True)
        if bias.shape != (3,) or not np.isfinite(bias).all():
            raise ValueError("bias must contain three finite values")
        if transform.shape != (3, 3) or not np.isfinite(transform).all():
            raise ValueError("transform must be a finite 3x3 matrix")
        if abs(float(np.linalg.det(transform))) < 1e-12:
            raise ValueError("transform must be invertible")
        if not self.reference.strip():
            raise ValueError("calibration reference must not be empty")
        bias.setflags(write=False)
        transform.setflags(write=False)
        object.__setattr__(self, "bias", bias)
        object.__setattr__(self, "transform", transform)


@dataclass(frozen=True, slots=True)
class AccelerationComponents:
    """Bias corrected, transformed acceleration and optional dynamic component."""

    calibrated: SensorAxis
    dynamic: SensorAxis | None
    calibration_reference: str
    static_reference: str | None


def calibrate_sensor(sensor: SensorAxis, calibration: Calibration) -> SensorAxis:
    """Subtract explicit bias and transform all samples without mutating the source."""
    values = np.column_stack((sensor.x, sensor.y, sensor.z))
    calibrated = (values - calibration.bias) @ calibration.transform.T
    return SensorAxis(sensor.timestamps_s, calibrated[:, 0], calibrated[:, 1], calibrated[:, 2], sensor.unit)


def separate_dynamic_component(
    calibrated: SensorAxis,
    *,
    static_reference: npt.ArrayLike | None = None,
) -> AccelerationComponents:
    """Subtract a caller-defined static reference; never infer gravity automatically.

    A reference supplied as one three-vector is constant across the recording. A
    SensorAxis reference must have timestamps exactly matching calibrated data.
    """
    if static_reference is None:
        return AccelerationComponents(calibrated, None, "caller supplied", None)

    if isinstance(static_reference, SensorAxis):
        if not np.array_equal(calibrated.timestamps_s, static_reference.timestamps_s):
            raise ValueError("static reference timestamps must exactly match calibrated samples")
        reference_values = np.column_stack(
            (static_reference.x, static_reference.y, static_reference.z)
        )
        reference_label = "sample-aligned SensorAxis"
    else:
        vector = np.asarray(static_reference, dtype=np.float64)
        if vector.shape != (3,) or not np.isfinite(vector).all():
            raise ValueError("static_reference must be a finite 3-vector or aligned SensorAxis")
        reference_values = np.broadcast_to(vector, (calibrated.sample_count, 3))
        reference_label = "explicit 3-vector"

    values = np.column_stack((calibrated.x, calibrated.y, calibrated.z)) - reference_values
    dynamic = SensorAxis(
        calibrated.timestamps_s,
        values[:, 0],
        values[:, 1],
        values[:, 2],
        calibrated.unit,
    )
    return AccelerationComponents(calibrated, dynamic, "caller supplied", reference_label)


def process_acceleration(
    sensor: SensorAxis,
    calibration: Calibration,
    *,
    static_reference: npt.ArrayLike | None = None,
) -> AccelerationComponents:
    """Apply calibration, then optionally subtract a declared static component."""
    calibrated = calibrate_sensor(sensor, calibration)
    result = separate_dynamic_component(calibrated, static_reference=static_reference)
    return AccelerationComponents(
        calibrated=result.calibrated,
        dynamic=result.dynamic,
        calibration_reference=calibration.reference,
        static_reference=result.static_reference,
    )
