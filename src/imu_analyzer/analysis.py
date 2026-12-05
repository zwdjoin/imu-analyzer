"""Basic sample statistics for the M1 workflow."""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
from scipy.signal import find_peaks

from .models import ImuRecording, SensorAxis


@dataclass(frozen=True, slots=True)
class ChannelStatistics:
    peak: float
    rms: float
    sample_count: int
    duration_s: float
    unit: str
    component: str = "raw"

    def to_dict(self) -> dict[str, float | int | str]:
        return asdict(self)


def calculate_statistics(
    sensor: SensorAxis,
    start_s: float | None = None,
    end_s: float | None = None,
) -> dict[str, ChannelStatistics]:
    """Compute raw Peak=max(abs(x)) and RMS on inclusive time bounds."""
    start = float(sensor.timestamps_s[0] if start_s is None else start_s)
    end = float(sensor.timestamps_s[-1] if end_s is None else end_s)
    if not np.isfinite([start, end]).all() or start > end:
        raise ValueError("selection start and end must be finite and ordered")
    if start < sensor.timestamps_s[0] or end > sensor.timestamps_s[-1]:
        raise ValueError("selection is outside the sensor time range")
    selected = (sensor.timestamps_s >= start) & (sensor.timestamps_s <= end)
    if not selected.any():
        raise ValueError("selection contains no samples")
    timestamps = sensor.timestamps_s[selected]
    duration = float(timestamps[-1] - timestamps[0])
    result: dict[str, ChannelStatistics] = {}
    for name in ("x", "y", "z"):
        values = getattr(sensor, name)[selected]
        result[name] = ChannelStatistics(
            peak=float(np.max(np.abs(values))),
            rms=float(np.sqrt(np.mean(np.square(values, dtype=np.float64)))),
            sample_count=int(values.size),
            duration_s=duration,
            unit=sensor.unit,
        )
    return result


@dataclass(frozen=True, slots=True)
class AxisTimeFeatures:
    peak: float
    rms: float
    crest_factor: float | None
    pearson_kurtosis: float | None
    jerk_peak: float
    jerk_rms: float
    jerk_unit: str
    peak_count: int
    duration_s: float
    decay_time_s: float | None
    unit: str


@dataclass(frozen=True, slots=True)
class SensorTimeDomainFeatures:
    channels: dict[str, AxisTimeFeatures]
    vector_magnitude: AxisTimeFeatures
    axis_energy_ratio: dict[str, float] | None


@dataclass(frozen=True, slots=True)
class RecordingTimeDomainFeatures:
    acceleration: SensorTimeDomainFeatures
    acceleration_component: str
    angular_velocity: SensorTimeDomainFeatures
    net_orientation_change_deg: float | None
    orientation_status: str


def _decay_time(values: np.ndarray, timestamps: np.ndarray) -> float | None:
    magnitude = np.abs(values)
    peak_index = int(np.argmax(magnitude))
    peak = float(magnitude[peak_index])
    if peak == 0 or peak_index == len(values) - 1:
        return None
    below_threshold = magnitude[peak_index + 1 :] <= 0.1 * peak
    suffix_stays_below = np.logical_and.accumulate(below_threshold[::-1])[::-1]
    settled = np.flatnonzero(suffix_stays_below)
    if settled.size == 0:
        return None
    settled_index = peak_index + 1 + int(settled[0])
    return float(timestamps[settled_index] - timestamps[peak_index])


def _axis_features(
    values: np.ndarray,
    timestamps: np.ndarray,
    unit: str,
    *,
    minimum_peak_prominence: float,
) -> AxisTimeFeatures:
    centered = values - np.mean(values)
    variance = float(np.mean(centered * centered))
    peak = float(np.max(np.abs(values)))
    rms = float(np.sqrt(np.mean(values * values)))
    jerk = np.gradient(values, timestamps, edge_order=2)
    peak_indices, _ = find_peaks(np.abs(values), prominence=minimum_peak_prominence)
    return AxisTimeFeatures(
        peak=peak,
        rms=rms,
        crest_factor=peak / rms if rms else None,
        pearson_kurtosis=(float(np.mean(centered**4) / variance**2) if variance else None),
        jerk_peak=float(np.max(np.abs(jerk))),
        jerk_rms=float(np.sqrt(np.mean(jerk * jerk))),
        jerk_unit=_jerk_unit(unit),
        peak_count=int(peak_indices.size),
        duration_s=float(timestamps[-1] - timestamps[0]),
        decay_time_s=_decay_time(values, timestamps),
        unit=unit,
    )


def _jerk_unit(unit: str) -> str:
    normalized = unit.strip().lower().replace("²", "^2")
    known_units = {
        "m/s^2": "m/s^3",
        "m/s2": "m/s^3",
        "g": "g/s",
        "deg/s": "deg/s^2",
        "rad/s": "rad/s^2",
    }
    return known_units.get(normalized, f"{unit}/s")


