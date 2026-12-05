import numpy as np
import pytest

from imu_analyzer.events import EventDetectionConfig, detect_vibration_events
from imu_analyzer.models import SensorAxis


def sensor(times, x, y=None, z=None, unit="m/s^2"):
    x = np.asarray(x, dtype=float)
    zero = np.zeros_like(x)
    return SensorAxis(
        np.asarray(times, dtype=float),
        x,
        zero if y is None else np.asarray(y, dtype=float),
        np.full_like(x, 9.80665) if z is None else np.asarray(z, dtype=float),
        unit,
    )


def config(**changes):
    values = {
        "baseline_duration_s": 0.5,
        "threshold_sigma": 5,
        "minimum_trigger_threshold": 0.04,
        "release_ratio": 0.5,
        "release_duration_s": 0.04,
        "minimum_event_duration_s": 0,
        "baseline_update_rate": 0.1,
    }
    values.update(changes)
    return EventDetectionConfig(**values)


def test_known_noisy_pulse_is_detected_on_actual_sample_indices_and_raw_is_immutable():
    rng = np.random.default_rng(171)
    times = np.arange(0, 3, 0.01)
    x = rng.normal(0, 0.004, times.size)
    y = rng.normal(0, 0.004, times.size)
    z = 9.80665 + rng.normal(0, 0.004, times.size)
    x[(times >= 1.2) & (times <= 1.35)] += 0.4
    original_x = x.copy()
    data = SensorAxis(times, x, y, z, "m/s^2")

    result = detect_vibration_events(data, config())

    assert len(result.events) == 1
    event = result.events[0]
    assert event.event_id == "EVT-0001"
    assert event.start_index == np.searchsorted(times, 1.2)
    assert event.start_time_s == pytest.approx(1.2)
    assert event.end_time_s >= 1.35
    assert event.peak_dynamic_magnitude == pytest.approx(0.4, abs=0.02)
    assert event.peak_axis == "x"
    assert result.baseline.robust_sigma > 0
    assert result.baseline.trigger_threshold > result.baseline.release_threshold
    np.testing.assert_array_equal(data.x, original_x)
    assert not data.x.flags.writeable


def test_baseline_threshold_matches_independent_median_scaled_mad_reference():
    times = np.arange(0, 0.7, 0.1)
    x = np.array([0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.25])
    result = detect_vibration_events(
        sensor(times, x),
        config(
            baseline_duration_s=0.5,
            threshold_sigma=2.0,
            minimum_trigger_threshold=0.01,
            release_ratio=0.5,
        ),
    )

    expected_center = np.median(x[:6])
    deviations = np.abs(x[:6] - expected_center)
    expected_median = np.median(deviations)
    expected_mad = np.median(np.abs(deviations - expected_median))
    expected_sigma = 1.4826 * expected_mad
    assert result.baseline.initial_center_xyz[0] == pytest.approx(expected_center)
    assert result.baseline.median_deviation == pytest.approx(expected_median)
    assert result.baseline.robust_sigma == pytest.approx(expected_sigma)
    assert result.baseline.trigger_threshold == pytest.approx(expected_median + 2 * expected_sigma)
    assert result.baseline.release_threshold == pytest.approx(
        expected_median + 2 * expected_sigma * 0.5
    )


def test_hysteresis_merges_nearby_pulses_but_splits_separated_events():
    times = np.arange(0, 4, 0.01)
    x = np.zeros(times.size)
    x[(times >= 1.0) & (times < 1.08)] = 0.5
    x[(times >= 1.11) & (times < 1.2)] = 0.5
    x[(times >= 2.0) & (times < 2.08)] = 0.5
    x[(times >= 2.3) & (times < 2.38)] = 0.5

    result = detect_vibration_events(sensor(times, x), config(release_duration_s=0.05))

    assert len(result.events) == 3
    assert result.events[0].start_time_s == pytest.approx(1.0)
    assert result.events[0].end_time_s >= 1.19
    assert result.events[1].start_time_s == pytest.approx(2.0)
    assert result.events[2].start_time_s == pytest.approx(2.3)


def test_background_center_tracks_slow_drift_without_creating_events():
    times = np.arange(0, 4, 0.01)
    drift = 0.01 * times
    result = detect_vibration_events(
        sensor(times, drift),
        config(minimum_trigger_threshold=0.2, baseline_update_rate=0.2),
    )

    assert result.events == ()
    assert result.baseline.baseline_updates > 100
    assert result.baseline.final_center_xyz[0] > 0.02


@pytest.mark.parametrize("noise_sigma", [0.001, 0.004, 0.02])
def test_quiet_background_noise_levels_do_not_trigger_events(noise_sigma):
    rng = np.random.default_rng(2205)
    times = np.arange(0, 5, 0.01)
    noise = rng.normal(0, noise_sigma, (times.size, 3))
    values = noise + np.array([0.0, 0.0, 9.80665])
    data = SensorAxis(times, values[:, 0], values[:, 1], values[:, 2], "m/s^2")

    result = detect_vibration_events(
        data,
        config(minimum_trigger_threshold=noise_sigma * 2, threshold_sigma=8),
    )

    assert result.events == ()
    assert result.baseline.robust_sigma > 0


