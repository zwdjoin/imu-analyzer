"""Traceable local diagnostics for simulated and imported IMU recordings."""

from __future__ import annotations

import hashlib
import json
import platform
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np

from .analysis import calculate_recording_time_domain_features, calculate_statistics
from .events import (
    EVENT_ALGORITHM_VERSION,
    EventDetectionConfig,
    detect_vibration_events,
    event_detection_parameters,
    recording_fingerprint,
)
from .models import ImuRecording, SensorAxis
from .sampling import diagnose_sampling
from .serialization import (
    paths_refer_to_same_file,
    recording_provenance_data,
    report_metadata,
    to_json_data,
)

DIAGNOSTIC_SCHEMA_VERSION = 1
LOCAL_VALIDATION_EDITION = "0.1"
DiagnosticFormat = Literal["json", "markdown", "text"]


def _file_information(path: str | Path | None) -> dict[str, Any]:
    if path is None:
        return {
            "name": None,
            "size_bytes": None,
            "sha256": None,
            "sha256_status": "not_applicable_in_memory_recording",
        }
    source = Path(path)
    digest = hashlib.sha256()
    size = 0
    with source.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return {
        "name": source.name,
        "size_bytes": size,
        "sha256": digest.hexdigest(),
        "sha256_status": "computed_from_input_bytes",
    }


def _interval_summary(
    sensor: SensorAxis, *, uniform_tolerance: float, gap_factor: float
) -> dict[str, Any]:
    if sensor.sample_count < 2:
        return {
            "sample_count": sensor.sample_count,
            "timestamp_monotonic": True,
            "interval_count": 0,
            "nominal_rate_hz": None,
            "median_interval_s": None,
            "interval_distribution_s": None,
            "relative_jitter": None,
            "uniform_within_tolerance": None,
            "uniform_tolerance": uniform_tolerance,
            "large_interval_count": 0,
            "large_intervals_s": [],
            "possible_missing_samples": "unknown_without_expected_sensor_sequence",
        }
    intervals = np.diff(sensor.timestamps_s)
    sampling = diagnose_sampling(sensor, uniform_tolerance=uniform_tolerance)
    large = np.flatnonzero(intervals > sampling.median_interval_s * gap_factor)
    distribution = {
        "min": float(np.min(intervals)),
        "p05": float(np.percentile(intervals, 5)),
        "median": sampling.median_interval_s,
        "p95": float(np.percentile(intervals, 95)),
        "max": float(np.max(intervals)),
    }
    return {
        "sample_count": sensor.sample_count,
        "timestamp_monotonic": bool(np.all(intervals > 0)),
        "interval_count": int(intervals.size),
        "nominal_rate_hz": sampling.nominal_rate_hz,
        "median_interval_s": sampling.median_interval_s,
        "interval_distribution_s": distribution,
        "relative_jitter": sampling.relative_jitter,
        "uniform_within_tolerance": sampling.is_uniform,
        "uniform_tolerance": uniform_tolerance,
        "large_interval_factor": gap_factor,
        "large_interval_count": int(large.size),
        "large_intervals_s": [
            {
                "after_sample_index": int(index),
                "start_time_s": float(sensor.timestamps_s[index]),
                "end_time_s": float(sensor.timestamps_s[index + 1]),
                "interval_s": float(intervals[index]),
            }
            for index in large
        ],
        "possible_missing_samples": "unknown_without_expected_sensor_sequence",
    }


def _axis_summary(sensor: SensorAxis) -> dict[str, Any]:
    statistics = calculate_statistics(sensor)
    return {
        axis: {
            **statistics[axis].to_dict(),
            "valid_sample_count": sensor.sample_count,
            "nonfinite_sample_count": 0,
        }
        for axis in "xyz"
    }


def _sensor_time_bounds(sensor: SensorAxis) -> tuple[float, float]:
    return float(sensor.timestamps_s[0]), float(sensor.timestamps_s[-1])


