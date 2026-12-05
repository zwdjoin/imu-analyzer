"""Sampling diagnostics and explicit conversion to a uniform time grid."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .models import SensorAxis


@dataclass(frozen=True, slots=True)
class SamplingDiagnostics:
    """Summary of the time intervals represented by one sensor axis."""

    sample_count: int
    median_interval_s: float
    nominal_rate_hz: float
    min_interval_s: float
    max_interval_s: float
    relative_jitter: float
    is_uniform: bool


@dataclass(frozen=True, slots=True)
class UniformResampling:
    """A derived sensor axis; its source remains unchanged."""

    sensor: SensorAxis
    requested_rate_hz: float
    effective_rate_hz: float
    anti_alias_applied: bool
    cutoff_hz: float | None


def diagnose_sampling(sensor: SensorAxis, *, uniform_tolerance: float = 0.01) -> SamplingDiagnostics:
    """Describe sampling intervals using median rate and relative max deviation."""
    if not np.isfinite(uniform_tolerance) or uniform_tolerance < 0:
        raise ValueError("uniform_tolerance must be finite and non-negative")
    if sensor.sample_count < 2:
        raise ValueError("at least two samples are required to diagnose sampling")
    intervals = np.diff(sensor.timestamps_s)
    median = float(np.median(intervals))
    deviations = np.abs(intervals - median) / median
    jitter = float(np.max(deviations))
    return SamplingDiagnostics(
        sample_count=sensor.sample_count,
        median_interval_s=median,
        nominal_rate_hz=1.0 / median,
        min_interval_s=float(np.min(intervals)),
        max_interval_s=float(np.max(intervals)),
        relative_jitter=jitter,
        is_uniform=jitter <= uniform_tolerance,
    )


def resample_uniform(
    sensor: SensorAxis,
    rate_hz: float,
    *,
    max_gap_factor: float = 3.0,
    anti_alias_taps: int = 31,
) -> UniformResampling:
    """Interpolate to a uniform grid and low-pass before reducing sample rate.

    Large source gaps are rejected rather than silently interpolated. Downsampling
    uses a finite, odd-length Hamming-windowed sinc filter on the source samples;
    interpolation onto the requested grid follows the filtering step.
    """
    if not np.isfinite(rate_hz) or rate_hz <= 0:
        raise ValueError("rate_hz must be finite and positive")
    if not np.isfinite(max_gap_factor) or max_gap_factor < 1:
        raise ValueError("max_gap_factor must be finite and at least 1")
    if anti_alias_taps < 3 or anti_alias_taps % 2 == 0:
        raise ValueError("anti_alias_taps must be an odd integer of at least 3")
    diagnostics = diagnose_sampling(sensor)
    intervals = np.diff(sensor.timestamps_s)
    if float(np.max(intervals)) > diagnostics.median_interval_s * max_gap_factor:
        raise ValueError("timestamp gap exceeds max_gap_factor; refusing to invent samples")

    source_rate = diagnostics.nominal_rate_hz
    times = sensor.timestamps_s
    channels = [np.asarray(getattr(sensor, name)) for name in ("x", "y", "z")]
    filtered_times = times
    downsample = rate_hz < source_rate * (1 - 1e-9)
    cutoff: float | None = None
    if downsample:
        cutoff = rate_hz * 0.45
        # Interpolate the entire source onto a truly uniform median-rate grid
        # before applying an index-domain FIR. Filtering irregular samples by
        # index would apply a time-varying cutoff and alias unevenly.
        half = anti_alias_taps // 2
        offsets = np.arange(-half, half + 1, dtype=np.float64)
        window = np.hamming(anti_alias_taps)
        taps = 2 * cutoff / source_rate * np.sinc(2 * cutoff / source_rate * offsets) * window
        taps /= taps.sum()
        regular_count = int(np.floor((times[-1] - times[0]) * source_rate + 1e-9)) + 1
        regular_grid = times[0] + np.arange(regular_count, dtype=np.float64) / source_rate
        channels = [np.interp(regular_grid, times, values) for values in channels]
        padded = [np.pad(values, (half, half), mode="edge") for values in channels]
        channels = [np.convolve(values, taps, mode="valid") for values in padded]
        filtered_times = regular_grid

    output_end = float(filtered_times[-1])
    count = int(np.floor((output_end - times[0]) * rate_hz + 1e-9)) + 1
    grid = times[0] + np.arange(count, dtype=np.float64) / rate_hz
    sampled = [np.interp(grid, filtered_times, values) for values in channels]
    output = SensorAxis(grid, *sampled, sensor.unit)
    return UniformResampling(
        sensor=output,
        requested_rate_hz=float(rate_hz),
        effective_rate_hz=1.0 / float(np.median(np.diff(grid))) if grid.size > 1 else float(rate_hz),
        anti_alias_applied=downsample,
        cutoff_hz=cutoff,
    )
