import numpy as np
import pytest

from imu_analyzer.filtering import FilterConfig, apply_filter
from imu_analyzer.models import SensorAxis


def axis(values, rate=500):
    times = np.arange(len(values), dtype=float) / rate
    zeros = np.zeros_like(times)
    return SensorAxis(times, values, zeros, zeros, "m/s^2")


def amplitude(values, rate, frequency, start=500):
    wave = values[start:]
    return float(np.sqrt(2) * np.sqrt(np.mean(wave**2)))


def test_lowpass_keeps_passband_and_reduces_stopband_with_raw_preserved():
    rate = 500
    times = np.arange(5000) / rate
    source = axis(np.sin(2 * np.pi * 10 * times) + np.sin(2 * np.pi * 100 * times), rate)
    raw = source.x.copy()

    filtered = apply_filter(source, FilterConfig("lowpass", rate, 30.0, order=4))

    selected = filtered.sensor.x[500:]
    t = np.arange(500, 5000) / rate
    low_amplitude = 2 * np.hypot(
        np.mean(selected * np.sin(2 * np.pi * 10 * t)),
        np.mean(selected * np.cos(2 * np.pi * 10 * t)),
    )
    assert low_amplitude == pytest.approx(1.0, abs=.04)
    projection = 2 / len(selected) * np.sum(selected * np.sin(2 * np.pi * 100 * np.arange(500, 5000) / rate))
    assert abs(projection) < .02
    np.testing.assert_array_equal(source.x, raw)
    assert filtered.phase.startswith("causal")


def test_highpass_bandpass_and_nonuniform_rejection():
    rate = 500
    times = np.arange(5000) / rate
    source = axis(np.sin(2 * np.pi * 3 * times) + np.sin(2 * np.pi * 80 * times), rate)
    high = apply_filter(source, FilterConfig("highpass", rate, 20.0))
    selected = high.sensor.x[500:]
    t = np.arange(500, 5000) / rate
    high_amplitude = 2 * np.hypot(
        np.mean(selected * np.sin(2 * np.pi * 80 * t)),
        np.mean(selected * np.cos(2 * np.pi * 80 * t)),
    )
    assert high_amplitude == pytest.approx(1.0, abs=.2)
    assert abs(2 * np.mean(selected * np.sin(2 * np.pi * 3 * t))) < .03

    band = apply_filter(source, FilterConfig("bandpass", rate, (50.0, 100.0)))
    selected = band.sensor.x[500:]
    band_amplitude = 2 * np.hypot(
        np.mean(selected * np.sin(2 * np.pi * 80 * t)),
        np.mean(selected * np.cos(2 * np.pi * 80 * t)),
    )
    assert band_amplitude == pytest.approx(1.0, abs=.15)
    assert abs(2 * np.mean(selected * np.sin(2 * np.pi * 3 * t))) < .02

    irregular = SensorAxis([0, .002, .0041, .006], [1, 2, 3, 4], [0, 0, 0, 0], [0, 0, 0, 0], "m/s^2")
    with pytest.raises(ValueError, match="uniform time axis"):
        apply_filter(irregular, FilterConfig("lowpass", 500, 100))


@pytest.mark.parametrize("kind,cutoff", [("lowpass", 0), ("lowpass", 250), ("bandpass", (100, 20))])
def test_filter_rejects_invalid_cutoffs(kind, cutoff):
    with pytest.raises(ValueError):
        FilterConfig(kind, 500, cutoff)


def test_startup_edge_estimate_tracks_cutoff_pole_decay():
    source = axis(np.sin(2 * np.pi * 5 * np.arange(5000) / 500), 500)

    low_cutoff = apply_filter(source, FilterConfig("lowpass", 500, 2.0))
    high_cutoff = apply_filter(source, FilterConfig("lowpass", 500, 40.0, order=4))

    assert (
        low_cutoff.startup_transient_estimate_samples
        > high_cutoff.startup_transient_estimate_samples
    )
    assert high_cutoff.startup_transient_estimate_samples > 0


def test_startup_transient_estimate_covers_impulse_tail_below_threshold():
    impulse = axis(np.r_[1.0, np.zeros(4999)], 500)
    filtered = apply_filter(impulse, FilterConfig("lowpass", 500, 2.0))
    response = filtered.sensor.x
    start = filtered.startup_transient_estimate_samples

    assert start < len(response)
    assert np.max(np.abs(response[start:])) <= 1e-3 * np.max(np.abs(response))
