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
    output_unit: str | None = None
    input_unit: str | None = None
    temperature_coefficient: FloatArray | None = None
    reference_temperature_c: float | None = None

    def __post_init__(self) -> None:
        bias = np.array(self.bias, dtype=np.float64, copy=True)
        transform = np.array(self.transform, dtype=np.float64, copy=True)
        if bias.shape != (3,) or not np.isfinite(bias).all():
            raise ValueError("bias must contain three finite values")
        if transform.shape != (3, 3) or not np.isfinite(transform).all():
            raise ValueError("transform must be a finite 3x3 matrix")
        singular_values = np.linalg.svd(transform, compute_uv=False)
        if singular_values[-1] <= singular_values[0] * 1e-12:
            raise ValueError("transform must be invertible and not numerically singular")
        if not isinstance(self.reference, str) or not self.reference.strip():
            raise ValueError("calibration reference must not be empty")
        for name, unit in (("output_unit", self.output_unit), ("input_unit", self.input_unit)):
            if unit is not None and (not isinstance(unit, str) or not unit.strip()):
                raise ValueError(f"{name} must be a non-empty string when supplied")
        coefficient = self.temperature_coefficient
        reference_temperature = self.reference_temperature_c
        if (coefficient is None) != (reference_temperature is None):
            raise ValueError("temperature_coefficient and reference_temperature_c must be provided together")
        if coefficient is not None:
            coefficient = np.array(coefficient, dtype=np.float64, copy=True)
            if coefficient.shape != (3,) or not np.isfinite(coefficient).all():
                raise ValueError("temperature_coefficient must contain three finite values")
            try:
                reference_temperature = float(reference_temperature)
            except (TypeError, ValueError) as exc:
                raise ValueError("reference_temperature_c must be finite") from exc
            if not np.isfinite(reference_temperature):
                raise ValueError("reference_temperature_c must be finite")
            coefficient.setflags(write=False)
        bias.setflags(write=False)
        transform.setflags(write=False)
        object.__setattr__(self, "bias", bias)
        object.__setattr__(self, "transform", transform)
        object.__setattr__(self, "temperature_coefficient", coefficient)
        if reference_temperature is not None:
            object.__setattr__(self, "reference_temperature_c", reference_temperature)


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
    fit_diagnostics: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class CalibrationFitResult:
    """Affine fit and residual evidence from known sensor pose vectors."""

    calibration: Calibration
    residuals: FloatArray
    residual_rms: float
    maximum_residual: float
    condition_number: float
    pose_count: int

    def __post_init__(self) -> None:
        residuals = np.array(self.residuals, dtype=np.float64, copy=True)
        if residuals.shape != (self.pose_count, 3) or not np.isfinite(residuals).all():
            raise ValueError("fit residuals must be a finite pose_count by 3 matrix")
        residuals.setflags(write=False)
        object.__setattr__(self, "residuals", residuals)


