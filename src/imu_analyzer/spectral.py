"""Explicit FFT, Welch PSD, STFT, coherence, and band-energy analysis."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

import numpy as np
from scipy import signal

from .analysis import _selected_axis
from .models import SensorAxis
from .sampling import diagnose_sampling

WindowName = Literal["hann", "hamming", "blackman", "boxcar"]
DEFAULT_BANDS_HZ: dict[str, tuple[float, float]] = {
    "0-5 Hz": (0.0, 5.0),
    "5-20 Hz": (5.0, 20.0),
    "20-50 Hz": (20.0, 50.0),
    "50-100 Hz": (50.0, 100.0),
    "100-200 Hz": (100.0, 200.0),
    "200-400 Hz": (200.0, 400.0),
}


def parse_frequency_bands(specification: str | None) -> dict[str, tuple[float, float]] | None:
    """Parse `name=low,high;...` band settings entered by CLI or GUI users."""
    if specification is None or not specification.strip():
        return None
    bands: dict[str, tuple[float, float]] = {}
    for entry in specification.split(";"):
        name, separator, bounds = entry.partition("=")
        values = bounds.split(",")
        if not separator or not name.strip() or len(values) != 2:
            raise ValueError("frequency bands must use name=low,high separated by semicolons")
        label = name.strip()
        if label in bands:
            raise ValueError(f"duplicate frequency band name: {label}")
        try:
            low, high = (float(value.strip()) for value in values)
        except ValueError as exc:
            raise ValueError(f"invalid frequency bounds for band {label}") from exc
        if not np.isfinite([low, high]).all() or low < 0 or low >= high:
            raise ValueError(f"frequency band {label} must have finite bounds with 0 <= low < high")
        bands[label] = (low, high)
    return bands


@dataclass(frozen=True, slots=True)
class AxisFFT:
    frequencies_hz: np.ndarray
    amplitude: np.ndarray
    dominant_frequency_hz: float | None


@dataclass(frozen=True, slots=True)
class AxisPSD:
    frequencies_hz: np.ndarray
    power_per_hz: np.ndarray
    integrated_power: float


@dataclass(frozen=True, slots=True)
class AxisSTFT:
    frequencies_hz: np.ndarray
    times_s: np.ndarray
    power_per_hz: np.ndarray


@dataclass(frozen=True, slots=True)
class AxisCoherence:
    frequencies_hz: np.ndarray
    magnitude_squared: np.ndarray | None


@dataclass(frozen=True, slots=True)
class SpectralAnalysis:
    sensor_unit: str
    sample_rate_hz: float
    sample_count: int
    nyquist_hz: float
    maximum_supported_frequency_hz: float
    fft_resolution_hz: float
    segment_resolution_hz: float
    window: str
    nperseg: int
    noverlap: int
    fft: dict[str, AxisFFT]
    welch: dict[str, AxisPSD]
    stft: dict[str, AxisSTFT]
    axis_correlation: dict[str, dict[str, float | None]]
    coherence: dict[str, AxisCoherence]
    coherence_status: str
    band_energy: dict[str, dict[str, float]]

    @property
    def amplitude_unit(self) -> str:
        return self.sensor_unit

    @property
    def psd_unit(self) -> str:
        return f"({self.sensor_unit})^2/Hz"


def _readonly(values: np.ndarray) -> np.ndarray:
    result = np.asarray(values, dtype=np.float64)
    result.setflags(write=False)
    return result


def _band_integral(
    frequencies: np.ndarray,
    density: np.ndarray,
    requested: tuple[float, float],
    nyquist_hz: float,
) -> float:
    low, high = requested
    if not np.isfinite([low, high]).all() or low < 0 or low >= high:
        raise ValueError("each band must have finite bounds with 0 <= low < high")
    low = min(low, nyquist_hz)
    high = min(high, nyquist_hz)
    if high <= low:
        return 0.0
    if frequencies.size < 2:
        return 0.0
    inside = (frequencies > low) & (frequencies <= high)
    if low == 0:
        inside |= frequencies == 0
    bin_width_hz = float(frequencies[1] - frequencies[0])
    return float(np.sum(density[inside]) * bin_width_hz)


def _amplitude_spectrum(
    values: np.ndarray,
    window: WindowName,
    maximum_normalized_frequency: float | None = None,
) -> AxisFFT:
    count = len(values)
    weights = signal.get_window(window, count, fftbins=True)
    weighted_fft = np.fft.rfft(values * weights)
    amplitude = np.abs(weighted_fft) / np.sum(weights)
    ac_values = values - np.mean(values)
    ac_amplitude = np.abs(np.fft.rfft(ac_values * weights)) / np.sum(weights)
    if count > 1:
        if count % 2 == 0:
            amplitude[1:-1] *= 2.0
            ac_amplitude[1:-1] *= 2.0
        else:
            amplitude[1:] *= 2.0
            ac_amplitude[1:] *= 2.0
    frequencies = np.fft.rfftfreq(count)
    valid = (
        np.ones(frequencies.shape, dtype=bool)
        if maximum_normalized_frequency is None
        else frequencies <= maximum_normalized_frequency + np.finfo(float).eps
    )
    frequencies = frequencies[valid]
    amplitude = amplitude[valid]
    ac_amplitude = ac_amplitude[valid]
    ac_amplitudes = ac_amplitude[1:]
    threshold = np.finfo(np.float64).eps * max(
        float(np.max(np.abs(ac_values))), np.finfo(np.float64).tiny
    ) * 10
    dominant = (
        float(frequencies[1 + int(np.argmax(ac_amplitudes))])
        if ac_amplitudes.size and float(np.max(ac_amplitudes)) > threshold
        else None
    )
    return AxisFFT(_readonly(frequencies), _readonly(amplitude), dominant)


def calculate_spectral_analysis(
    sensor: SensorAxis,
    start_s: float | None = None,
    end_s: float | None = None,
    *,
    window: WindowName = "hann",
    nperseg: int | None = None,
    noverlap: int | None = None,
    bands_hz: Mapping[str, tuple[float, float]] | None = None,
    uniform_tolerance: float = 0.01,
    maximum_frequency_hz: float | None = None,
) -> SpectralAnalysis:
    """Analyze one three-axis sensor; irregular clocks must be explicitly resampled first."""
    if window not in ("hann", "hamming", "blackman", "boxcar"):
        raise ValueError("window must be hann, hamming, blackman, or boxcar")
    if not np.isfinite(uniform_tolerance) or uniform_tolerance < 0:
        raise ValueError("uniform_tolerance must be finite and non-negative")
    selected = _selected_axis(sensor, start_s, end_s)
    diagnostics = diagnose_sampling(selected, uniform_tolerance=uniform_tolerance)
    if not diagnostics.is_uniform:
        raise ValueError("spectral analysis requires uniform timestamps; explicitly resample first")
    count = selected.sample_count
    if count < 4:
        raise ValueError("at least four samples are required for spectral analysis")
    segment_length = min(256, count) if nperseg is None else nperseg
    if not isinstance(segment_length, int) or segment_length < 4 or segment_length > count:
        raise ValueError("nperseg must be an integer from 4 through the selected sample count")
    overlap = segment_length // 2 if noverlap is None else noverlap
    if not isinstance(overlap, int) or overlap < 0 or overlap >= segment_length:
        raise ValueError("noverlap must be an integer from 0 through nperseg - 1")

    sample_rate = float(diagnostics.nominal_rate_hz)
    nyquist = sample_rate / 2.0
    if maximum_frequency_hz is not None and (
        not np.isfinite(maximum_frequency_hz) or maximum_frequency_hz <= 0
    ):
        raise ValueError("maximum_frequency_hz must be finite and positive")
    maximum_supported = min(nyquist, maximum_frequency_hz or nyquist)
    values = {name: getattr(selected, name) for name in ("x", "y", "z")}
    fft_results: dict[str, AxisFFT] = {}
    psd_results: dict[str, AxisPSD] = {}
    stft_results: dict[str, AxisSTFT] = {}
    for name, samples in values.items():
        spectrum = _amplitude_spectrum(samples, window, maximum_supported / sample_rate)
        frequencies = spectrum.frequencies_hz * sample_rate
        dominant_frequency = (
            spectrum.dominant_frequency_hz * sample_rate
            if spectrum.dominant_frequency_hz is not None
            else None
        )
        fft_results[name] = AxisFFT(
            _readonly(frequencies), spectrum.amplitude, dominant_frequency,
        )
        psd_frequencies, density = signal.welch(
            samples,
            fs=sample_rate,
            window=window,
            nperseg=segment_length,
            noverlap=overlap,
            detrend="constant",
            scaling="density",
            average="mean",
        )
        psd_valid = psd_frequencies <= maximum_supported + np.finfo(float).eps * sample_rate
        psd_frequencies = psd_frequencies[psd_valid]
        density = density[psd_valid]
        psd_results[name] = AxisPSD(
            _readonly(psd_frequencies),
            _readonly(density),
            float(np.sum(density) * (sample_rate / segment_length)),
        )
        stft_frequencies, frame_times, coefficients = signal.stft(
            samples,
            fs=sample_rate,
            window=window,
            nperseg=segment_length,
            noverlap=overlap,
            detrend="constant",
            return_onesided=True,
            boundary=None,
            padded=False,
            scaling="psd",
        )
        stft_valid = stft_frequencies <= maximum_supported + np.finfo(float).eps * sample_rate
        stft_frequencies = stft_frequencies[stft_valid]
        coefficients = coefficients[stft_valid]
        stft_results[name] = AxisSTFT(
            _readonly(stft_frequencies),
            _readonly(frame_times + selected.timestamps_s[0]),
            _readonly(np.abs(coefficients) ** 2),
        )

    names = tuple(values)
    centered = np.column_stack(tuple(values.values()))
    centered = centered - np.mean(centered, axis=0)
    sums_of_squares = np.sum(centered * centered, axis=0)
    correlation = {
        left: {
            right: (
                float(np.dot(centered[:, i], centered[:, j]) / np.sqrt(sums_of_squares[i] * sums_of_squares[j]))
                if sums_of_squares[i] > 0 and sums_of_squares[j] > 0
                else None
            )
            for j, right in enumerate(names)
        }
        for i, left in enumerate(names)
    }
    pair_indices = (("x-y", 0, 1), ("x-z", 0, 2), ("y-z", 1, 2))
    coherence_results: dict[str, AxisCoherence] = {}
    channels = tuple(values.values())
    segment_step = segment_length - overlap
    segment_count = 1 + (count - segment_length) // segment_step
    coherence_status = "available" if segment_count >= 2 else "undefined_insufficient_segments"
    for label, left, right in pair_indices:
        frequencies = np.fft.rfftfreq(segment_length, d=1.0 / sample_rate)
        if segment_count < 2 or np.var(channels[left]) == 0 or np.var(channels[right]) == 0:
            magnitude_squared = None
        else:
            frequencies, magnitude_squared = signal.coherence(
                channels[left],
                channels[right],
                fs=sample_rate,
                window=window,
                nperseg=segment_length,
                noverlap=overlap,
                detrend="constant",
            )
        coherence_valid = frequencies <= maximum_supported + np.finfo(float).eps * sample_rate
        frequencies = frequencies[coherence_valid]
        if magnitude_squared is not None:
            magnitude_squared = magnitude_squared[coherence_valid]
        coherence_results[label] = AxisCoherence(
            _readonly(frequencies),
            _readonly(magnitude_squared) if magnitude_squared is not None else None,
        )

    bands = DEFAULT_BANDS_HZ if bands_hz is None else bands_hz
    band_results = {
        name: {
            band_name: _band_integral(
                psd_results[name].frequencies_hz,
                psd_results[name].power_per_hz,
                bounds,
                maximum_supported,
            )
            for band_name, bounds in bands.items()
        }
        for name in names
    }
    return SpectralAnalysis(
        sensor_unit=selected.unit,
        sample_rate_hz=sample_rate,
        sample_count=count,
        nyquist_hz=nyquist,
        maximum_supported_frequency_hz=maximum_supported,
        fft_resolution_hz=sample_rate / count,
        segment_resolution_hz=sample_rate / segment_length,
        window=window,
        nperseg=segment_length,
        noverlap=overlap,
        fft=fft_results,
        welch=psd_results,
        stft=stft_results,
        axis_correlation=correlation,
        coherence=coherence_results,
        coherence_status=coherence_status,
        band_energy=band_results,
    )
