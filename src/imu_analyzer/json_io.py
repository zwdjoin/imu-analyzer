"""Versioned strict JSON interchange for complete IMU recordings."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from .models import ImuRecording, SensorAxis
from .temperature import TemperatureSeries

SCHEMA = "imu_analyzer_recording"
SCHEMA_VERSION = 1


class JsonRecordingError(ValueError):
    """The JSON document is not a supported, valid recording."""


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise JsonRecordingError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise JsonRecordingError(f"non-finite JSON number {value} is not allowed")


def _numeric_vector(value: Any, name: str) -> np.ndarray:
    if not isinstance(value, list) or not value:
        raise JsonRecordingError(f"{name} must be a non-empty JSON array of numbers")
    if any(not isinstance(item, (int, float)) or isinstance(item, bool) for item in value):
        raise JsonRecordingError(
            f"{name} must contain JSON numbers only (booleans and strings are invalid)"
        )
    try:
        return np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError, OverflowError) as exc:
        raise JsonRecordingError(f"{name} contains an invalid numeric value: {exc}") from exc


def _axis(data: Any, name: str) -> SensorAxis:
    required = {"timestamps_s", "x", "y", "z", "unit"}
    if not isinstance(data, dict) or set(data) != required:
        raise JsonRecordingError(f"{name} must contain exactly {sorted(required)}")
    if not isinstance(data["unit"], str) or not data["unit"].strip():
        raise JsonRecordingError(f"{name}.unit must be a non-empty string")
    try:
        return SensorAxis(
            _numeric_vector(data["timestamps_s"], f"{name}.timestamps_s"),
            _numeric_vector(data["x"], f"{name}.x"),
            _numeric_vector(data["y"], f"{name}.y"),
            _numeric_vector(data["z"], f"{name}.z"),
            data["unit"],
        )
    except (TypeError, ValueError) as exc:
        raise JsonRecordingError(f"invalid {name}: {exc}") from exc


def recording_to_data(recording: ImuRecording) -> dict[str, Any]:
    def axis_data(axis: SensorAxis) -> dict[str, Any]:
        return {
            "timestamps_s": axis.timestamps_s.tolist(),
            "x": axis.x.tolist(),
            "y": axis.y.tolist(),
            "z": axis.z.tolist(),
            "unit": axis.unit,
        }

    temperature = None
    if recording.temperature is not None:
        temperature = {
            "timestamps_s": recording.temperature.timestamps_s.tolist(),
            "temperature_c": recording.temperature.temperature_c.tolist(),
            "source": recording.temperature.source,
            "sha256": recording.temperature.sha256,
        }
    return {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "source": recording.source,
        "source_kind": recording.source_kind,
        "source_declaration": recording.source_declaration,
        "source_verification_basis": recording.source_verification_basis,
        "source_classification_basis": recording.source_classification_basis,
        "metadata": dict(recording.metadata),
        "acceleration": axis_data(recording.acceleration),
        "angular_velocity": axis_data(recording.angular_velocity),
        "temperature": temperature,
    }


def recording_from_data(data: Any) -> ImuRecording:
    expected = {
        "schema",
        "schema_version",
        "source",
        "source_kind",
        "source_declaration",
        "source_verification_basis",
        "source_classification_basis",
        "metadata",
        "acceleration",
        "angular_velocity",
        "temperature",
    }
    if not isinstance(data, dict) or set(data) != expected:
        raise JsonRecordingError(f"recording root must contain exactly {sorted(expected)}")
    if (
        data["schema"] != SCHEMA
        or not isinstance(data["schema_version"], int)
        or isinstance(data["schema_version"], bool)
        or data["schema_version"] != SCHEMA_VERSION
    ):
        raise JsonRecordingError(
            f"unsupported recording schema/version; expected {SCHEMA} v{SCHEMA_VERSION}"
        )
    if not isinstance(data["source"], str) or not data["source"].strip():
        raise JsonRecordingError("source must be a non-empty string")
    if not isinstance(data["source_kind"], str) or data["source_kind"] not in {
        "simulated",
        "measured",
        "unspecified",
    }:
        raise JsonRecordingError("source_kind must be simulated, measured or unspecified")
    for key in ("source_declaration", "source_verification_basis", "source_classification_basis"):
        value = data[key]
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise JsonRecordingError(f"{key} must be a non-empty string or null")
    metadata = data["metadata"]
    if not isinstance(metadata, dict) or any(
        not isinstance(key, str) or not isinstance(value, str) for key, value in metadata.items()
    ):
        raise JsonRecordingError("metadata must map strings to strings")
    temperature = None
    raw_temperature = data["temperature"]
    if raw_temperature is not None:
        required = {"timestamps_s", "temperature_c", "source", "sha256"}
        if not isinstance(raw_temperature, dict) or set(raw_temperature) != required:
            raise JsonRecordingError(f"temperature must contain exactly {sorted(required)}")
        try:
            temperature = TemperatureSeries(
                _numeric_vector(raw_temperature["timestamps_s"], "temperature.timestamps_s"),
                _numeric_vector(raw_temperature["temperature_c"], "temperature.temperature_c"),
                raw_temperature["source"],
                raw_temperature["sha256"],
            )
        except (TypeError, ValueError) as exc:
            raise JsonRecordingError(f"invalid temperature: {exc}") from exc
    try:
        return ImuRecording(
            acceleration=_axis(data["acceleration"], "acceleration"),
            angular_velocity=_axis(data["angular_velocity"], "angular_velocity"),
            source=data["source"],
            metadata=tuple(sorted(metadata.items())),
            temperature=temperature,
            source_kind=data["source_kind"],
            source_declaration=data["source_declaration"],
            source_verification_basis=data["source_verification_basis"],
            source_classification_basis=data["source_classification_basis"],
        )
    except (TypeError, ValueError) as exc:
        raise JsonRecordingError(f"invalid recording: {exc}") from exc


def load_json_recording(source: str | Path) -> ImuRecording:
    path = Path(source)
    try:
        data = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise JsonRecordingError(f"cannot read recording JSON {path}: {exc}") from exc
    return recording_from_data(data)


def save_json_recording(destination: str | Path, recording: ImuRecording) -> None:
    path = Path(destination)
    payload = (
        json.dumps(recording_to_data(recording), ensure_ascii=False, indent=2, allow_nan=False)
        + "\n"
    )
    try:
        with path.open("x", encoding="utf-8", newline="") as stream:
            stream.write(payload)
    except FileExistsError as exc:
        raise JsonRecordingError(f"recording output already exists: {path}") from exc
