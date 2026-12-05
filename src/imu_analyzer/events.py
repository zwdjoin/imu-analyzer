"""Experimental, rule-based vibration event segmentation on real timestamps."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass

import numpy as np

from .models import ImuRecording, SensorAxis
from .sampling import diagnose_sampling

EVENT_ALGORITHM_VERSION = "robust_noise_gate_v1"


def _time_weighted_rms(timestamps: np.ndarray, values: np.ndarray) -> float:
    """Compute RMS over elapsed time using trapezoidal integration."""
    if values.size == 1 or timestamps[-1] <= timestamps[0]:
        return float(np.sqrt(np.mean(values**2)))
    intervals = np.diff(timestamps)
    energy = float(np.sum(intervals * (values[:-1] ** 2 + values[1:] ** 2) / 2.0))
    return float(np.sqrt(energy / float(timestamps[-1] - timestamps[0])))


def recording_fingerprint(recording: ImuRecording) -> dict[str, str]:
    """Hash canonical source channels, clocks, units, source label, and metadata."""
    digest = hashlib.sha256()
    digest.update(json.dumps({
        "schema": "imu_recording_f64_v2",
        "source": recording.source,
        "source_kind": recording.source_kind,
        "source_classification_basis": recording.source_classification_basis,
        "source_declaration": recording.source_declaration,
        "source_verification_basis": recording.source_verification_basis,
        "metadata": dict(recording.metadata),
        "acceleration_unit": recording.acceleration.unit,
        "angular_velocity_unit": recording.angular_velocity.unit,
    }, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    for sensor in (recording.acceleration, recording.angular_velocity):
        for values in (sensor.timestamps_s, sensor.x, sensor.y, sensor.z):
            encoded = np.asarray(values, dtype="<f8").tobytes(order="C")
            digest.update(len(encoded).to_bytes(8, "little"))
            digest.update(encoded)
    if recording.temperature is not None:
        for values in (recording.temperature.timestamps_s, recording.temperature.temperature_c):
            encoded = np.asarray(values, dtype="<f8").tobytes(order="C")
            digest.update(len(encoded).to_bytes(8, "little"))
            digest.update(encoded)
        digest.update(recording.temperature.source.encode("utf-8"))
        digest.update(recording.temperature.sha256.encode("ascii"))
    return {"method": "sha256_canonical_recording_v2", "sha256": digest.hexdigest()}


@dataclass(frozen=True, slots=True)
class EventDetectionConfig:
    """Tunable offline event-gate parameters, expressed in the input sensor's unit."""

    baseline_duration_s: float = 0.5
    threshold_sigma: float = 6.0
    minimum_trigger_threshold: float = 0.01
    release_ratio: float = 0.5
    release_duration_s: float = 0.04
    minimum_event_duration_s: float = 0.0
    baseline_update_rate: float = 0.01
    rms_window_s: float = 0.03

    def __post_init__(self) -> None:
        positive = (
            "baseline_duration_s", "threshold_sigma", "minimum_trigger_threshold", "rms_window_s"
        )
        for name in positive:
            value = getattr(self, name)
            if not np.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be finite and positive")
        nonnegative = ("release_duration_s", "minimum_event_duration_s")
        for name in nonnegative:
            value = getattr(self, name)
            if not np.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be finite and non-negative")
        if not np.isfinite(self.release_ratio) or not 0 < self.release_ratio < 1:
            raise ValueError("release_ratio must be finite and between 0 and 1")
        if not np.isfinite(self.baseline_update_rate) or not 0 <= self.baseline_update_rate <= 1:
            raise ValueError("baseline_update_rate must be finite and between 0 and 1")


@dataclass(frozen=True, slots=True)
class NoiseBaseline:
    method: str
    unit: str
    initial_center_xyz: tuple[float, float, float]
    final_center_xyz: tuple[float, float, float]
    median_deviation: float
    robust_sigma: float
    trigger_threshold: float
    release_threshold: float
    sample_count: int
    start_time_s: float
    end_time_s: float
    baseline_updates: int
    frozen_event_samples: int


@dataclass(frozen=True, slots=True)
class DetectedEvent:
    event_id: str
    start_index: int
    end_index: int
    start_time_s: float
    end_time_s: float
    duration_s: float
    sample_count: int
    peak_dynamic_magnitude: float
    rms_dynamic_magnitude: float
    peak_axis: str
    peak_axis_value: float
    crest_factor: float | None
    dominant_frequency_hz: float | None
    baseline_center_xyz_at_trigger: tuple[float, float, float]
    trigger_threshold: float
    release_threshold: float
    termination: str
    grade: str
    grade_range: tuple[float | None, float | None]
    grade_uncertainty: str
    waveform_type: str
    waveform_type_status: str
    waveform_type_rule: str | None
    behavior_inference: str


