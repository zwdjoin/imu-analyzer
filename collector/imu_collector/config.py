"""Strict JSON configuration for C1 sysfs polling."""

import json
import math
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .errors import ConfigurationError

_ALLOWED_KEYS = {
    "schema_version",
    "sysfs_root",
    "output",
    "format",
    "poll_interval_s",
    "duration_s",
    "max_samples_per_sensor",
    "primary_device_paths",
    "require_temperature",
    "log_level",
    "server_host",
    "server_port",
    "device_id",
    "source_kind",
    "status_file",
    "queue_max_batches",
    "queue_max_bytes",
    "reconnect_attempts",
    "reconnect_initial_s",
    "reconnect_max_s",
    "socket_timeout_s",
    "capture_context",
}

_CAPTURE_CONTEXT_KEYS = {"experiment_label", "installation_orientation"}

# Use explicit block ranges for scripts that were added after some supported Python
# runtimes' Unicode database version. Name markers below cover assigned characters
# outside these ranges and make detection resilient to newer Unicode releases.
_CJK_SCRIPT_RANGES = (
    (0x2E80, 0x2FFF),  # CJK radicals, strokes and description characters
    (0x3000, 0x303F),  # CJK symbols and punctuation
    (0x3040, 0x309F),  # Hiragana
    (0x30A0, 0x30FF),  # Katakana
    (0x3100, 0x312F),  # Bopomofo
    (0x31A0, 0x31BF),  # Bopomofo Extended
    (0x31C0, 0x31EF),  # CJK strokes
    (0x31F0, 0x31FF),  # Katakana Phonetic Extensions
    (0x3200, 0x33FF),  # Enclosed CJK and CJK compatibility characters
    (0x3400, 0x4DBF),  # CJK Unified Ideographs Extension A
    (0x4E00, 0x9FFF),  # CJK Unified Ideographs
    (0xA000, 0xA4CF),  # Yi syllables and radicals
    (0xA960, 0xA97F),  # Hangul Jamo Extended-A
    (0xAC00, 0xD7AF),  # Hangul Syllables
    (0xD7B0, 0xD7FF),  # Hangul Jamo Extended-B
    (0xF900, 0xFAFF),  # CJK Compatibility Ideographs
    (0xFF65, 0xFF9F),  # Halfwidth Katakana
    (0x17000, 0x18CFF),  # Tangut, Tangut components and Khitan Small Script
    (0x1AFF0, 0x1AFFF),  # Kana Extended-B
    (0x1B000, 0x1B12F),  # Kana supplements
    (0x1B170, 0x1B2FF),  # Nushu
    (0x20000, 0x323AF),  # CJK Unified Ideographs Extensions B through H
    (0x2F800, 0x2FA1F),  # CJK Compatibility Ideographs Supplement
)
_CJK_UNICODE_NAME_MARKERS = (
    "CJK",
    "IDEOGRAPHIC",
    "HIRAGANA",
    "KATAKANA",
    "HANGUL",
    "BOPOMOFO",
    "YI SYLLABLE",
    "YI RADICAL",
    "TANGUT",
    "KHITAN SMALL SCRIPT",
    "NUSHU",
)


@dataclass(frozen=True)
class CollectorConfig:
    sysfs_root: Path
    output: Path | None
    output_format: str
    poll_interval_s: float
    duration_s: float
    max_samples_per_sensor: int
    primary_device_paths: dict[str, str]
    require_temperature: bool
    log_level: str
    server_host: str | None
    server_port: int | None
    device_id: str | None
    source_kind: str
    status_file: Path | None
    queue_max_batches: int
    queue_max_bytes: int
    reconnect_attempts: int
    reconnect_initial_s: float
    reconnect_max_s: float
    socket_timeout_s: float
    capture_context: dict[str, str]


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON number {value!r} is not allowed")


def _contains_cjk_text(value: str) -> bool:
    for character in value:
        codepoint = ord(character)
        if any(start <= codepoint <= end for start, end in _CJK_SCRIPT_RANGES):
            return True
        name = unicodedata.name(character, "").upper()
        if (
            any(marker in name for marker in _CJK_UNICODE_NAME_MARKERS)
            or ("FULLWIDTH" in name and unicodedata.category(character).startswith("P"))
        ):
            return True
    return False


