"""Strict CSV import/export for paired ACC/GYRO sample rows."""
from __future__ import annotations

import csv
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TextIO

import numpy as np

from .models import ImuRecording, RecordingKind, SensorAxis
from .temperature import TemperatureSeries


class CsvFormatError(ValueError):
    """A CSV file has an unsupported header or malformed row."""


def _number(value: float) -> str:
    return "0" if value == 0 else format(value, ".17g")


def _decimal_rows(acceleration: SensorAxis, angular_velocity: SensorAxis):
    index = 0
    while index < max(acceleration.sample_count, angular_velocity.sample_count):
        fields: list[str] = []
        for sensor in (acceleration, angular_velocity):
            if index >= sensor.sample_count:
                fields.extend(("", "", "", ""))
                continue
            fields.append(_number(float(sensor.timestamps_s[index])))
            fields.extend(_number(float(getattr(sensor, axis)[index])) for axis in ("x", "y", "z"))
        yield ",".join(fields)
        index += 1


REQUIRED_COLUMNS = ("acc_time_s", "acc_x", "acc_y", "acc_z", "gyro_time_s", "gyro_x", "gyro_y", "gyro_z")


def _read_metadata(path: Path) -> tuple[
    str, str, str, tuple[tuple[str, str], ...], RecordingKind, str | None, str | None,
    str, TemperatureSeries | None,
]:
    metadata_path = path.with_suffix(path.suffix + ".json")
    if not metadata_path.exists():
        return "m/s^2", "deg/s", str(path), (), "unspecified", None, None, "no sidecar", None
    try:
        data = json.loads(metadata_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise TypeError("metadata root must be a JSON object")
        acceleration_unit = data["acceleration_unit"]
        angular_unit = data["angular_velocity_unit"]
        source = data.get("source", str(path))
        raw_metadata = data.get("metadata", {})
        raw_kind = data.get("recording_kind")
        declaration = data.get("source_declaration")
        verification_basis = data.get("source_verification_basis")
        classification_basis = data.get("source_classification_basis")
        raw_temperature = data.get("temperature")
        raw_capture_log = data.get("capture_log")
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise CsvFormatError(f"invalid metadata sidecar {metadata_path}: {exc}") from exc
    if not isinstance(acceleration_unit, str) or not acceleration_unit.strip() or not isinstance(angular_unit, str) or not angular_unit.strip():
        raise CsvFormatError("sidecar sensor units must be non-empty strings")
    if not isinstance(source, str) or not source.strip() or not isinstance(raw_metadata, dict):
        raise CsvFormatError("sidecar source and metadata are invalid")
    kind = raw_kind if raw_kind is not None else (
        "simulated" if source.startswith("simulator:") else "unspecified"
    )
    if not isinstance(kind, str) or kind not in {"simulated", "measured", "unspecified"}:
        raise CsvFormatError("sidecar recording_kind must be simulated, measured or unspecified")
    if declaration is not None and (not isinstance(declaration, str) or not declaration.strip()):
        raise CsvFormatError("sidecar source_declaration must be a non-empty string or null")
    if verification_basis is not None and (
        not isinstance(verification_basis, str) or not verification_basis.strip()
    ):
        raise CsvFormatError("sidecar source_verification_basis must be a non-empty string or null")
    if classification_basis is not None and (
        not isinstance(classification_basis, str) or not classification_basis.strip()
    ):
        raise CsvFormatError("sidecar source_classification_basis must be a non-empty string or null")
    temperature = None
    if raw_temperature is not None:
        if not isinstance(raw_temperature, dict):
            raise CsvFormatError("sidecar temperature must be an object or null")
        try:
            temperature = TemperatureSeries(
                np.asarray(raw_temperature["timestamps_s"], dtype=np.float64),
                np.asarray(raw_temperature["temperature_c"], dtype=np.float64),
                raw_temperature["source"],
                raw_temperature["sha256"],
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise CsvFormatError(f"invalid sidecar temperature series: {exc}") from exc
    if raw_capture_log is not None:
        if not isinstance(raw_capture_log, dict) or set(raw_capture_log) != {"path", "sha256", "records"}:
            raise CsvFormatError("sidecar capture_log must contain path, sha256 and records")
        log_path = raw_capture_log["path"]
        digest = raw_capture_log["sha256"]
        records = raw_capture_log["records"]
        if (
            not isinstance(log_path, str) or not log_path.strip()
            or Path(log_path).name != log_path or "/" in log_path or "\\" in log_path
        ):
            raise CsvFormatError("sidecar capture_log path must be a sibling filename")
        if (
            not isinstance(digest, str) or len(digest) != 64
            or any(character not in "0123456789abcdef" for character in digest)
        ):
            raise CsvFormatError("sidecar capture_log sha256 must be lowercase hexadecimal")
        if not isinstance(records, int) or isinstance(records, bool) or records < 0:
            raise CsvFormatError("sidecar capture_log records must be a non-negative integer")
        log_status = "present_not_verified" if (metadata_path.parent / log_path).is_file() else "missing"
        raw_metadata["capture_log"] = json.dumps({
            "path": log_path,
            "sha256": digest,
            "records": records,
            "status": log_status,
        }, sort_keys=True, separators=(",", ":"))
    return (
        acceleration_unit,
        angular_unit,
        source,
        tuple(sorted((str(key), str(value)) for key, value in raw_metadata.items())),
        kind,
        declaration,
        verification_basis,
        classification_basis or (
            "legacy simulator: source prefix" if raw_kind is None and source.startswith("simulator:")
            else "no explicit source classification" if raw_kind is None
            else "explicit recording metadata"
        ),
        temperature,
    )


def _sensor_axis(times: list[float], channels: list[list[float]], unit: str, name: str) -> SensorAxis:
    try:
        return SensorAxis(np.asarray(times), *[np.asarray(values) for values in channels], unit)
    except ValueError as exc:
        raise CsvFormatError(f"invalid {name} samples: {exc}") from exc


def load_csv(source: str | Path) -> ImuRecording:
    """Load rows with independent ACC/GYRO clocks and explicit units."""
    path = Path(source)
    if path.suffix.lower() == ".txt":
        raise CsvFormatError(
            "unsupported .txt format: only the documented CSV schema is supported; "
            "no TXT layout is defined"
        )
    try:
        stream = path.open("r", encoding="utf-8-sig", newline="")
    except OSError as exc:
        raise CsvFormatError(f"cannot open CSV {path}: {exc}") from exc
    with stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames is None:
            raise CsvFormatError("CSV is empty or has no header")
        headers = [header.strip() for header in reader.fieldnames]
        if len(headers) != len(set(headers)):
            raise CsvFormatError("CSV contains duplicate column names")
        missing = [column for column in REQUIRED_COLUMNS if column not in headers]
        extras = [column for column in headers if column not in REQUIRED_COLUMNS]
        if missing or extras:
            details = []
            if missing:
                details.append(f"missing required columns: {', '.join(missing)}")
            if extras:
                details.append(f"unsupported columns: {', '.join(extras)}")
            raise CsvFormatError("; ".join(details))
        # Strip surrounding spaces while preserving deterministic column lookup.
        reader.fieldnames = headers
        acc_t: list[float] = []
        gyro_t: list[float] = []
        acc_channels = ([], [], [])
        gyro_channels = ([], [], [])
        for row in reader:
            row_number = reader.line_num
            if None in row or any(value is None for value in row.values()):
                raise CsvFormatError(f"row {row_number}: wrong number of columns")
            for sensor_name, time_column, channels, accumulator in (
                ("acceleration", "acc_time_s", ("acc_x", "acc_y", "acc_z"), (acc_t, acc_channels)),
                ("angular velocity", "gyro_time_s", ("gyro_x", "gyro_y", "gyro_z"), (gyro_t, gyro_channels)),
            ):
                time_text = row[time_column].strip()
                channel_text = [row[name].strip() for name in channels]
                if not time_text and all(not value for value in channel_text):
                    continue
                if not time_text or any(not value for value in channel_text):
                    raise CsvFormatError(f"row {row_number}: blank fields in {sensor_name} must be present as a complete group")
                try:
                    values = [float(time_text), *(float(value) for value in channel_text)]
                except ValueError as exc:
                    raise CsvFormatError(f"row {row_number}: expected numeric {sensor_name} samples: {exc}") from exc
                if not np.isfinite(values).all():
                    raise CsvFormatError(f"row {row_number}: {sensor_name} samples must be finite")
                accumulator[0].append(values[0])
                for index, value in enumerate(values[1:]):
                    accumulator[1][index].append(value)
        if not acc_t:
            raise CsvFormatError("CSV contains no data rows")

    (
        acc_unit, gyro_unit, recording_source, metadata, recording_kind,
        source_declaration, source_verification_basis, source_classification_basis, temperature,
    ) = _read_metadata(path)
    try:
        acceleration = _sensor_axis(acc_t, acc_channels, acc_unit, "acceleration")
        angular_velocity = _sensor_axis(gyro_t, gyro_channels, gyro_unit, "angular velocity")
    except ValueError as exc:
        raise CsvFormatError(str(exc)) from exc
    try:
        return ImuRecording(
            acceleration,
            angular_velocity,
            recording_source,
            metadata,
            temperature,
            recording_kind,
            source_declaration,
            source_verification_basis,
            source_classification_basis,
        )
    except (TypeError, ValueError) as exc:
        raise CsvFormatError(f"invalid recording provenance: {exc}") from exc


def _write_csv(stream: TextIO, recording: ImuRecording) -> None:
    stream.write(",".join(REQUIRED_COLUMNS) + "\n")
    acceleration = recording.acceleration
    angular_velocity = recording.angular_velocity
    stream.writelines(row + "\n" for row in _decimal_rows(acceleration, angular_velocity))


def save_csv(destination: str | Path, recording: ImuRecording) -> None:
    """Save independent sample clocks and a JSON sidecar with units/source."""
    path = Path(destination)
    metadata_path = path.with_suffix(path.suffix + ".json")
    try:
        csv_temporary: Path | None = None
        metadata_temporary: Path | None = None
        with NamedTemporaryFile(
            "w", encoding="utf-8", newline="", dir=path.parent, delete=False
        ) as stream:
            csv_temporary = Path(stream.name)
            _write_csv(stream, recording)
        document = {
            "schema_version": 2,
            "source": recording.source,
            "recording_kind": recording.source_kind,
            "source_declaration": recording.source_declaration,
            "source_verification_basis": recording.source_verification_basis,
            "source_classification_basis": recording.source_classification_basis,
            "acceleration_unit": recording.acceleration.unit,
            "angular_velocity_unit": recording.angular_velocity.unit,
            "metadata": dict(recording.metadata),
            "temperature": (
                {
                    "timestamps_s": recording.temperature.timestamps_s.tolist(),
                    "temperature_c": recording.temperature.temperature_c.tolist(),
                    "source": recording.temperature.source,
                    "sha256": recording.temperature.sha256,
                }
                if recording.temperature is not None
                else None
            ),
        }
        if len(document["metadata"]) != len(recording.metadata):
            raise ValueError("metadata keys must be unique")
        with NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            metadata_temporary = Path(stream.name)
            stream.write(json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        metadata_temporary.replace(metadata_path)
        csv_temporary.replace(path)
    except (OSError, TypeError, ValueError) as exc:
        for temporary in (locals().get("csv_temporary"), locals().get("metadata_temporary")):
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        if isinstance(exc, OSError):
            detail = f"cannot save recording to {path}: {exc}"
        else:
            detail = f"recording metadata cannot be encoded as JSON: {exc}"
        raise CsvFormatError(detail) from exc
