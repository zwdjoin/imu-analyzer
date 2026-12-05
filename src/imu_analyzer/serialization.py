"""JSON conversion and export for analysis result dataclasses and NumPy arrays."""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import fields, is_dataclass
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import numpy as np

from .calibration import CalibrationBundle
from .models import SensorAxis

REPORT_SCHEMA_VERSION = 1
ANALYSIS_CONTRACT_VERSION = 1
_COMMIT_PATTERN = re.compile(r"^[0-9a-f]{40,64}$")


def _build_information() -> dict[str, Any]:
    """Report a build commit only when it is explicitly supplied or source is clean."""
    env_commit = os.environ.get("IMU_ANALYZER_BUILD_COMMIT") or os.environ.get("GITHUB_SHA")
    if env_commit and not _COMMIT_PATTERN.fullmatch(env_commit):
        env_commit = None
    project_root = Path(__file__).resolve().parents[2]
    source_commit: str | None = None
    source_clean: bool | None = None
    try:
        source_commit = subprocess.run(
            ["git", "-C", str(project_root), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
            timeout=1,
        ).stdout.strip()
        if not _COMMIT_PATTERN.fullmatch(source_commit):
            source_commit = None
        dirty = subprocess.run(
            ["git", "-C", str(project_root), "status", "--porcelain", "--", "src/imu_analyzer"],
            check=True,
            capture_output=True,
            text=True,
            timeout=1,
        ).stdout
        source_clean = not dirty.strip()
    except (OSError, subprocess.SubprocessError):
        source_clean = None
    build_commit = env_commit or (source_commit if source_clean else None)
    try:
        package_version = version("imu-analyzer")
    except PackageNotFoundError:
        package_version = "0.1.0"
    return {
        "package_version": package_version,
        "build_commit": build_commit,
        "build_commit_basis": (
            "IMU_ANALYZER_BUILD_COMMIT/GITHUB_SHA"
            if env_commit
            else "clean source worktree"
            if build_commit
            else "unknown; source worktree is dirty or Git metadata unavailable"
        ),
        "source_revision": source_commit,
        "source_tree_clean": source_clean,
    }


def report_metadata() -> dict[str, Any]:
    """Versions used to reproduce the interpretation and report structure."""
    build = _build_information()
    return {
        "software": {"name": "imu-analyzer", "version": build["package_version"]},
        "build": build,
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "analysis_contract_version": ANALYSIS_CONTRACT_VERSION,
    }


def recording_provenance_data(recording: Any) -> dict[str, Any]:
    """Serialize an explicit source claim without asserting it was independently audited."""
    return {
        "kind": recording.source_kind,
        "classification_basis": recording.source_classification_basis,
        "source_id": recording.source,
        "declaration": recording.source_declaration,
        "verification_basis": recording.source_verification_basis,
        "verification_status": (
            "recorded_not_independently_audited" if recording.source_kind == "measured" else "not_applicable"
        ),
    }


def paths_refer_to_same_file(left: str | Path, right: str | Path) -> bool:
    """Compare output paths while accounting for existing symlinks and aliases."""
    left_path, right_path = Path(left), Path(right)
    try:
        return left_path.samefile(right_path)
    except OSError:
        return left_path.resolve() == right_path.resolve()


def to_json_data(value: Any) -> Any:
    """Convert supported analysis values to finite JSON-compatible Python values."""
    if is_dataclass(value) and not isinstance(value, type):
        data = {field.name: to_json_data(getattr(value, field.name)) for field in fields(value)}
        for name in ("amplitude_unit", "psd_unit"):
            if hasattr(value, name):
                data[name] = to_json_data(getattr(value, name))
        return data
    if isinstance(value, np.ndarray):
        return to_json_data(value.tolist())
    if isinstance(value, np.generic):
        return to_json_data(value.item())
    if isinstance(value, dict):
        return {str(key): to_json_data(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_json_data(item) for item in value]
    if isinstance(value, float) and not np.isfinite(value):
        raise ValueError("analysis result contains a non-finite value that cannot be exported as JSON")
    return value


def write_json_report(path: str | Path, value: Any) -> None:
    """Write a UTF-8 JSON report, rejecting NaN/Infinity values."""
    payload = json.dumps(to_json_data(value), ensure_ascii=False, indent=2, allow_nan=False)
    Path(path).write_text(payload + "\n", encoding="utf-8")


def sensor_waveform(
    sensor: SensorAxis,
    start_s: float | None = None,
    end_s: float | None = None,
    *,
    component: str,
) -> dict[str, Any]:
    """Return selected samples with explicit provenance for an analysis report."""
    start = float(sensor.timestamps_s[0] if start_s is None else start_s)
    end = float(sensor.timestamps_s[-1] if end_s is None else end_s)
    if not np.isfinite([start, end]).all() or start > end:
        raise ValueError("waveform bounds must be finite and ordered")
    if start < sensor.timestamps_s[0] or end > sensor.timestamps_s[-1]:
        raise ValueError("waveform bounds are outside the sensor time range")
    selected = (sensor.timestamps_s >= start) & (sensor.timestamps_s <= end)
    if not selected.any():
        raise ValueError("waveform bounds contain no samples")
    return {
        "component": component,
        "unit": sensor.unit,
        "timestamps_s": sensor.timestamps_s[selected],
        "channels": {name: getattr(sensor, name)[selected] for name in "xyz"},
    }


def calibration_bundle_data(bundle: CalibrationBundle | None) -> dict[str, Any] | None:
    """Serialize exact user-supplied calibration values for reproducibility."""
    if bundle is None:
        return None

    def calibration_data(calibration: Any) -> dict[str, Any] | None:
        if calibration is None:
            return None
        return {
            "bias": calibration.bias,
            "transform": calibration.transform,
            "reference": calibration.reference,
            "input_unit": calibration.input_unit,
            "unit": calibration.output_unit,
            "temperature_coefficient": calibration.temperature_coefficient,
            "reference_temperature_c": calibration.reference_temperature_c,
        }

    return to_json_data(
        {
            "source": bundle.source,
            "acceleration": calibration_data(bundle.acceleration),
            "angular_velocity": calibration_data(bundle.angular_velocity),
            "static_acceleration_reference": bundle.static_acceleration_reference,
            "fit_diagnostics": bundle.fit_diagnostics,
        }
    )