def _validate_config_text(value: Any, path: str = "$") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if _contains_cjk_text(key):
                raise ConfigurationError(
                    f"{path} contains a CJK key; use English configuration keys"
                )
            _validate_config_text(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _validate_config_text(item, f"{path}[{index}]")
    elif isinstance(value, str) and _contains_cjk_text(value):
        raise ConfigurationError(
            f"{path} contains CJK text; use English text in JSON configuration files"
        )


def _finite_positive(value: Any, name: str, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigurationError(f"{name} must be a number")
    result = float(value)
    if not math.isfinite(result) or result <= 0 or result > maximum:
        raise ConfigurationError(f"{name} must be finite and between 0 and {maximum}")
    return result


def load_config(path: Path, *, require_output: bool = True) -> CollectorConfig:
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)
    except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as exc:
        raise ConfigurationError(f"cannot read JSON config {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigurationError("config root must be a JSON object")
    _validate_config_text(raw)
    unknown = sorted(set(raw) - _ALLOWED_KEYS)
    if unknown:
        raise ConfigurationError("unsupported config keys: {}".format(", ".join(unknown)))
    if raw.get("schema_version") != 1 or isinstance(raw.get("schema_version"), bool):
        raise ConfigurationError("schema_version must be integer 1")
    output_format = raw.get("format", "json")
    if output_format not in ("json", "csv"):
        raise ConfigurationError("format must be json or csv")
    output_value = raw.get("output")
    if output_value is None and not require_output:
        output = None
    elif not isinstance(output_value, str) or not output_value.strip():
        raise ConfigurationError("output must be a non-empty path")
    else:
        output = Path(output_value)
        if not output.is_absolute():
            output = path.parent / output
    root_value = raw.get("sysfs_root", "/sys/bus/iio/devices")
    if not isinstance(root_value, str) or not root_value.strip():
        raise ConfigurationError("sysfs_root must be a non-empty path")
    sysfs_root = Path(root_value)
    if not sysfs_root.is_absolute():
        sysfs_root = path.parent / sysfs_root
    primary_paths = raw.get("primary_device_paths")
    if not isinstance(primary_paths, dict):
        raise ConfigurationError(
            "primary_device_paths must explicitly select the observed primary devices"
        )
    if (
        not isinstance(primary_paths.get("acceleration"), str)
        or not primary_paths["acceleration"].strip()
    ):
        raise ConfigurationError("primary_device_paths.acceleration is required")
    if (
        not isinstance(primary_paths.get("angular_velocity"), str)
        or not primary_paths["angular_velocity"].strip()
    ):
        raise ConfigurationError("primary_device_paths.angular_velocity is required")
    allowed_roles = {"acceleration", "angular_velocity", "temperature"}
    if set(primary_paths) - allowed_roles:
        raise ConfigurationError("primary_device_paths contains an unsupported sensor role")
    for sensor_path in primary_paths.values():
        if not Path(sensor_path).is_absolute():
            raise ConfigurationError(
                "primary_device_paths must contain absolute paths copied from inspect"
            )
    require_temperature = raw.get("require_temperature", False)
    if not isinstance(require_temperature, bool):
        raise ConfigurationError("require_temperature must be true or false")
    if require_temperature and "temperature" not in primary_paths:
        raise ConfigurationError(
            "temperature is required but no primary temperature device path is configured"
        )
    capture_context = raw.get("capture_context", {})
    if not isinstance(capture_context, dict) or set(capture_context) - _CAPTURE_CONTEXT_KEYS:
        raise ConfigurationError(
            "capture_context may contain only experiment_label and installation_orientation"
        )
    for key, value in capture_context.items():
        if not isinstance(value, str) or not value.strip() or len(value) > 128:
            raise ConfigurationError(f"capture_context.{key} must contain 1 to 128 characters")
    max_samples = raw.get("max_samples_per_sensor", 10000)
    if (
        isinstance(max_samples, bool)
        or not isinstance(max_samples, int)
        or not 1 <= max_samples <= 50000
    ):
        raise ConfigurationError("max_samples_per_sensor must be an integer between 1 and 50000")
    log_level = raw.get("log_level", "INFO")
    if not isinstance(log_level, str) or log_level.upper() not in (
        "DEBUG",
        "INFO",
        "WARNING",
        "ERROR",
    ):
        raise ConfigurationError("log_level must be DEBUG, INFO, WARNING or ERROR")
    server_host = raw.get("server_host")
    if server_host is not None and (not isinstance(server_host, str) or not server_host.strip()):
        raise ConfigurationError("server_host must be a non-empty hostname or IP address")
    server_port = raw.get("server_port")
    if server_port is not None and (
        isinstance(server_port, bool) or not isinstance(server_port, int) or not 1 <= server_port <= 65535
    ):
        raise ConfigurationError("server_port must be an integer between 1 and 65535")
    device_id = raw.get("device_id")
    if device_id is not None and (
        not isinstance(device_id, str) or not device_id.strip() or len(device_id) > 128
    ):
        raise ConfigurationError("device_id must contain 1 to 128 characters")
    source_kind = raw.get("source_kind", "unspecified")
    if source_kind not in ("unspecified", "simulated"):
        raise ConfigurationError("source_kind must be unspecified or simulated")
    status_value = raw.get("status_file")
    if status_value is not None and (not isinstance(status_value, str) or not status_value.strip()):
        raise ConfigurationError("status_file must be a non-empty path")
    status_file = None
    if status_value is not None:
        status_file = Path(status_value)
        if not status_file.is_absolute():
            status_file = path.parent / status_file
    queue_batches = raw.get("queue_max_batches", 128)
    if isinstance(queue_batches, bool) or not isinstance(queue_batches, int) or not 1 <= queue_batches <= 4096:
        raise ConfigurationError("queue_max_batches must be between 1 and 4096")
    queue_bytes = raw.get("queue_max_bytes", 4 * 1024 * 1024)
    if isinstance(queue_bytes, bool) or not isinstance(queue_bytes, int) or not 1024 <= queue_bytes <= 64 * 1024 * 1024:
        raise ConfigurationError("queue_max_bytes must be between 1024 and 67108864")
    reconnect_attempts = raw.get("reconnect_attempts", 0)
    if isinstance(reconnect_attempts, bool) or not isinstance(reconnect_attempts, int) or not 0 <= reconnect_attempts <= 20:
        raise ConfigurationError("reconnect_attempts must be 0 (unlimited) or between 1 and 20")
    reconnect_initial_s = _finite_positive(raw.get("reconnect_initial_s", 0.25), "reconnect_initial_s", 60.0)
    reconnect_max_s = _finite_positive(raw.get("reconnect_max_s", 5.0), "reconnect_max_s", 300.0)
    if reconnect_max_s < reconnect_initial_s:
        raise ConfigurationError("reconnect_max_s must be >= reconnect_initial_s")
    socket_timeout_s = _finite_positive(raw.get("socket_timeout_s", 3.0), "socket_timeout_s", 60.0)
    return CollectorConfig(
        sysfs_root=sysfs_root,
        output=output,
        output_format=output_format,
        poll_interval_s=_finite_positive(raw.get("poll_interval_s", 0.1), "poll_interval_s", 60.0),
        duration_s=_finite_positive(raw.get("duration_s", 10.0), "duration_s", 86400.0),
        max_samples_per_sensor=max_samples,
        primary_device_paths={key: str(value) for key, value in primary_paths.items()},
        require_temperature=require_temperature,
        log_level=log_level.upper(),
        server_host=server_host,
        server_port=server_port,
        device_id=device_id,
        source_kind=source_kind,
        status_file=status_file,
        queue_max_batches=queue_batches,
        queue_max_bytes=queue_bytes,
        reconnect_attempts=reconnect_attempts,
        reconnect_initial_s=reconnect_initial_s,
        reconnect_max_s=reconnect_max_s,
        socket_timeout_s=socket_timeout_s,
        capture_context=dict(capture_context),
    )
