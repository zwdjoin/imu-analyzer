import numpy as np
import pytest

from imu_analyzer.models import SensorAxis
from imu_analyzer.spectral import calculate_spectral_analysis


def axis(times, x, y=None, z=None, unit="m/s^2"):
    x = np.asarray(x, dtype=float)
    zeros = np.zeros_like(x)
    return SensorAxis(
        np.asarray(times, dtype=float),
        x,
        zeros if y is None else np.asarray(y, dtype=float),
        zeros if z is None else np.asarray(z, dtype=float),
        unit,
    )


def test_fft_recovers_bin_centered_amplitude_dc_and_nyquist_bounds():
    rate = 1000.0
    times = np.arange(1000) / rate
    x = 3.0 + 2.0 * np.sin(2 * np.pi * 50 * times)
    result = calculate_spectral_analysis(axis(times, x), window="boxcar")

    spectrum = result.fft["x"]
    assert result.sample_rate_hz == pytest.approx(rate)
    assert result.nyquist_hz == pytest.approx(500)
    assert result.sensor_unit == "m/s^2"
    assert result.amplitude_unit == "m/s^2"
    assert result.psd_unit == "(m/s^2)^2/Hz"
    assert result.fft_resolution_hz == pytest.approx(1)
    assert spectrum.frequencies_hz[-1] <= result.nyquist_hz
    assert spectrum.amplitude[0] == pytest.approx(3)
    assert spectrum.dominant_frequency_hz == pytest.approx(50)
    assert spectrum.amplitude[50] == pytest.approx(2)


def test_welch_psd_integral_matches_known_sinusoid_power_and_band_energy():
    rate = 512.0
    times = np.arange(4096) / rate
    x = 2.5 * np.sin(2 * np.pi * 32 * times)
    result = calculate_spectral_analysis(
        axis(times, x), nperseg=1024, noverlap=512,
        bands_hz={"low": (0, 20), "signal": (20, 50)},
    )

    assert result.segment_resolution_hz == pytest.approx(0.5)
    assert result.welch["x"].integrated_power == pytest.approx(2.5**2 / 2, rel=0.03)
    assert result.band_energy["x"]["signal"] > result.band_energy["x"]["low"]


def test_stft_reports_time_frequency_frames_and_pairwise_coherence():
    rate = 256.0
    times = np.arange(1024) / rate
    x = np.sin(2 * np.pi * 32 * times)
    y = 2 * x
    z = np.sin(2 * np.pi * 64 * times)
    result = calculate_spectral_analysis(
        axis(times, x, y, z), nperseg=256, noverlap=128
    )

    stft = result.stft["x"]
    assert stft.power_per_hz.shape == (129, 7)
    assert stft.times_s[0] >= times[0]
    assert stft.times_s[-1] < times[-1]
    peak_bins = np.argmax(stft.power_per_hz[:, 3])
    assert stft.frequencies_hz[peak_bins] == pytest.approx(32)
    assert result.coherence["x-y"].magnitude_squared.max() == pytest.approx(1)
    assert result.axis_correlation["x"]["y"] == pytest.approx(1)


def test_default_candidate_bands_are_clipped_at_nyquist():
    rate = 100.0
    times = np.arange(1000) / rate
    x = np.sin(2 * np.pi * 10 * times)
    result = calculate_spectral_analysis(axis(times, x))

    assert result.nyquist_hz == pytest.approx(50)
    assert result.band_energy["x"]["0-5 Hz"] < result.band_energy["x"]["5-20 Hz"]


def test_explicit_source_bandwidth_clips_fft_psd_stft_coherence_and_bands():
    rate = 200.0
    times = np.arange(800) / rate
    x = np.sin(2 * np.pi * 25 * times) + np.sin(2 * np.pi * 70 * times)
    result = calculate_spectral_analysis(
        axis(times, x, np.sin(2 * np.pi * 25 * times), x),
        nperseg=128,
        maximum_frequency_hz=50,
    )

    assert result.nyquist_hz == pytest.approx(100)
    assert result.maximum_supported_frequency_hz == pytest.approx(50)
    for name in "xyz":
        assert np.max(result.fft[name].frequencies_hz) <= 50
        assert np.max(result.welch[name].frequencies_hz) <= 50
        assert np.max(result.stft[name].frequencies_hz) <= 50
    for coherence in result.coherence.values():
        assert np.max(coherence.frequencies_hz) <= 50
    assert result.fft["x"].dominant_frequency_hz == pytest.approx(25)
    assert all(result.band_energy[name]["50-100 Hz"] == 0 for name in "xyz")
    assert result.band_energy["x"]["100-200 Hz"] == 0
    assert result.band_energy["x"]["200-400 Hz"] == 0


def test_nyquist_only_power_gets_full_one_sided_bin_weight():
    rate = 200.0
    times = np.arange(256) / rate
    x = (-1.0) ** np.arange(256)
    result = calculate_spectral_analysis(axis(times, x), window="boxcar")

    assert result.nyquist_hz == pytest.approx(100)
    assert result.welch["x"].integrated_power == pytest.approx(1)
    assert result.band_energy["x"]["50-100 Hz"] == pytest.approx(1)
    assert result.coherence_status == "undefined_insufficient_segments"
    assert result.coherence["x-y"].magnitude_squared is None


def test_short_record_does_not_report_degenerate_single_segment_coherence():
    times = np.arange(64) / 100
    x = np.sin(2 * np.pi * 10 * times)
    y = np.cos(2 * np.pi * 17 * times)
    result = calculate_spectral_analysis(axis(times, x, y))

    assert result.coherence_status == "undefined_insufficient_segments"
    assert result.coherence["x-y"].magnitude_squared is None


def test_irregular_timestamps_are_rejected_until_explicitly_resampled():
    times = np.array([0, 0.01, 0.0202, 0.03, 0.04])
    with pytest.raises(ValueError, match="uniform timestamps; explicitly resample"):
        calculate_spectral_analysis(axis(times, np.arange(5)))


@pytest.mark.parametrize("kwargs", [{"window": "kaiser"}, {"nperseg": 3}, {"noverlap": 256}])
def test_invalid_spectral_parameters_are_rejected(kwargs):
    times = np.arange(512) / 100
    with pytest.raises(ValueError):
        calculate_spectral_analysis(axis(times, np.sin(times)), **kwargs)


def test_dc_only_channels_have_undefined_correlation_without_nan_leakage():
    times = np.arange(16) / 10
    result = calculate_spectral_analysis(axis(times, np.ones(16), np.arange(16)))
    assert result.axis_correlation["x"]["x"] is None
    assert result.fft["x"].dominant_frequency_hz is None
    assert result.coherence["x-y"].magnitude_squared is None
