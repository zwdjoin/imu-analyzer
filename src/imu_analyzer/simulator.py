"""Seeded six-axis data generation for repeatable M1 scenarios."""
from __future__ import annotations

from enum import StrEnum
from pathlib import Path

import numpy as np

from .csv_io import save_csv
from .models import ImuRecording, SensorAxis


class Scenario(StrEnum):
    BACKGROUND = "background"
    LIGHT_VIBRATION = "light_vibration"
    IMPACT = "impact"
    PERIODIC = "periodic"
    RANDOM_VIBRATION = "random_vibration"
    LOW_FREQUENCY = "low_frequency"


def _sensor_axis(
    timestamps: np.ndarray,
    values: np.ndarray,
    unit: str,
) -> SensorAxis:
    return SensorAxis(timestamps, values[:, 0], values[:, 1], values[:, 2], unit)


def simulate_recording(
    *,
    seed: int = 0,
    duration_s: float = 2.0,
    acceleration_rate_hz: float = 100.0,
    angular_rate_hz: float = 80.0,
    scenario: Scenario = Scenario.BACKGROUND,
) -> ImuRecording:
    """Generate independent ACC/GYRO clocks without aligning samples."""
    for label, value in (("duration_s", duration_s), ("acceleration_rate_hz", acceleration_rate_hz), ("angular_rate_hz", angular_rate_hz)):
        if not np.isfinite(value) or value <= 0:
            raise ValueError(f"{label} must be finite and positive")
    if not isinstance(scenario, Scenario):
        scenario = Scenario(scenario)

    rng = np.random.default_rng(seed)
    acceleration_samples = int(np.floor(duration_s * acceleration_rate_hz))
    angular_velocity_samples = int(np.floor(duration_s * angular_rate_hz))
    if acceleration_samples == 0 or angular_velocity_samples == 0:
        raise ValueError("duration and sample rates must produce at least one sample per sensor")
    acc_t = np.arange(acceleration_samples, dtype=np.float64) / acceleration_rate_hz
    gyro_t = np.arange(angular_velocity_samples, dtype=np.float64) / angular_rate_hz
    acc = rng.normal(0.0, 0.003, (acc_t.size, 3))
    gyro = rng.normal(0.0, 0.2, (gyro_t.size, 3))
    acc[:, 2] += 9.80665

    if scenario is Scenario.LIGHT_VIBRATION:
        acc[:, 0] += 0.02 * np.sin(2 * np.pi * 12 * acc_t)
    elif scenario is Scenario.IMPACT:
        index = min(int(0.5 * acceleration_rate_hz), acc_t.size - 1)
        acc[index, 0] += 1.5
    elif scenario is Scenario.PERIODIC:
        acc[:, 0] += 0.15 * np.sin(2 * np.pi * 5 * acc_t)
        gyro[:, 1] += 4.0 * np.sin(2 * np.pi * 5 * gyro_t)
    elif scenario is Scenario.RANDOM_VIBRATION:
        acc += rng.normal(0.0, 0.08, acc.shape)
    elif scenario is Scenario.LOW_FREQUENCY:
        acc[:, 1] += 0.12 * np.sin(2 * np.pi * 0.7 * acc_t)

    return ImuRecording(
        acceleration=_sensor_axis(acc_t, acc, "m/s^2"),
        angular_velocity=_sensor_axis(gyro_t, gyro, "deg/s"),
        source=f"simulator:{scenario.value}",
        metadata=(("seed", str(seed)), ("scenario", scenario.value)),
    )


def simulate_csv(
    destination: str | Path,
    *,
    seed: int = 0,
    duration_s: float = 2.0,
    acceleration_rate_hz: float = 100.0,
    angular_rate_hz: float = 80.0,
    scenario: Scenario = Scenario.BACKGROUND,
) -> dict[str, int]:
    """Generate one recording and stream its unequal clocks directly to CSV."""
    recording = simulate_recording(
        seed=seed,
        duration_s=duration_s,
        acceleration_rate_hz=acceleration_rate_hz,
        angular_rate_hz=angular_rate_hz,
        scenario=scenario,
    )
    save_csv(destination, recording)
    return {
        "acceleration": recording.acceleration.sample_count,
        "angular_velocity": recording.angular_velocity.sample_count,
    }