def _temperature_quality(recording: ImuRecording) -> dict[str, Any] | None:
    temperature = recording.temperature
    if temperature is None:
        return None
    start = float(temperature.timestamps_s[0])
    end = float(temperature.timestamps_s[-1])
    coverage: dict[str, Any] = {}
    for name, sensor in (
        ("acceleration", recording.acceleration),
        ("angular_velocity", recording.angular_velocity),
    ):
        inside = (sensor.timestamps_s >= start) & (sensor.timestamps_s <= end)
        coverage[name] = {
            "sample_count_with_temperature_time_coverage": int(np.count_nonzero(inside)),
            "coverage_fraction": float(np.mean(inside)),
            "full_time_coverage": bool(np.all(inside)),
        }
    return {
        "sample_count": int(temperature.temperature_c.size),
        "unit": "degC",
        "start_time_s": start,
        "end_time_s": end,
        "source": temperature.source,
        "source_sha256": temperature.sha256,
        "clock_association": coverage,
    }


def _event_summary(
    sensor: SensorAxis,
    *,
    configuration: EventDetectionConfig,
    intensity_bins: tuple[tuple[str, float, float | None], ...],
) -> dict[str, Any]:
    try:
        result = detect_vibration_events(
            sensor,
            configuration,
            intensity_bins=intensity_bins,
        )
    except ValueError as exc:
        return {
            "status": "unavailable",
            "algorithm_version": EVENT_ALGORITHM_VERSION,
            "unit": sensor.unit,
            "event_count": None,
            "configuration": event_detection_parameters(configuration),
            "error": str(exc),
        }
    events = []
    for event in result.events:
        events.append(
            {
                "event_id": event.event_id,
                "start_time_s": event.start_time_s,
                "end_time_s": event.end_time_s,
                "duration_s": event.duration_s,
                "detection": {"detected": True},
                "dynamic_intensity": {
                    "peak_value": event.peak_dynamic_magnitude,
                    "rms_value": event.rms_dynamic_magnitude,
                    "unit": result.unit,
                    "grade": event.grade,
                    "grade_range": event.grade_range,
                    "grade_uncertainty": event.grade_uncertainty,
                },
                "waveform_type": {
                    "label": event.waveform_type,
                    "status": event.waveform_type_status,
                    "rule": event.waveform_type_rule,
                },
                "behavior_inference": {"label": event.behavior_inference, "confidence": None},
            }
        )
    return {
        "status": "available",
        "algorithm_version": result.algorithm_version,
        "unit": result.unit,
        "detection": {"detected": bool(result.events), "event_count": len(result.events)},
        "event_count": len(result.events),
        "selection_start_s": result.selection_start_s,
        "selection_end_s": result.selection_end_s,
        "detection_start_s": result.detection_start_s,
        "baseline": to_json_data(result.baseline),
        "configuration": event_detection_parameters(configuration),
        "events": events,
        "behavior_policy": "unknown_when_not_inferred; a transient is not a vehicle collision label",
        "accuracy_metrics": "not_assessed_without_independent_labels",
    }