@dataclass(frozen=True, slots=True)
class EventDetectionResult:
    algorithm_version: str
    unit: str
    selection_start_s: float
    selection_end_s: float
    detection_start_s: float
    configuration: EventDetectionConfig
    baseline: NoiseBaseline
    events: tuple[DetectedEvent, ...]


def _vector(sensor: SensorAxis) -> np.ndarray:
    return np.column_stack((sensor.x, sensor.y, sensor.z))


def _close_event(
    *,
    events: list[DetectedEvent],
    values: np.ndarray,
    dynamic_magnitude: np.ndarray,
    timestamps: np.ndarray,
    sensor: SensorAxis,
    start_index: int,
    end_index: int,
    source_indices: np.ndarray,
    baseline_center: np.ndarray,
    trigger_threshold: float,
    release_threshold: float,
    termination: str,
    minimum_duration_s: float,
    intensity_bins: tuple[tuple[str, float, float | None], ...],
) -> None:
    duration = float(timestamps[end_index] - timestamps[start_index])
    if duration < minimum_duration_s:
        return
    event_magnitudes = dynamic_magnitude[start_index : end_index + 1]
    peak_offset = int(np.argmax(event_magnitudes))
    peak_index = start_index + peak_offset
    peak_axis_index = int(np.argmax(np.abs(values[peak_index] - baseline_center)))
    axis_name = "xyz"[peak_axis_index]
    axis_value = float(values[peak_index, peak_axis_index] - baseline_center[peak_axis_index])
    peak_value = float(event_magnitudes[peak_offset])
    grade = "unclassified"
    grade_range: tuple[float | None, float | None] = (None, None)
    for label, lower, upper in intensity_bins:
        if peak_value >= lower and (upper is None or peak_value < upper):
            grade = label
            grade_range = (lower, upper)
            break
    samples = values[start_index : end_index + 1] - baseline_center
    centered_magnitude = event_magnitudes
    event_timestamps = timestamps[start_index : end_index + 1]
    rms = _time_weighted_rms(event_timestamps, centered_magnitude)
    crest = peak_value / rms if rms > 0 else None
    dominant_frequency = None
    uniform_sampling_rate: float | None = None
    frequencies = np.array([], dtype=np.float64)
    spectral_power = np.array([], dtype=np.float64)
    if len(event_magnitudes) >= 4:
        event_times = timestamps[start_index : end_index + 1]
        event_sensor = SensorAxis(
            event_times,
            *values[start_index : end_index + 1].T,
            sensor.unit,
        )
        sampling = diagnose_sampling(event_sensor)
        if sampling.is_uniform:
            uniform_sampling_rate = sampling.nominal_rate_hz
            centered_xyz = samples - np.mean(samples, axis=0)
            spectral_power = np.sum(np.abs(np.fft.rfft(centered_xyz, axis=0)) ** 2, axis=1)
            frequencies = np.fft.rfftfreq(len(centered_xyz), d=sampling.median_interval_s)
            usable = np.flatnonzero((frequencies >= 0.5) & (frequencies <= sampling.nominal_rate_hz / 2))
            if usable.size:
                dominant_index = int(usable[np.argmax(spectral_power[usable])])
                if spectral_power[dominant_index] > 0:
                    dominant_frequency = float(frequencies[dominant_index])
    duration = float(timestamps[end_index] - timestamps[start_index])
    waveform_type = "unknown"
    waveform_type_status = "ambiguous_or_insufficient"
    waveform_type_rule = None
    # These broad morphology heuristics describe only the sampled waveform.
    # They intentionally make no inference about a collision or other behavior.
    if duration <= 0.15 and crest is not None and crest >= 2.5:
        waveform_type, waveform_type_status = "short_transient_high_crest", "experimental_rule"
        waveform_type_rule = "duration<=0.15s_and_crest>=2.5"
    elif (
        duration >= 0.25 and rms > 0 and uniform_sampling_rate is not None and samples.shape[0] >= 8
    ):
        usable = np.flatnonzero(
            (frequencies >= 0.5) & (frequencies <= uniform_sampling_rate / 2)
        )
        if usable.size:
            peak_frequency = int(usable[np.argmax(spectral_power[usable])])
            total = float(np.sum(spectral_power[usable]))
            concentration = float(spectral_power[peak_frequency] / total) if total > 0 else 0.0
            if concentration >= 0.45:
                waveform_type = "periodic_vibration"
                waveform_type_status = "experimental_rule"
                waveform_type_rule = f"spectral_peak_concentration>={0.45:g}"
            elif duration >= 1.0:
                waveform_type = "sustained_irregular_vibration"
                waveform_type_status = "experimental_rule"
                waveform_type_rule = "duration>=1s_and_no_dominant_periodic_peak"
    events.append(
        DetectedEvent(
            event_id=f"EVT-{len(events) + 1:04d}",
            start_index=int(source_indices[start_index]),
            end_index=int(source_indices[end_index]),
            start_time_s=float(timestamps[start_index]),
            end_time_s=float(timestamps[end_index]),
            duration_s=duration,
            sample_count=end_index - start_index + 1,
            peak_dynamic_magnitude=peak_value,
            rms_dynamic_magnitude=rms,
            peak_axis=axis_name,
            peak_axis_value=axis_value,
            crest_factor=crest,
            dominant_frequency_hz=dominant_frequency,
            baseline_center_xyz_at_trigger=tuple(float(item) for item in baseline_center),
            trigger_threshold=float(trigger_threshold),
            release_threshold=float(release_threshold),
            termination=termination,
            grade=grade,
            grade_range=grade_range,
            grade_uncertainty="not_estimated_without_sensor_and_installation_calibration",
            waveform_type=waveform_type,
            waveform_type_status=waveform_type_status,
            waveform_type_rule=waveform_type_rule,
            behavior_inference="unknown",
        )
    )


