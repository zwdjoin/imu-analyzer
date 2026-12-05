"""Configurable digital filters for uniformly sampled sensor axes."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np

from .models import SensorAxis
from .sampling import diagnose_sampling

FilterKind = Literal["lowpass", "highpass", "bandpass"]


@dataclass(frozen=True, slots=True)
class FilterConfig:
    kind: FilterKind
    sample_rate_hz: float
    cutoff_hz: float | tuple[float, float]
    order: int = 4
    uniform_tolerance: float = 0.01

    def __post_init__(self) -> None:
        if self.kind not in ("lowpass", "highpass", "bandpass"):
            raise ValueError("kind must be lowpass, highpass, or bandpass")
        if not np.isfinite(self.sample_rate_hz) or self.sample_rate_hz <= 0:
            raise ValueError("sample_rate_hz must be finite and positive")
        if not isinstance(self.order, int) or self.order < 1 or self.order > 12:
            raise ValueError("order must be an integer from 1 through 12")
        cutoffs = self.cutoff_hz if isinstance(self.cutoff_hz, tuple) else (self.cutoff_hz,)
        if self.kind == "bandpass" and len(cutoffs) != 2:
            raise ValueError("bandpass requires a (low, high) cutoff tuple")
        if self.kind != "bandpass" and len(cutoffs) != 1:
            raise ValueError("lowpass/highpass requires one cutoff")
        if any(not np.isfinite(value) or value <= 0 or value >= self.sample_rate_hz / 2 for value in cutoffs):
            raise ValueError("cutoff frequencies must lie strictly between zero and Nyquist")
        if len(cutoffs) == 2 and cutoffs[0] >= cutoffs[1]:
            raise ValueError("bandpass low cutoff must be below high cutoff")
        if not np.isfinite(self.uniform_tolerance) or self.uniform_tolerance < 0:
            raise ValueError("uniform_tolerance must be finite and non-negative")


@dataclass(frozen=True, slots=True)
class FilteredSensor:
    sensor: SensorAxis
    config: FilterConfig
    phase: str
    # Conservative zero-state startup settling estimate: dominant-pole
    # envelope falls below 0.1%, summed across SOS sections and clipped to N.
    edge_samples_affected: int


def _filter_channel(values: np.ndarray, config: FilterConfig) -> tuple[np.ndarray, int]:
    frequencies = (
        config.cutoff_hz
        if isinstance(config.cutoff_hz, tuple)
        else (float(config.cutoff_hz),)
    )
    sections: list[tuple[float, ...]] = []
    cutoff = frequencies if config.kind == "bandpass" else frequencies[0]
    from scipy.signal import butter

    sos = butter(
        config.order,
        cutoff,
        btype=config.kind,
        fs=config.sample_rate_hz,
        output="sos",
    )
    sections.extend(tuple(float(coefficient) for coefficient in row) for row in sos)

    output = np.asarray(values, dtype=np.float64).copy()
    settling_samples = 0
    for b0, b1, b2, a0, a1, a2 in sections:
        state1 = 0.0
        state2 = 0.0
        filtered = np.empty_like(output)
        for index, sample in enumerate(output):
            value = (b0 * sample + state1) / a0
            state1 = (b1 * sample - a1 * value + state2) / a0
            state2 = (b2 * sample - a2 * value) / a0
            filtered[index] = value
        output = filtered
        poles = np.roots((a0, a1, a2))
        dominant_radius = float(np.max(np.abs(poles)))
        if not np.isfinite(dominant_radius) or dominant_radius >= 1:
            raise ValueError("filter configuration produces unstable poles")
        if dominant_radius > 0:
            settling_samples += int(np.ceil(np.log(1e-3) / np.log(dominant_radius)))
    return output, min(len(output), settling_samples)


def apply_filter(sensor: SensorAxis, config: FilterConfig) -> FilteredSensor:
    """Return a causal, single-pass IIR filtered axis; raw input is unchanged."""
    if sensor.sample_count < 4:
        raise ValueError("at least four samples are required for digital filtering")
    diagnostics = diagnose_sampling(sensor, uniform_tolerance=config.uniform_tolerance)
    if not diagnostics.is_uniform:
        raise ValueError("filtering requires a uniform time axis; explicitly resample first")
    if not np.isclose(diagnostics.nominal_rate_hz, config.sample_rate_hz, rtol=0.01, atol=0):
        raise ValueError("configured sample rate does not match the sensor time axis")

    channels = [_filter_channel(getattr(sensor, name), config) for name in ("x", "y", "z")]
    output = SensorAxis(
        sensor.timestamps_s,
        channels[0][0],
        channels[1][0],
        channels[2][0],
        sensor.unit,
    )
    return FilteredSensor(output, config, "causal; single-pass; phase-distorting", channels[0][1])