def _recording_report(
    recording: ImuRecording,
    *,
    input_path: str | Path | None,
    event_configuration: EventDetectionConfig,
    intensity_bins: tuple[tuple[str, float, float | None], ...],
    workflow_parameters: dict[str, Any],
    uniform_tolerance: float,
    gap_factor: float,
) -> dict[str, Any]:
    elapsed_start = time.perf_counter()
    start = min(
        float(recording.acceleration.timestamps_s[0]),
        float(recording.angular_velocity.timestamps_s[0]),
    )
    end = max(
        float(recording.acceleration.timestamps_s[-1]),
        float(recording.angular_velocity.timestamps_s[-1]),
    )
    acc_start, acc_end = _sensor_time_bounds(recording.acceleration)
    gyro_start, gyro_end = _sensor_time_bounds(recording.angular_velocity)
    overlap_start, overlap_end = max(acc_start, gyro_start), min(acc_end, gyro_end)
    warnings: list[str] = []
    sampling = {
        "acceleration": _interval_summary(
            recording.acceleration,
            uniform_tolerance=uniform_tolerance,
            gap_factor=gap_factor,
        ),
        "angular_velocity": _interval_summary(
            recording.angular_velocity,
            uniform_tolerance=uniform_tolerance,
            gap_factor=gap_factor,
        ),
    }
    for name, quality in sampling.items():
        if quality["large_interval_count"]:
            warnings.append(
                f"{name} contains {quality['large_interval_count']} interval(s) above "
                f"{gap_factor:g}× the median; exact lost samples are unknown."
            )
        if quality["uniform_within_tolerance"] is False:
            warnings.append(f"{name} timestamps exceed the configured uniformity tolerance.")
    try:
        time_features: dict[str, Any] = {
            "status": "available",
            "algorithm": "existing M2 recording time-domain features",
            "parameters": {"minimum_peak_prominence": 0.0},
            "result": to_json_data(calculate_recording_time_domain_features(recording)),
        }
    except ValueError as exc:
        time_features = {"status": "unavailable", "error": str(exc)}
        warnings.append(f"Time-domain feature summary unavailable: {exc}")
    event_results = {
        "acceleration": _event_summary(
            recording.acceleration,
            configuration=event_configuration,
            intensity_bins=intensity_bins,
        ),
        "angular_velocity": _event_summary(
            recording.angular_velocity,
            configuration=event_configuration,
            intensity_bins=intensity_bins,
        ),
    }
    for name, result in event_results.items():
        if result["status"] == "unavailable":
            warnings.append(f"{name} event analysis unavailable: {result['error']}")
    total_samples = (
        6 * recording.acceleration.sample_count
        + 6 * recording.angular_velocity.sample_count
        + (recording.temperature.temperature_c.size if recording.temperature is not None else 0)
    )
    acc_gyro_timeline = {
        "acceleration_start_s": acc_start,
        "acceleration_end_s": acc_end,
        "angular_velocity_start_s": gyro_start,
        "angular_velocity_end_s": gyro_end,
        "start_offset_acc_minus_gyro_s": acc_start - gyro_start,
        "end_offset_acc_minus_gyro_s": acc_end - gyro_end,
        "overlap_start_s": overlap_start if overlap_start <= overlap_end else None,
        "overlap_end_s": overlap_end if overlap_start <= overlap_end else None,
        "full_recording_start_s": start,
        "full_recording_end_s": end,
    }
    elapsed = time.perf_counter() - elapsed_start
    return {
        "schema": "imu_analyzer_local_diagnostic",
        "schema_version": DIAGNOSTIC_SCHEMA_VERSION,
        "edition": {
            "name": "IMU Analyzer Local Validation Edition",
            "version": LOCAL_VALIDATION_EDITION,
        },
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "status": "valid",
        "software": report_metadata(),
        "runtime": {"python": sys.version, "operating_system": platform.platform()},
        "source_provenance": recording_provenance_data(recording),
        "input": {
            "file": _file_information(input_path),
            "canonical_recording_fingerprint": recording_fingerprint(recording),
            "data_source_id": recording.source,
        },
        "device_and_capture_configuration": dict(recording.metadata),
        "recording": {
            "acceleration_unit": recording.acceleration.unit,
            "angular_velocity_unit": recording.angular_velocity.unit,
            "sample_counts": {
                "acceleration": recording.acceleration.sample_count,
                "angular_velocity": recording.angular_velocity.sample_count,
                "temperature": (
                    int(recording.temperature.temperature_c.size)
                    if recording.temperature is not None
                    else 0
                ),
                "six_axis_sample_values": total_samples,
            },
            "valid_six_axis_sample_values": total_samples,
            "nonfinite_sample_count": 0,
            "duplicate_timestamp_count": 0,
            "timestamp_monotonic": {
                "acceleration": sampling["acceleration"]["timestamp_monotonic"],
                "angular_velocity": sampling["angular_velocity"]["timestamp_monotonic"],
            },
            "clock_relationship": acc_gyro_timeline,
            "temperature": _temperature_quality(recording),
        },
        "quality": {
            "status": "valid_model_data",
            "validated_input_schema": True,
            "invalid_input_count": 0,
            "nonfinite_sample_count": 0,
            "duplicate_timestamp_count": 0,
            "sampling_intervals": sampling,
            "possible_missing_sample_exact_count": None,
            "missing_sample_note": "No expected device sequence is available; large timestamp gaps are only candidates.",
        },
        "analysis": {
            "parameters": {
                "gap_factor": gap_factor,
                "uniform_tolerance": uniform_tolerance,
                "time_domain": {"minimum_peak_prominence": 0.0},
                "event_detection": event_detection_parameters(event_configuration),
                "workflow": workflow_parameters,
                "spectral": "not included in this compact diagnostic; run analyze --spectrum for FFT/PSD/STFT arrays",
            },
            "time_domain": time_features,
            "raw_statistics": {
                "acceleration": to_json_data(calculate_statistics(recording.acceleration)),
                "angular_velocity": to_json_data(calculate_statistics(recording.angular_velocity)),
            },
            "events": event_results,
            "accuracy_metrics": "not_assessed_without_independent_labels",
            "elapsed_s": elapsed,
        },
        "errors": [],
        "warnings": warnings,
        "interpretation_boundary": (
            "Event detection, dynamic intensity, waveform morphology, and behavior inference are separate. "
            "Behavior remains unknown unless independently supported; simulated results do not establish real-world accuracy."
        ),
    }