def _selected_axis(
    sensor: SensorAxis,
    start_s: float | None,
    end_s: float | None,
) -> SensorAxis:
    start = float(sensor.timestamps_s[0] if start_s is None else start_s)
    end = float(sensor.timestamps_s[-1] if end_s is None else end_s)
    if not np.isfinite([start, end]).all() or start > end:
        raise ValueError("selection start and end must be finite and ordered")
    if start < sensor.timestamps_s[0] or end > sensor.timestamps_s[-1]:
        raise ValueError("selection is outside the sensor time range")
    selected = (sensor.timestamps_s >= start) & (sensor.timestamps_s <= end)
    if int(np.count_nonzero(selected)) < 3:
        raise ValueError("at least three samples are required for time-domain features")
    return SensorAxis(
        sensor.timestamps_s[selected],
        sensor.x[selected],
        sensor.y[selected],
        sensor.z[selected],
        sensor.unit,
    )


def calculate_sensor_time_domain_features(
    sensor: SensorAxis,
    start_s: float | None = None,
    end_s: float | None = None,
    *,
    minimum_peak_prominence: float = 0.0,
) -> SensorTimeDomainFeatures:
    """Calculate descriptive multi-axis time features on actual selected timestamps."""
    if not np.isfinite(minimum_peak_prominence) or minimum_peak_prominence < 0:
        raise ValueError("minimum_peak_prominence must be finite and non-negative")
    selected = _selected_axis(sensor, start_s, end_s)
    times = selected.timestamps_s
    channels = {name: getattr(selected, name) for name in ("x", "y", "z")}
    features = {
        name: _axis_features(values, times, selected.unit, minimum_peak_prominence=minimum_peak_prominence)
        for name, values in channels.items()
    }
    magnitude = np.sqrt(sum(values * values for values in channels.values()))
    energy = {name: float(np.trapezoid(values * values, x=times)) for name, values in channels.items()}
    total_energy = sum(energy.values())
    energy_ratio = (
        {name: value / total_energy for name, value in energy.items()}
        if total_energy > 0
        else None
    )
    return SensorTimeDomainFeatures(
        channels=features,
        vector_magnitude=_axis_features(
            magnitude, times, selected.unit, minimum_peak_prominence=minimum_peak_prominence
        ),
        axis_energy_ratio=energy_ratio,
    )


def _integrated_orientation_change(gyro: SensorAxis) -> tuple[float | None, str]:
    unit = gyro.unit.strip().lower()
    if unit not in {"deg/s", "rad/s"}:
        return None, "unsupported_angular_velocity_unit"
    scale = np.pi / 180.0 if unit == "deg/s" else 1.0
    rates = np.column_stack((gyro.x, gyro.y, gyro.z)) * scale
    quaternion = np.array([1.0, 0.0, 0.0, 0.0])
    for index, interval in enumerate(np.diff(gyro.timestamps_s)):
        rate = (rates[index] + rates[index + 1]) * 0.5
        angle = float(np.linalg.norm(rate) * interval)
        if angle == 0:
            continue
        delta = np.r_[np.cos(angle / 2), rate / np.linalg.norm(rate) * np.sin(angle / 2)]
        w, x, y, z = quaternion
        dw, dx, dy, dz = delta
        quaternion = np.array(
            [
                w * dw - x * dx - y * dy - z * dz,
                w * dx + x * dw + y * dz - z * dy,
                w * dy - x * dz + y * dw + z * dx,
                w * dz + x * dy - y * dx + z * dw,
            ]
        )
        quaternion /= np.linalg.norm(quaternion)
    scalar = float(np.clip(abs(quaternion[0]), 0.0, 1.0))
    return float(np.degrees(2.0 * np.arccos(scalar))), "integrated_relative_rotation"


def calculate_recording_time_domain_features(
    recording: ImuRecording,
    start_s: float | None = None,
    end_s: float | None = None,
    *,
    minimum_peak_prominence: float = 0.0,
    dynamic_acceleration: SensorAxis | None = None,
) -> RecordingTimeDomainFeatures:
    """Calculate ACC/GYRO features independently, respecting their separate clocks."""
    acceleration_source = recording.acceleration
    component = "recording_acceleration"
    if dynamic_acceleration is not None:
        if not np.array_equal(
            dynamic_acceleration.timestamps_s, recording.acceleration.timestamps_s
        ):
            raise ValueError("dynamic acceleration timestamps must match recording acceleration")
        acceleration_source = dynamic_acceleration
        component = "explicit_dynamic"
    acceleration = _selected_axis(acceleration_source, start_s, end_s)
    angular_velocity = _selected_axis(recording.angular_velocity, start_s, end_s)
    orientation, status = _integrated_orientation_change(angular_velocity)
    return RecordingTimeDomainFeatures(
        acceleration=calculate_sensor_time_domain_features(
            acceleration, minimum_peak_prominence=minimum_peak_prominence
        ),
        acceleration_component=component,
        angular_velocity=calculate_sensor_time_domain_features(
            angular_velocity, minimum_peak_prominence=minimum_peak_prominence
        ),
        net_orientation_change_deg=orientation,
        orientation_status=status,
    )