def detect_vibration_events(
    sensor: SensorAxis,
    configuration: EventDetectionConfig | None = None,
    *,
    start_s: float | None = None,
    end_s: float | None = None,
    intensity_bins: tuple[tuple[str, float, float | None], ...] = (),
) -> EventDetectionResult:
    """Estimate an initial robust background and segment thresholded events.

    The first ``baseline_duration_s`` of the selected interval is treated as a
    caller-designated quiet-background window and is not searched for events.
    Its per-axis median is the initial center. The event gate compares a
    trailing, timestamp-based short RMS envelope against the median and scaled
    MAD of three-axis vector deviations. Outside active events the
    center adapts slowly; adaptation is frozen from threshold crossing through
    the release hold. Thresholds remain exploratory and are not hardware or
    vehicle-independent production limits.
    """
    config = configuration or EventDetectionConfig()
    previous_upper: float | None = 0.0
    for index, (label, lower, upper) in enumerate(intensity_bins):
        if not label.strip() or not np.isfinite(lower) or lower < 0:
            raise ValueError("intensity bins require non-empty labels and finite non-negative lower bounds")
        if index and lower != previous_upper:
            raise ValueError("intensity bins must be contiguous and ordered")
        if upper is not None and (not np.isfinite(upper) or upper <= lower):
            raise ValueError("intensity bin upper bounds must be finite and greater than lower bounds")
        previous_upper = upper
        if upper is None and index != len(intensity_bins) - 1:
            raise ValueError("only the final intensity bin may be open-ended")
    start = float(sensor.timestamps_s[0] if start_s is None else start_s)
    end = float(sensor.timestamps_s[-1] if end_s is None else end_s)
    if not np.isfinite([start, end]).all() or start > end:
        raise ValueError("selection start and end must be finite and ordered")
    if start < sensor.timestamps_s[0] or end > sensor.timestamps_s[-1]:
        raise ValueError("selection is outside the sensor time range")

    selected_mask = (sensor.timestamps_s >= start) & (sensor.timestamps_s <= end)
    source_indices = np.flatnonzero(selected_mask)
    timestamps = sensor.timestamps_s[selected_mask]
    values = _vector(sensor)[selected_mask]
    if timestamps.size < 4:
        raise ValueError("event detection requires at least four selected samples")
    baseline_mask = timestamps <= timestamps[0] + config.baseline_duration_s
    baseline_count = int(np.count_nonzero(baseline_mask))
    if baseline_count < 3 or baseline_count >= timestamps.size:
        raise ValueError("baseline window must contain at least three samples and leave data to analyze")

    initial_center = np.median(values[:baseline_count], axis=0)
    initial_deviation = np.linalg.norm(values[:baseline_count] - initial_center, axis=1)
    median_deviation = float(np.median(initial_deviation))
    mad = float(np.median(np.abs(initial_deviation - median_deviation)))
    robust_sigma = 1.4826 * mad
    # The absolute floor also keeps a perfectly constant synthetic baseline
    # from producing a zero trigger threshold.
    trigger = max(
        config.minimum_trigger_threshold,
        median_deviation + config.threshold_sigma * robust_sigma,
    )
    release = max(
        config.minimum_trigger_threshold * config.release_ratio,
        median_deviation + config.threshold_sigma * robust_sigma * config.release_ratio,
    )

    center = np.array(initial_center, copy=True)
    dynamic_magnitude = np.zeros(timestamps.size, dtype=np.float64)
    events: list[DetectedEvent] = []
    updates = 0
    frozen_samples = 0
    active_start: int | None = None
    active_center: np.ndarray | None = None
    active_trigger = trigger
    active_release = release
    release_start: int | None = None

    for index in range(baseline_count, timestamps.size):
        deviation = values[index] - center
        magnitude = float(np.linalg.norm(deviation))
        dynamic_magnitude[index] = magnitude
        window_start = max(
            baseline_count,
            int(np.searchsorted(
                timestamps, timestamps[index] - config.rms_window_s, side="left"
            )),
        )
        window_values = values[window_start : index + 1] - center
        window_magnitudes = np.linalg.norm(window_values, axis=1)
        window_rms = _time_weighted_rms(timestamps[window_start : index + 1], window_magnitudes)
        if active_start is None:
            if window_rms >= trigger:
                # Report the earliest sample in the crossing window that itself
                # exceeded the gate; if no single sample did, use the envelope
                # crossing sample to preserve the measured trigger latency.
                above = np.flatnonzero(
                    np.linalg.norm(window_values, axis=1) >= trigger
                )
                active_start = window_start + int(above[0]) if above.size else index
                active_center = np.array(center, copy=True)
                active_trigger = trigger
                active_release = release
                release_start = None
                frozen_samples += 1
            elif config.baseline_update_rate and magnitude <= release:
                center += config.baseline_update_rate * deviation
                updates += 1
            continue

        frozen_samples += 1
        if window_rms < active_release:
            if release_start is None:
                release_start = index
            if float(timestamps[index] - timestamps[release_start]) >= config.release_duration_s:
                assert active_center is not None
                _close_event(
                    events=events,
                    values=values,
                    dynamic_magnitude=dynamic_magnitude,
                    timestamps=timestamps,
                    sensor=sensor,
                    source_indices=source_indices,
                    start_index=active_start,
                    end_index=index,
                    baseline_center=active_center,
                    trigger_threshold=active_trigger,
                    release_threshold=active_release,
                    termination="release_hold",
                    minimum_duration_s=config.minimum_event_duration_s,
                    intensity_bins=intensity_bins,
                )
                active_start = None
                active_center = None
                release_start = None
        else:
            release_start = None

    if active_start is not None:
        assert active_center is not None
        _close_event(
            events=events,
            values=values,
            dynamic_magnitude=dynamic_magnitude,
            timestamps=timestamps,
            sensor=sensor,
            source_indices=source_indices,
            start_index=active_start,
            end_index=timestamps.size - 1,
            baseline_center=active_center,
            trigger_threshold=active_trigger,
            release_threshold=active_release,
            termination="selection_end",
            minimum_duration_s=config.minimum_event_duration_s,
            intensity_bins=intensity_bins,
        )

    baseline = NoiseBaseline(
        method="initial_window_median_vector_norm_scaled_mad_v1",
        unit=sensor.unit,
        initial_center_xyz=tuple(float(item) for item in initial_center),
        final_center_xyz=tuple(float(item) for item in center),
        median_deviation=median_deviation,
        robust_sigma=robust_sigma,
        trigger_threshold=float(trigger),
        release_threshold=float(release),
        sample_count=baseline_count,
        start_time_s=float(timestamps[0]),
        end_time_s=float(timestamps[baseline_count - 1]),
        baseline_updates=updates,
        frozen_event_samples=frozen_samples,
    )
    return EventDetectionResult(
        algorithm_version=EVENT_ALGORITHM_VERSION,
        unit=sensor.unit,
        selection_start_s=start,
        selection_end_s=end,
        detection_start_s=float(timestamps[baseline_count]),
        configuration=config,
        baseline=baseline,
        events=tuple(events),
    )


def event_detection_parameters(configuration: EventDetectionConfig) -> dict[str, float | str | bool]:
    """Serializable configuration with the exploratory-threshold boundary explicit."""
    return {
        **asdict(configuration),
        "threshold_unit": "input sensor unit",
        "threshold_profile": "exploratory_not_calibrated_for_hardware",
        "production_threshold_validated": False,
    }


def parse_intensity_bins(specification: str) -> tuple[tuple[str, float, float | None], ...]:
    """Parse ordered optional grade ranges in the caller's input unit."""
    if not specification.strip():
        return ()
    bins: list[tuple[str, float, float | None]] = []
    for item in specification.split(";"):
        try:
            label, interval = item.split("=", 1)
            lower_text, upper_text = interval.split(",", 1)
            lower = float(lower_text)
            upper = None if upper_text.strip() == "*" else float(upper_text)
        except (ValueError, TypeError) as exc:
            raise ValueError("event intensity bins must use label=LOW,HIGH; final HIGH may be *") from exc
        bins.append((label.strip(), lower, upper))
    return tuple(bins)
