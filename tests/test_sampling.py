import numpy as np
import pytest

from imu_analyzer.models import SensorAxis
from imu_analyzer.sampling import diagnose_sampling, resample_uniform


def sensor_axis(times, x):
    zeros = np.zeros(len(times))
    return SensorAxis(times, x, zeros, zeros, "m/s^2")


def test_diagnose_sampling_reports_rate_jitter_and_immutable_source():
    times = np.array([0.0, 0.01, 0.02, 0.031, 0.04])
    source = sensor_axis(times, np.arange(times.size))

    result = diagnose_sampling(source)

    assert result.sample_count == 5
    assert result.nominal_rate_hz == pytest.approx(100.0)
    assert result.min_interval_s == pytest.approx(0.009)
    assert result.max_interval_s == pytest.approx(0.011)
    assert result.relative_jitter == pytest.approx(0.1)
    assert not result.is_uniform
    np.testing.assert_array_equal(source.timestamps_s, times)


def test_resampling_uses_uniform_grid_and_preserves_raw_samples():
    times = np.array([0, .010, .021, .030, .041, .050, .061, .070], dtype=float)
    source = sensor_axis(times, 2 * times + 1)
    original = source.x.copy()

    result = resample_uniform(source, 50)

    np.testing.assert_allclose(np.diff(result.sensor.timestamps_s), .02)
    np.testing.assert_allclose(result.sensor.x, 2 * result.sensor.timestamps_s + 1, atol=.03)
    np.testing.assert_array_equal(source.x, original)
    assert result.anti_alias_applied
    assert result.cutoff_hz == pytest.approx(22.5)


@pytest.mark.parametrize("rate", [100, 200])
def test_resampling_at_or_above_source_rate_uses_interpolation(rate):
    times = np.arange(8, dtype=float) / 100
    source = sensor_axis(times, 3 * times + 2)

    result = resample_uniform(source, rate)

    np.testing.assert_allclose(result.sensor.x, 3 * result.sensor.timestamps_s + 2)
    assert not result.anti_alias_applied
    assert result.cutoff_hz is None


def test_downsampling_suppresses_alias_energy_and_retains_dc():
    rate = 2000
    times = np.arange(rate) / rate
    low = np.sin(2 * np.pi * 20 * times)
    high = np.sin(2 * np.pi * 400 * times)
    source = sensor_axis(times, 2.0 + low + high)

    result = resample_uniform(source, 100, anti_alias_taps=101)
    expected = 2.0 + np.sin(2 * np.pi * 20 * result.sensor.timestamps_s)
    rms_error = float(np.sqrt(np.mean(np.square(result.sensor.x - expected))))

    assert result.sensor.sample_count == 100
    assert np.mean(result.sensor.x) == pytest.approx(2.0, abs=.01)
    assert rms_error < .09


def test_irregular_sampling_is_regularized_before_anti_alias_filtering():
    rate = 2000
    regular_times = np.arange(rate) / rate
    jitter = 0.00008 * np.sin(2 * np.pi * 7 * regular_times)
    times = regular_times + jitter
    times[0] = 0.0
    source = sensor_axis(times, 1.0 + np.sin(2 * np.pi * 20 * times) + np.sin(2 * np.pi * 400 * times))

    result = resample_uniform(source, 100, anti_alias_taps=101)
    expected = 1.0 + np.sin(2 * np.pi * 20 * result.sensor.timestamps_s)
    interior = slice(10, -10)

    assert np.sqrt(np.mean((result.sensor.x[interior] - expected[interior]) ** 2)) < .035


def test_irregular_clock_cumulative_drift_is_filtered_on_regular_grid():
    intervals = np.tile([.0004, .0016], 1000)
    times = np.concatenate(([0.0], np.cumsum(intervals)))
    source = sensor_axis(
        times,
        1.0 + np.sin(2 * np.pi * 20 * times) + np.sin(2 * np.pi * 400 * times),
    )

    result = resample_uniform(source, 100, anti_alias_taps=101)
    expected = 1.0 + np.sin(2 * np.pi * 20 * result.sensor.timestamps_s)
    interior = slice(10, -10)

    assert not diagnose_sampling(source).is_uniform
    assert np.sqrt(np.mean((result.sensor.x[interior] - expected[interior]) ** 2)) < .05


def test_resampling_rejects_large_gaps_and_invalid_parameters():
    source = sensor_axis([0, .01, .02, .2, .21], np.arange(5.0))

    with pytest.raises(ValueError, match="gap exceeds"):
        resample_uniform(source, 50)
    with pytest.raises(ValueError, match="positive"):
        resample_uniform(source, 0)