def build_diagnostic_report(
    recording: ImuRecording,
    *,
    input_path: str | Path | None = None,
    event_configuration: EventDetectionConfig | None = None,
    intensity_bins: tuple[tuple[str, float, float | None], ...] = (),
    workflow_parameters: dict[str, Any] | None = None,
    uniform_tolerance: float = 0.01,
    gap_factor: float = 3.0,
) -> dict[str, Any]:
    """Build a reproducible diagnostic report without changing recording samples."""
    if not np.isfinite(uniform_tolerance) or uniform_tolerance < 0:
        raise ValueError("uniform_tolerance must be finite and non-negative")
    if not np.isfinite(gap_factor) or gap_factor <= 1:
        raise ValueError("gap_factor must be finite and greater than one")
    config = event_configuration or EventDetectionConfig()
    return _recording_report(
        recording,
        input_path=input_path,
        event_configuration=config,
        intensity_bins=intensity_bins,
        workflow_parameters=workflow_parameters or {},
        uniform_tolerance=uniform_tolerance,
        gap_factor=gap_factor,
    )


def build_input_diagnostic_report(
    path: str | Path,
    *,
    event_configuration: EventDetectionConfig | None = None,
    intensity_bins: tuple[tuple[str, float, float | None], ...] = (),
    uniform_tolerance: float = 0.01,
    gap_factor: float = 3.0,
) -> dict[str, Any]:
    """Diagnose a recording path, preserving parser failures in a shareable report."""
    from .csv_io import CsvFormatError
    from .recording_io import load_recording

    start = time.perf_counter()
    source = Path(path)
    try:
        recording = load_recording(source)
    except (CsvFormatError, OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        try:
            file_info = _file_information(source)
        except OSError:
            file_info = {
                "name": source.name,
                "size_bytes": None,
                "sha256": None,
                "sha256_status": "unavailable_file_read_failed",
            }
        return {
            "schema": "imu_analyzer_local_diagnostic",
            "schema_version": DIAGNOSTIC_SCHEMA_VERSION,
            "edition": {
                "name": "IMU Analyzer Local Validation Edition",
                "version": LOCAL_VALIDATION_EDITION,
            },
            "generated_at_utc": datetime.now(UTC).isoformat(),
            "status": "invalid_input",
            "software": report_metadata(),
            "runtime": {"python": sys.version, "operating_system": platform.platform()},
            "source_provenance": {
                "kind": "unspecified",
                "classification_basis": "recording could not be loaded; source metadata unavailable",
                "source_id": source.name,
                "declaration": None,
                "verification_basis": None,
                "verification_status": "not_assessed",
            },
            "input": {
                "file": file_info,
                "canonical_recording_fingerprint": None,
                "data_source_id": source.name,
            },
            "device_and_capture_configuration": None,
            "recording": None,
            "quality": {
                "status": "invalid_input",
                "validated_input_schema": False,
                "invalid_input_count": 1,
                "valid_six_axis_sample_values": None,
                "nonfinite_sample_count": None,
                "duplicate_timestamp_count": None,
                "sampling_intervals": None,
            },
            "analysis": None,
            "errors": [str(exc)],
            "warnings": [],
            "analysis_elapsed_s": time.perf_counter() - start,
            "interpretation_boundary": "No sample was repaired, synthesized, or analyzed after input validation failed.",
        }
    return build_diagnostic_report(
        recording,
        input_path=source,
        event_configuration=event_configuration,
        intensity_bins=intensity_bins,
        uniform_tolerance=uniform_tolerance,
        gap_factor=gap_factor,
    )


def format_diagnostic_report(report: dict[str, Any], output_format: DiagnosticFormat) -> str:
    """Format diagnostic content as strict JSON, Markdown, or a short copyable log."""
    data = to_json_data(report)
    if output_format == "json":
        return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if output_format not in {"markdown", "text"}:
        raise ValueError("format must be json, markdown or text")
    source = data["source_provenance"]
    input_file = data["input"]["file"]
    recording = data.get("recording")
    quality = data["quality"]
    analysis = data.get("analysis")
    lines = [
        "IMU Analyzer Local Validation Edition 0.1 — Diagnostic Summary",
        f"Status: {data['status']}",
        f"Software: {data['software']['software']['version']} | commit: {data['software']['build']['build_commit'] or 'unknown'}",
        f"Runtime: Python {platform.python_version()} | {platform.system()} {platform.release()}",
        f"Source kind: {source['kind']} | source: {source['source_id']}",
        f"Input: {input_file['name'] or '(in-memory)'} | SHA-256: {input_file['sha256'] or 'unavailable'}",
    ]
    if recording is not None:
        counts = recording["sample_counts"]
        lines.extend(
            [
                f"Samples: ACC {counts['acceleration']} | GYRO {counts['angular_velocity']} | TEMP {counts['temperature']}",
                f"Units: ACC {recording['acceleration_unit']} | GYRO {recording['angular_velocity_unit']}",
                (
                    f"Timeline: ACC [{recording['clock_relationship']['acceleration_start_s']:.6g}, "
                    f"{recording['clock_relationship']['acceleration_end_s']:.6g}] s | GYRO "
                    f"[{recording['clock_relationship']['angular_velocity_start_s']:.6g}, "
                    f"{recording['clock_relationship']['angular_velocity_end_s']:.6g}] s"
                ),
            ]
        )
        for name in ("acceleration", "angular_velocity"):
            sample = quality["sampling_intervals"][name]
            lines.append(
                f"Sampling {name}: {sample['nominal_rate_hz'] if sample['nominal_rate_hz'] is not None else 'n/a'} Hz; "
                f"median dt {sample['median_interval_s'] if sample['median_interval_s'] is not None else 'n/a'} s; "
                f"jitter {sample['relative_jitter'] if sample['relative_jitter'] is not None else 'n/a'}; "
                f"large intervals {sample['large_interval_count']}"
            )
    if analysis is not None:
        lines.append(f"Analysis time: {analysis['elapsed_s']:.6g} s")
        for sensor_name, result in analysis["events"].items():
            lines.append(
                f"Events {sensor_name}: {result['event_count'] if result['event_count'] is not None else 'unavailable'}"
            )
            for event in result.get("events", []):
                lines.append(
                    f"  {event['event_id']} {event['start_time_s']:.6g}–{event['end_time_s']:.6g} s; "
                    f"peak {event['dynamic_intensity']['peak_value']:.6g} {event['dynamic_intensity']['unit']}; "
                    f"waveform={event['waveform_type']['label']}; behavior={event['behavior_inference']['label']}"
                )
    if data["errors"]:
        lines.append("Errors:")
        lines.extend(f"  - {message}" for message in data["errors"])
    if data["warnings"]:
        lines.append("Warnings:")
        lines.extend(f"  - {message}" for message in data["warnings"])
    lines.append(
        "Boundary: software analysis only; simulated data does not establish real-device or real-world accuracy."
    )
    body = "\n".join(lines)
    if output_format == "text":
        return body + "\n"
    return (
        "# Diagnostic Summary\n\n```text\n"
        + body
        + "\n```\n\n"
        + (
            "Behavior inference remains `unknown` unless independently supported. "
            "Sampling gaps are candidates; exact lost samples are unknown without a device sequence.\n"
        )
    )


def write_diagnostic_report(
    path: str | Path,
    report: dict[str, Any],
    *,
    output_format: DiagnosticFormat,
    input_path: str | Path | None = None,
) -> None:
    """Write a new diagnostic report without overwriting input or existing files."""
    destination = Path(path)
    if input_path is not None and paths_refer_to_same_file(destination, input_path):
        raise ValueError("diagnostic output must not overwrite its input data")
    payload = format_diagnostic_report(report, output_format)
    try:
        with destination.open("x", encoding="utf-8", newline="") as stream:
            stream.write(payload)
    except FileExistsError as exc:
        raise ValueError(f"diagnostic output already exists: {destination}") from exc
    except OSError as exc:
        destination.unlink(missing_ok=True)
        raise ValueError(f"cannot write diagnostic report {destination}: {exc}") from exc