def fit_calibration(
    measured_means: npt.ArrayLike,
    expected_vectors: npt.ArrayLike,
    *,
    reference: str,
    input_unit: str | None = None,
    output_unit: str | None = None,
    temperatures_c: npt.ArrayLike | None = None,
    reference_temperature_c: float | None = None,
) -> CalibrationFitResult:
    """Fit bias and a 3x3 affine transform to at least four known 3-D poses.

    The design matrix must span all three input axes plus an intercept. This
    rejects coplanar/duplicate poses that cannot determine a complete transform.
    When per-pose temperatures are supplied, a linear sensor-input bias
    coefficient is fitted around the explicit reference temperature. The caller
    supplies all pose vectors, temperatures, units and reference semantics.
    """
    measured = np.asarray(measured_means, dtype=np.float64)
    expected = np.asarray(expected_vectors, dtype=np.float64)
    if not isinstance(reference, str) or not reference.strip():
        raise ValueError("calibration reference must be a non-empty string")
    if measured.ndim != 2 or measured.shape[1:] != (3,) or measured.shape[0] < 4:
        raise ValueError("measured_means must contain at least four three-axis pose means")
    if expected.shape != measured.shape:
        raise ValueError("expected_vectors must match measured_means shape")
    if not np.isfinite(measured).all() or not np.isfinite(expected).all():
        raise ValueError("pose means and expected vectors must be finite")

    thermal = temperatures_c is not None or reference_temperature_c is not None
    if thermal:
        if temperatures_c is None or reference_temperature_c is None:
            raise ValueError("temperatures_c and reference_temperature_c must be provided together")
        temperatures = np.asarray(temperatures_c, dtype=np.float64)
        if temperatures.shape != (measured.shape[0],) or not np.isfinite(temperatures).all():
            raise ValueError("temperatures_c must contain one finite temperature per pose")
        try:
            reference_temperature_c = float(reference_temperature_c)
        except (TypeError, ValueError) as exc:
            raise ValueError("reference_temperature_c must be finite") from exc
        if not np.isfinite(reference_temperature_c):
            raise ValueError("reference_temperature_c must be finite")
        temperature_delta = temperatures - reference_temperature_c
        design = np.column_stack((measured, temperature_delta, np.ones(measured.shape[0])))
        required_rank = 5
        if measured.shape[0] < required_rank:
            raise ValueError("temperature fit requires at least five pose/temperature samples")
    else:
        temperature_delta = None
        design = np.column_stack((measured, np.ones(measured.shape[0], dtype=np.float64)))
        required_rank = 4
    condition_number = float(np.linalg.cond(design))
    if np.linalg.matrix_rank(design) < required_rank:
        if thermal:
            raise ValueError("pose and temperature inputs must identify three axes, temperature drift, and an intercept")
        raise ValueError("pose vectors must span three axes and an intercept; collect non-coplanar poses")
    if not np.isfinite(condition_number) or condition_number > 1e8:
        raise ValueError("pose design matrix is ill-conditioned; collect better distributed poses")
    coefficients, _, _, _ = np.linalg.lstsq(design, expected, rcond=None)
    transform_transpose = coefficients[:3, :]
    intercept = coefficients[-1, :]
    try:
        bias = np.linalg.solve(transform_transpose.T, -intercept)
        temperature_coefficient = (
            np.linalg.solve(transform_transpose.T, -coefficients[3, :]) if thermal else None
        )
    except np.linalg.LinAlgError as exc:
        raise ValueError("pose fit did not produce an invertible transform") from exc
    calibration = Calibration(
        bias,
        transform_transpose.T,
        reference,
        output_unit=output_unit,
        input_unit=input_unit,
        temperature_coefficient=temperature_coefficient,
        reference_temperature_c=reference_temperature_c if thermal else None,
    )
    adjusted = measured - calibration.bias
    if thermal and temperature_delta is not None:
        adjusted = adjusted - temperature_delta[:, None] * calibration.temperature_coefficient
    residuals = adjusted @ calibration.transform.T - expected
    return CalibrationFitResult(
        calibration=calibration,
        residuals=residuals,
        residual_rms=float(np.sqrt(np.mean(residuals * residuals))),
        maximum_residual=float(np.max(np.linalg.norm(residuals, axis=1))),
        condition_number=condition_number,
        pose_count=measured.shape[0],
    )


def _calibration_from_mapping(value: Any, name: str) -> Calibration | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise TypeError(f"{name} calibration must be an object")
    unknown = set(value) - {
        "bias", "transform", "reference", "unit", "input_unit",
        "temperature_coefficient", "reference_temperature_c",
    }
    if unknown:
        raise ValueError(f"unknown {name} calibration fields: {', '.join(sorted(unknown))}")
    try:
        return Calibration(
            value["bias"],
            value["transform"],
            value["reference"],
            output_unit=value.get("unit"),
            input_unit=value.get("input_unit"),
            temperature_coefficient=value.get("temperature_coefficient"),
            reference_temperature_c=value.get("reference_temperature_c"),
        )
    except KeyError as exc:
        raise ValueError(f"{name} calibration requires bias, transform, and reference") from exc