def test_baseline_is_frozen_while_event_is_active_even_with_fast_update_setting():
    times = np.arange(0, 3, 0.01)
    x = np.zeros(times.size)
    x[(times >= 1.0) & (times < 1.6)] = 0.5

    result = detect_vibration_events(
        sensor(times, x), config(baseline_update_rate=1.0, release_duration_s=0.05)
    )

    assert len(result.events) == 1
    assert result.events[0].start_time_s == pytest.approx(1.0)
    assert result.events[0].peak_dynamic_magnitude == pytest.approx(0.5)
    assert result.baseline.frozen_event_samples >= 55
    assert result.baseline.baseline_updates > 0


def test_irregular_selected_interval_uses_global_indices_and_open_event_closes_at_boundary():
    intervals = np.tile([0.009, 0.011], 150)
    times = np.r_[0, np.cumsum(intervals)]
    x = np.zeros(times.size)
    x[times >= 2.1] = 0.3
    data = sensor(times, x)

    result = detect_vibration_events(
        data, config(baseline_duration_s=0.4), start_s=1.0, end_s=float(times[-1])
    )

    assert len(result.events) == 1
    event = result.events[0]
    assert event.start_index == int(np.searchsorted(times, 2.1))
    assert event.start_time_s == pytest.approx(times[event.start_index])
    assert event.end_index == len(times) - 1
    assert event.termination == "selection_end"
    assert result.selection_start_s == 1.0
    assert result.detection_start_s > 1.0


@pytest.mark.parametrize(
    "changes",
    [
        {"baseline_duration_s": 0},
        {"threshold_sigma": float("nan")},
        {"minimum_trigger_threshold": -1},
        {"release_ratio": 1},
        {"release_duration_s": -1},
        {"baseline_update_rate": 1.1},
    ],
)
def test_invalid_event_parameters_are_rejected(changes):
    with pytest.raises(ValueError):
        config(**changes)


def test_baseline_window_requires_background_samples_and_remaining_analysis_data():
    times = np.arange(0, 1, 0.1)
    data = sensor(times, np.zeros(times.size))
    with pytest.raises(ValueError, match="baseline window"):
        detect_vibration_events(data, config(baseline_duration_s=5))


def test_short_rms_gate_rejects_an_isolated_peak_below_its_envelope_threshold():
    times = np.arange(0, 2, 0.01)
    x = np.zeros(times.size)
    x[np.searchsorted(times, 1.0)] = 0.2
    result = detect_vibration_events(
        sensor(times, x),
        config(minimum_trigger_threshold=0.1, rms_window_s=0.05),
    )
    assert result.events == ()


def test_initial_quiet_window_is_not_searched_even_when_it_contains_a_transient_outlier():
    times = np.arange(0, 2, 0.01)
    x = np.zeros(times.size)
    x[np.searchsorted(times, 0.2)] = 0.5
    result = detect_vibration_events(
        sensor(times, x),
        config(minimum_trigger_threshold=0.1, rms_window_s=0.03),
    )
    assert result.events == ()


def test_rule_morphology_classifies_synthetic_periodic_waveform_only_as_waveform_type():
    times = np.arange(0, 3, 0.01)
    x = np.zeros(times.size)
    active = (times >= 1) & (times < 2.2)
    x[active] = 0.3 * np.sin(2 * np.pi * 6 * times[active])
    result = detect_vibration_events(
        sensor(times, x),
        config(minimum_trigger_threshold=0.05, rms_window_s=0.03),
    )
    assert len(result.events) == 1
    assert result.events[0].waveform_type == "periodic_vibration"
    assert result.events[0].waveform_type_status == "experimental_rule"
    assert result.events[0].dominant_frequency_hz == pytest.approx(6, abs=1)
    assert result.events[0].behavior_inference == "unknown"


def test_event_rms_uses_actual_elapsed_time_for_irregular_samples():
    times = np.array([
        0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9,
        1.0, 1.01, 1.04, 1.12, 1.13, 1.24, 1.3, 1.4, 1.5, 1.6,
    ])
    x = np.zeros(times.size)
    x[10:15] = [0.2, 0.4, 0.4, 0.4, 0.2]
    result = detect_vibration_events(
        sensor(times, x),
        config(
            baseline_duration_s=0.5,
            minimum_trigger_threshold=0.1,
            rms_window_s=0.03,
            release_duration_s=0.05,
            release_ratio=0.5,
        ),
    )
    assert len(result.events) == 1
    event = result.events[0]
    left = np.searchsorted(times, event.start_time_s)
    right = np.searchsorted(times, event.end_time_s)
    magnitudes = np.abs(x[left : right + 1])
    elapsed = times[left : right + 1]
    intervals = np.diff(elapsed)
    energy = np.sum(intervals * (magnitudes[:-1] ** 2 + magnitudes[1:] ** 2) / 2)
    expected = np.sqrt(energy / (elapsed[-1] - elapsed[0]))
    assert event.rms_dynamic_magnitude == pytest.approx(expected)


def test_transient_morphology_label_does_not_name_an_impact_or_collision():
    times = np.arange(0, 1.5, 0.01)
    x = np.zeros(times.size)
    x[np.searchsorted(times, 0.8)] = 0.5
    result = detect_vibration_events(
        sensor(times, x),
        config(
            baseline_duration_s=0.3,
            minimum_trigger_threshold=0.1,
            rms_window_s=0.03,
            release_duration_s=0.04,
            release_ratio=0.5,
            baseline_update_rate=0,
        ),
    )
    assert len(result.events) == 1
    assert result.events[0].waveform_type == "short_transient_high_crest"
    assert result.events[0].waveform_type_status == "experimental_rule"
    assert result.events[0].behavior_inference == "unknown"
