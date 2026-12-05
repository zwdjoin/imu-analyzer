"""Explicit sensor calibration and acceleration component derivation."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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


@dataclass(frozen=True, slots=True)
class CalibrationBundle:
    """Explicit calibration parameters loaded for one analysis workflow."""

    acceleration: Calibration | None
    angular_velocity: Calibration | None
    static_acceleration_reference: FloatArray | None
    source: str


def _calibration_from_mapping(value: Any, name: str) -> Calibration | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise TypeError(f"{name} calibration must be an object")
    try:
        return Calibration(
            value["bias"],
            value["transform"],
            value["reference"],
        )
    except KeyError as exc:
        raise ValueError(f"{name} calibration requires bias, transform, and reference") from exc


def load_calibration_bundle(path: str | Path) -> CalibrationBundle:
    """Load an explicit JSON calibration file; absent entries leave that sensor unchanged."""
    source_path = Path(path)
    try:
        value = json.loads(source_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid calibration JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise TypeError("calibration JSON must contain an object")
    allowed = {"acceleration", "angular_velocity", "static_acceleration_reference"}
    unknown = set(value) - allowed
    if unknown:
        raise ValueError(f"unknown calibration fields: {', '.join(sorted(unknown))}")
    static_reference = value.get("static_acceleration_reference")
    if static_reference is not None:
        static_reference = np.asarray(static_reference, dtype=np.float64)
        if static_reference.shape != (3,) or not np.isfinite(static_reference).all():
            raise ValueError("static_acceleration_reference must be a finite three-value vector")
        static_reference.setflags(write=False)
    acceleration = _calibration_from_mapping(value.get("acceleration"), "acceleration")
    angular_velocity = _calibration_from_mapping(value.get("angular_velocity"), "angular_velocity")
    if acceleration is None and angular_velocity is None and static_reference is None:
        raise ValueError("calibration JSON must configure at least one sensor or static reference")
    return CalibrationBundle(acceleration, angular_velocity, static_reference, str(source_path))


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