def _fit_diagnostics_from_mapping(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise TypeError("fit_diagnostics must be an object")
    fields = {
        "method",
        "sensor",
        "input_unit",
        "unit",
        "reference",
        "pose_count",
        "residual_rms",
        "maximum_residual",
        "condition_number",
        "residual_vectors",
    }
    thermal_fields = {"temperature_coefficient", "reference_temperature_c"}
    if set(value) not in (fields, fields | thermal_fields):
        raise ValueError("fit_diagnostics fields do not match the supported calibration fit format")
    thermal = thermal_fields.issubset(value)
    expected_method = (
        "affine_least_squares_known_pose_vectors_thermal_v1"
        if thermal
        else "affine_least_squares_known_pose_vectors_v1"
    )
    if value["method"] != expected_method:
        raise ValueError("unsupported calibration fit method")
    if value["sensor"] not in {"acceleration", "angular_velocity"}:
        raise ValueError("fit_diagnostics sensor is invalid")
    if not all(
        isinstance(value[key], str) and value[key].strip()
        for key in ("input_unit", "unit", "reference")
    ):
        raise ValueError("fit_diagnostics input_unit, unit, and reference must be non-empty strings")
    count = value["pose_count"]
    minimum_pose_count = 5 if thermal else 4
    if type(count) is not int or count < minimum_pose_count:
        raise ValueError(
            f"fit_diagnostics pose_count must be an integer of at least {minimum_pose_count}"
        )
    scalars = np.asarray(
        [value["residual_rms"], value["maximum_residual"], value["condition_number"]],
        dtype=np.float64,
    )
    if not np.isfinite(scalars).all() or np.any(scalars < 0) or scalars[2] < 1:
        raise ValueError("fit_diagnostics values must be finite and non-negative with condition_number >= 1")
    residuals = np.asarray(value["residual_vectors"], dtype=np.float64)
    if residuals.shape != (count, 3) or not np.isfinite(residuals).all():
        raise ValueError("fit_diagnostics residual_vectors must be a finite pose_count by 3 matrix")
    calculated_rms = float(np.sqrt(np.mean(residuals * residuals)))
    calculated_maximum = float(np.max(np.linalg.norm(residuals, axis=1)))
    if not np.isclose(scalars[0], calculated_rms, rtol=1e-7, atol=1e-12):
        raise ValueError("fit_diagnostics residual_rms disagrees with residual_vectors")
    if not np.isclose(scalars[1], calculated_maximum, rtol=1e-7, atol=1e-12):
        raise ValueError("fit_diagnostics maximum_residual disagrees with residual_vectors")
    if thermal:
        thermal_coefficient = np.asarray(value["temperature_coefficient"], dtype=np.float64)
        reference_temperature = np.asarray([value["reference_temperature_c"]], dtype=np.float64)
        if (
            thermal_coefficient.shape != (3,)
            or not np.isfinite(thermal_coefficient).all()
            or not np.isfinite(reference_temperature).all()
        ):
            raise ValueError("fit_diagnostics thermal calibration values must be finite")
    return {
        **value,
        "residual_rms": float(scalars[0]),
        "maximum_residual": float(scalars[1]),
        "condition_number": float(scalars[2]),
        "residual_vectors": residuals.tolist(),
        **(
            {
                "temperature_coefficient": thermal_coefficient.tolist(),
                "reference_temperature_c": float(reference_temperature[0]),
            }
            if thermal
            else {}
        ),
    }


def load_calibration_bundle(path: str | Path) -> CalibrationBundle:
    """Load an explicit JSON calibration file; absent entries leave that sensor unchanged."""
    source_path = Path(path)
    try:
        value = json.loads(source_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid calibration JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise TypeError("calibration JSON must contain an object")
    allowed = {"acceleration", "angular_velocity", "static_acceleration_reference", "fit_diagnostics"}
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
    diagnostics = _fit_diagnostics_from_mapping(value.get("fit_diagnostics"))
    if diagnostics is not None:
        fitted_sensor = diagnostics["sensor"]
        calibration = acceleration if fitted_sensor == "acceleration" else angular_velocity
        if calibration is None:
            raise ValueError("fit_diagnostics sensor does not have a matching calibration entry")
        if diagnostics["reference"] != calibration.reference:
            raise ValueError("fit_diagnostics reference disagrees with the calibration entry")
        if diagnostics["input_unit"] != calibration.input_unit:
            raise ValueError("fit_diagnostics input_unit disagrees with the calibration entry")
        if diagnostics["unit"] != calibration.output_unit:
            raise ValueError("fit_diagnostics unit disagrees with the calibration entry")
        if "temperature_coefficient" in diagnostics:
            if calibration.temperature_coefficient is None or not np.array_equal(
                diagnostics["temperature_coefficient"], calibration.temperature_coefficient
            ):
                raise ValueError("fit_diagnostics temperature_coefficient disagrees with the calibration entry")
            if diagnostics["reference_temperature_c"] != calibration.reference_temperature_c:
                raise ValueError("fit_diagnostics reference_temperature_c disagrees with the calibration entry")
        elif calibration.temperature_coefficient is not None:
            raise ValueError("fit_diagnostics omits the calibration temperature model")
    return CalibrationBundle(
        acceleration,
        angular_velocity,
        static_reference,
        str(source_path),
        diagnostics,
    )


def calibrate_sensor(
    sensor: SensorAxis,
    calibration: Calibration,
    *,
    temperature_c: float | None = None,
    temperatures_c: npt.ArrayLike | None = None,
) -> SensorAxis:
    """Subtract explicit bias and transform all samples without mutating the source."""
    if calibration.input_unit is not None and sensor.unit != calibration.input_unit:
        raise ValueError(
            f"calibration expects {calibration.input_unit} input, sensor has {sensor.unit}"
        )
    if temperature_c is not None and temperatures_c is not None:
        raise ValueError("provide either temperature_c or temperatures_c, not both")
    if calibration.temperature_coefficient is not None:
        if temperature_c is None and temperatures_c is None:
            raise ValueError("calibration requires an explicit finite temperature_c or temperatures_c series")
        if temperatures_c is not None:
            temperature_values = np.asarray(temperatures_c, dtype=np.float64)
            if temperature_values.shape != sensor.timestamps_s.shape or not np.isfinite(temperature_values).all():
                raise ValueError("temperatures_c must contain one finite value per sensor sample")
            temperature_delta = temperature_values - float(calibration.reference_temperature_c)
        else:
            try:
                temperature_value = float(temperature_c)
            except (TypeError, ValueError) as exc:
                raise ValueError("calibration requires an explicit finite temperature_c") from exc
            if not np.isfinite(temperature_value):
                raise ValueError("calibration requires an explicit finite temperature_c")
            temperature_delta = temperature_value - float(calibration.reference_temperature_c)
    elif temperature_c is not None or temperatures_c is not None:
        if temperatures_c is not None:
            temperature_values = np.asarray(temperatures_c, dtype=np.float64)
            if temperature_values.shape != sensor.timestamps_s.shape or not np.isfinite(temperature_values).all():
                raise ValueError("temperatures_c must contain one finite value per sensor sample")
            raise ValueError("calibration has no temperature compensation model")
        try:
            temperature_value = float(temperature_c)
        except (TypeError, ValueError) as exc:
            raise ValueError("temperature_c must be finite") from exc
        if not np.isfinite(temperature_value):
            raise ValueError("temperature_c must be finite")
        raise ValueError("calibration has no temperature compensation model")
    else:
        temperature_delta = 0.0
    values = np.column_stack((sensor.x, sensor.y, sensor.z))
    coefficient = (
        calibration.temperature_coefficient
        if calibration.temperature_coefficient is not None
        else 0.0
    )
    if isinstance(temperature_delta, np.ndarray):
        temperature_delta = temperature_delta[:, None]
    corrected = values - calibration.bias - temperature_delta * coefficient
    calibrated = corrected @ calibration.transform.T
    return SensorAxis(
        sensor.timestamps_s,
        calibrated[:, 0],
        calibrated[:, 1],
        calibrated[:, 2],
        calibration.output_unit or sensor.unit,
    )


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
