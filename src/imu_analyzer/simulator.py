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
    STILL = "still"
    GENTLE_TAP = "gentle_tap"
    SPACED_TAPS = "spaced_taps"
    IRREGULAR_VIBRATION = "irregular_vibration"
    SLOW_MOTION_ROTATION = "slow_motion_rotation"
    MIXED_VIBRATION = "mixed_vibration"
    PERIODIC_VIBRATION = "periodic_vibration"
    TRANSIENT_IMPACT_LOW = "transient_impact_low"
    TRANSIENT_IMPACT_MEDIUM = "transient_impact_medium"
    TRANSIENT_IMPACT_HIGH = "transient_impact_high"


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
    acceleration_noise_std: float = 0.003,
    gyro_noise_std: float = 0.2,
    event_amplitude: float = 0.35,
    event_count: int = 3,
    frequency_hz: float = 8.0,
) -> ImuRecording:
    """Generate independent ACC/GYRO clocks without aligning samples."""
    for label, value in (("duration_s", duration_s), ("acceleration_rate_hz", acceleration_rate_hz), ("angular_rate_hz", angular_rate_hz)):
        if not np.isfinite(value) or value <= 0:
            raise ValueError(f"{label} must be finite and positive")
    if not isinstance(scenario, Scenario):
        scenario = Scenario(scenario)
    for label, value in (
        ("acceleration_noise_std", acceleration_noise_std),
        ("gyro_noise_std", gyro_noise_std),
        ("event_amplitude", event_amplitude),
        ("frequency_hz", frequency_hz),
    ):
        if not np.isfinite(value) or value < 0:
            raise ValueError(f"{label} must be finite and non-negative")
    if not isinstance(event_count, int) or isinstance(event_count, bool) or event_count < 1:
        raise ValueError("event_count must be a positive integer")
    frequency_used = scenario in {Scenario.PERIODIC_VIBRATION, Scenario.MIXED_VIBRATION} or (
        scenario is Scenario.SLOW_MOTION_ROTATION and frequency_hz < 0.2
    )
    if frequency_used and frequency_hz >= min(acceleration_rate_hz, angular_rate_hz) / 2:
        raise ValueError("frequency_hz must be below both sensor Nyquist frequencies")

    rng = np.random.default_rng(seed)
    acceleration_samples = int(np.floor(duration_s * acceleration_rate_hz))
    angular_velocity_samples = int(np.floor(duration_s * angular_rate_hz))
    if acceleration_samples == 0 or angular_velocity_samples == 0:
        raise ValueError("duration and sample rates must produce at least one sample per sensor")
    acc_t = np.arange(acceleration_samples, dtype=np.float64) / acceleration_rate_hz
    gyro_t = np.arange(angular_velocity_samples, dtype=np.float64) / angular_rate_hz
    acc = rng.normal(0.0, acceleration_noise_std, (acc_t.size, 3))
    gyro = rng.normal(0.0, gyro_noise_std, (gyro_t.size, 3))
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
    elif scenario is Scenario.GENTLE_TAP:
        acc[min(int(0.5 * acceleration_rate_hz), acc_t.size - 1), 0] += event_amplitude
    elif scenario is Scenario.SPACED_TAPS:
        for index in np.linspace(0.5, max(0.5, duration_s - 0.25), event_count):
            acc[min(int(index * acceleration_rate_hz), acc_t.size - 1), 0] += event_amplitude
    elif scenario is Scenario.IRREGULAR_VIBRATION:
        acc += rng.normal(0.0, event_amplitude, acc.shape)
    elif scenario is Scenario.SLOW_MOTION_ROTATION:
        gyro[:, 1] += 12.0 * np.sin(2 * np.pi * min(0.2, frequency_hz) * gyro_t)
    elif scenario in {Scenario.MIXED_VIBRATION, Scenario.PERIODIC_VIBRATION}:
        acc[:, 0] += event_amplitude * np.sin(2 * np.pi * frequency_hz * acc_t)
        gyro[:, 1] += 4.0 * np.sin(2 * np.pi * frequency_hz * gyro_t)
    elif scenario in {
        Scenario.TRANSIENT_IMPACT_LOW,
        Scenario.TRANSIENT_IMPACT_MEDIUM,
        Scenario.TRANSIENT_IMPACT_HIGH,
    }:
        multiplier = {
            Scenario.TRANSIENT_IMPACT_LOW: 0.5,
            Scenario.TRANSIENT_IMPACT_MEDIUM: 1.0,
            Scenario.TRANSIENT_IMPACT_HIGH: 2.0,
        }[scenario]
        acc[min(int(0.5 * acceleration_rate_hz), acc_t.size - 1), 0] += event_amplitude * multiplier

    return ImuRecording(
        acceleration=_sensor_axis(acc_t, acc, "m/s^2"),
        angular_velocity=_sensor_axis(gyro_t, gyro, "deg/s"),
        source=f"simulator:{scenario.value}",
        metadata=tuple(sorted({
            "seed": str(seed), "scenario": scenario.value,
            "duration_s": repr(float(duration_s)),
            "acceleration_rate_hz": repr(float(acceleration_rate_hz)),
            "angular_rate_hz": repr(float(angular_rate_hz)),
            "acceleration_noise_std": repr(float(acceleration_noise_std)),
            "gyro_noise_std": repr(float(gyro_noise_std)),
            "event_amplitude": repr(float(event_amplitude)),
            "event_count": str(event_count), "frequency_hz": repr(float(frequency_hz)),
        }.items())),
        source_kind="simulated",
        source_classification_basis="generated by the seeded IMU Analyzer simulator",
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
