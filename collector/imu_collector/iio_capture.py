"""Bounded C5 continuous capture orchestration for IIO buffers.

The read-only planner and the explicitly armed execution path are separate.
No module import, discovery, or plan operation writes sysfs or stops a service.
"""

import hashlib
import json
import logging
import math
import os
import re
import select
import shutil
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import _reject_constant, _validate_config_text
from .discovery import discover_devices
from .errors import CollectorError, ConfigurationError
from .iio_buffer import IioBatch, IioBufferError, IioGap, IioSample, IioScanLayout
from .recording import StreamingCsvRecording

_LOG = logging.getLogger("imu_collector.iio_capture")

_ALLOWED_KEYS = {
    "schema_version",
    "sysfs_root",
    "identity_profile",
    "hal_timeout_s",
    "output",
    "duration_s",
    "max_samples_per_sensor",
    "max_output_bytes",
    "batch_frames",
    "buffer_length",
    "watermark",
    "timestamp_unit",
    "devices",
    "tcp_host",
    "tcp_port",
    "device_id",
    "queue_max_batches",
    "queue_max_bytes",
    "reconnect_attempts",
    "reconnect_initial_s",
    "reconnect_max_s",
    "socket_timeout_s",
    "log_level",
}
_SENSORS = ("acceleration", "angular_velocity", "temperature")
_ASM330LHH_NAMES = {
    "acceleration": "asm330lhh_accel",
    "angular_velocity": "asm330lhh_gyro",
}
_ASM330LHH_DRIVER = "st_asm330lhh_i2c"
_GYRO_RAD_TO_DEG = 180.0 / math.pi
_AVAILABLE_RATE_KEYS = {
    "acceleration": ("in_accel_sampling_frequency_available", "sampling_frequency_available"),
    "angular_velocity": (
        "in_anglvel_sampling_frequency_available",
        "in_gyro_sampling_frequency_available",
        "sampling_frequency_available",
    ),
    "temperature": ("in_temp_sampling_frequency_available", "sampling_frequency_available"),
}
_CURRENT_RATE_KEYS = {
    "acceleration": ("in_accel_sampling_frequency", "sampling_frequency"),
    "angular_velocity": (
        "in_anglvel_sampling_frequency",
        "in_gyro_sampling_frequency",
        "sampling_frequency",
    ),
    "temperature": ("in_temp_sampling_frequency", "sampling_frequency"),
}
_CLOCK_ALIASES = {
    "monotonic": "CLOCK_MONOTONIC",
    "monotonic_raw": "CLOCK_MONOTONIC_RAW",
    "boottime": "CLOCK_BOOTTIME",
    "realtime": "CLOCK_REALTIME",
}


def _canonical_clock_id(value: str | None) -> str | None:
    if value is None:
        return None
    return _CLOCK_ALIASES.get(value.strip().casefold(), value.strip())


def _positive_number(value: object, name: str, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigurationError(f"{name} must be a number")
    result = float(value)
    if not math.isfinite(result) or result <= 0 or result > maximum:
        raise ConfigurationError(f"{name} must be finite and between 0 and {maximum}")
    return result


def _positive_integer(value: object, name: str, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
        raise ConfigurationError(f"{name} must be an integer between 1 and {maximum}")
    return value


def _rate(value: object, name: str) -> float:
    return _positive_number(value, name, 100_000.0)


@dataclass(frozen=True)
class IioTargetConfig:
    sensor: str
    device_path: str
    expected_frequency_hz: float
    clock_id_hint: str | None


@dataclass(frozen=True)
class IioCaptureConfig:
    config_path: Path
    sysfs_root: Path
    output: Path
    duration_s: float
    max_samples_per_sensor: int
    max_output_bytes: int
    batch_frames: int
    buffer_length: int
    watermark: int
    timestamp_unit: str
    targets: tuple[IioTargetConfig, ...]
    identity_profile: str | None
    hal_timeout_s: float
    tcp_host: str | None
    tcp_port: int | None
    device_id: str | None
    queue_max_batches: int
    queue_max_bytes: int
    reconnect_attempts: int
    reconnect_initial_s: float
    reconnect_max_s: float
    socket_timeout_s: float
    log_level: str


def load_iio_capture_config(
    path: Path,
    *,
    device_overrides: dict[str, str] | None = None,
    rate_overrides: dict[str, float] | None = None,
    output_override: Path | None = None,
    duration_override: float | None = None,
    buffer_length_override: int | None = None,
    watermark_override: int | None = None,
    tcp_host_override: str | None = None,
    tcp_port_override: int | None = None,
) -> IioCaptureConfig:
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)
    except (OSError, UnicodeError, ValueError) as exc:
        raise ConfigurationError(f"cannot read IIO buffer JSON config {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigurationError("IIO buffer config root must be an object")
    _validate_config_text(raw)
    unknown = set(raw) - _ALLOWED_KEYS
    if unknown:
        raise ConfigurationError(
            "unsupported IIO buffer config keys: " + ", ".join(sorted(unknown))
        )
    if raw.get("schema_version") != 1 or isinstance(raw.get("schema_version"), bool):
        raise ConfigurationError("schema_version must be integer 1")

    root_value = raw.get("sysfs_root", "/sys/bus/iio/devices")
    if not isinstance(root_value, str) or not root_value.strip():
        raise ConfigurationError("sysfs_root must be a non-empty path")
    sysfs_root = Path(root_value)
    if not sysfs_root.is_absolute():
        sysfs_root = path.parent / sysfs_root

    output_value = output_override if output_override is not None else raw.get("output")
    if not isinstance(output_value, (str, Path)) or not str(output_value).strip():
        raise ConfigurationError("output must be a non-empty path")
    output = Path(output_value)
    if not output.is_absolute():
        output = path.parent / output
    if output.suffix.lower() != ".csv":
        raise ConfigurationError(
            "continuous IIO output must use .csv for bounded streaming recording"
        )

    duration = _positive_number(
        duration_override if duration_override is not None else raw.get("duration_s", 60),
        "duration_s",
        3600,
    )
    max_samples = _positive_integer(
        raw.get("max_samples_per_sensor", 100_000), "max_samples_per_sensor", 1_000_000
    )
    max_bytes = _positive_integer(
        raw.get("max_output_bytes", 268_435_456), "max_output_bytes", 2_147_483_648
    )
    batch_frames = _positive_integer(raw.get("batch_frames", 16), "batch_frames", 256)
    buffer_length = _positive_integer(
        buffer_length_override
        if buffer_length_override is not None
        else raw.get("buffer_length", 512),
        "buffer_length",
        1_000_000,
    )
    watermark = _positive_integer(
        watermark_override if watermark_override is not None else raw.get("watermark", 128),
        "watermark",
        1_000_000,
    )
    if watermark > buffer_length:
        raise ConfigurationError("watermark must not exceed buffer_length")
    timestamp_unit = raw.get("timestamp_unit", "ns")
    if timestamp_unit != "ns":
        raise ConfigurationError(
            "C5 uses the Linux IIO timestamp ABI unit ns; unsupported override"
        )

    identity_profile = raw.get("identity_profile")
    if identity_profile not in (None, "asm330lhh_i2c"):
        raise ConfigurationError("identity_profile must be asm330lhh_i2c when specified")

    devices = raw.get("devices")
    if not isinstance(devices, dict):
        raise ConfigurationError("devices must be an object with explicit ACC/GYRO paths")
    device_overrides = device_overrides or {}
    resolved_overrides: dict[str, str] = {}
    if device_overrides:
        discovered = discover_devices(sysfs_root)
        for sensor, selector in device_overrides.items():
            if sensor not in _SENSORS or not isinstance(selector, str) or not selector.strip():
                raise ConfigurationError(f"invalid --device override for {sensor!r}")
            matches = [
                device
                for device in discovered
                if selector in (device.path, device.selector, device.name)
            ]
            if len(matches) != 1:
                raise ConfigurationError(
                    f"device override for {sensor} must identify exactly one discovered device; found {len(matches)}"
                )
            resolved_overrides[sensor] = matches[0].path
    rate_overrides = rate_overrides or {}
    required_sensors = {"acceleration", "angular_velocity"}
    if not required_sensors.issubset(devices) or set(devices) - set(_SENSORS):
        raise ConfigurationError(
            "devices must include acceleration and angular_velocity; temperature is optional"
        )
    targets = []
    for sensor in _SENSORS:
        item = devices.get(sensor)
        if item is None:
            continue
        if not isinstance(item, dict) or set(item) - {
            "path",
            "expected_sampling_frequency_hz",
            "clock_id",
        }:
            raise ConfigurationError(
                f"devices.{sensor} must contain only path, expected_sampling_frequency_hz, clock_id"
            )
        device_path = resolved_overrides.get(sensor, item.get("path"))
        if (
            not isinstance(device_path, str)
            or not device_path.strip()
            or not Path(device_path).is_absolute()
        ):
            raise ConfigurationError(
                f"devices.{sensor}.path must be an absolute path copied from current discovery"
            )
        expected = _rate(
            rate_overrides.get(sensor, item.get("expected_sampling_frequency_hz")),
            f"devices.{sensor}.expected_sampling_frequency_hz",
        )
        clock_id = item.get("clock_id")
        if clock_id is not None and (
            not isinstance(clock_id, str) or not clock_id.strip() or len(clock_id) > 128
        ):
            raise ConfigurationError(
                f"devices.{sensor}.clock_id must be a non-empty string when specified"
            )
        targets.append(IioTargetConfig(sensor, device_path, expected, clock_id))

    host = tcp_host_override if tcp_host_override is not None else raw.get("tcp_host")
    port = tcp_port_override if tcp_port_override is not None else raw.get("tcp_port")
    if host is not None and (not isinstance(host, str) or not host.strip()):
        raise ConfigurationError("tcp_host must be a non-empty string")
    if (host is None) != (port is None):
        raise ConfigurationError("tcp_host and tcp_port must be supplied together")
    if port is not None and (
        isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535
    ):
        raise ConfigurationError("tcp_port must be an integer between 1 and 65535")
    device_id = raw.get("device_id")
    if host is not None and (not isinstance(device_id, str) or not device_id.strip()):
        raise ConfigurationError("device_id is required when TCP streaming is configured")
    if (
        host is None
        and device_id is not None
        and (not isinstance(device_id, str) or not device_id.strip())
    ):
        raise ConfigurationError("device_id must be non-empty when specified")

    queue_batches = _positive_integer(raw.get("queue_max_batches", 128), "queue_max_batches", 4096)
    queue_bytes = _positive_integer(
        raw.get("queue_max_bytes", 4_194_304), "queue_max_bytes", 268_435_456
    )
    reconnect_attempts = raw.get("reconnect_attempts", 0)
    if (
        isinstance(reconnect_attempts, bool)
        or not isinstance(reconnect_attempts, int)
        or not 0 <= reconnect_attempts <= 20
    ):
        raise ConfigurationError("reconnect_attempts must be 0 or between 1 and 20")
    reconnect_initial = _positive_number(
        raw.get("reconnect_initial_s", 0.25), "reconnect_initial_s", 60
    )
    reconnect_max = _positive_number(raw.get("reconnect_max_s", 5.0), "reconnect_max_s", 300)
    if reconnect_max < reconnect_initial:
        raise ConfigurationError("reconnect_max_s must not be smaller than reconnect_initial_s")
    socket_timeout = _positive_number(raw.get("socket_timeout_s", 3.0), "socket_timeout_s", 120)
    log_level = raw.get("log_level", "INFO")
    if not isinstance(log_level, str) or log_level not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
        raise ConfigurationError("log_level must be DEBUG, INFO, WARNING or ERROR")

    return IioCaptureConfig(
        config_path=path,
        sysfs_root=sysfs_root,
        output=output,
        duration_s=duration,
        max_samples_per_sensor=max_samples,
        max_output_bytes=max_bytes,
        batch_frames=batch_frames,
        buffer_length=buffer_length,
        watermark=watermark,
        timestamp_unit=timestamp_unit,
        targets=tuple(targets),
        identity_profile=identity_profile,
        hal_timeout_s=_positive_number(raw.get("hal_timeout_s", 8.0), "hal_timeout_s", 60),
        tcp_host=host,
        tcp_port=port,
        device_id=device_id,
        queue_max_batches=queue_batches,
        queue_max_bytes=queue_bytes,
        reconnect_attempts=reconnect_attempts,
        reconnect_initial_s=reconnect_initial,
        reconnect_max_s=reconnect_max,
        socket_timeout_s=socket_timeout,
        log_level=log_level,
    )


def _finite_attribute(value: str | None, *, name: str) -> float | None:
    if value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise CollectorError(f"{name} is not numeric") from exc
    if not math.isfinite(result):
        raise CollectorError(f"{name} is not finite")
    return result


def _read_discovered_numeric_attribute(
    path: str | None, *, name: str, blockers: list[str]
) -> float | None:
    if path is None:
        return None
    try:
        value = Path(path).read_text(encoding="ascii").strip()
    except (OSError, UnicodeError) as exc:
        blockers.append(f"{name}: cannot read discovered sysfs attribute: {exc}")
        return None
    try:
        return _finite_attribute(value, name=name)
    except CollectorError as exc:
        blockers.append(str(exc))
        return None


def _available_rates(value: str | None) -> list[float]:
    if not value:
        return []
    items = re.findall(r"(?<![A-Za-z0-9_.+-])[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", value)
    rates = []
    for item in items:
        try:
            parsed = float(item)
        except ValueError:
            continue
        if math.isfinite(parsed) and parsed > 0:
            rates.append(parsed)
    return rates


def _select_target_devices(config: IioCaptureConfig) -> tuple[list[dict[str, Any]], list[str]]:
    """Build explicit desired scan layouts from current read-only discovery."""
    discovered = discover_devices(config.sysfs_root)
    targets_by_path: dict[str, dict[str, Any]] = {}
    blockers: list[str] = []
    for target in config.targets:
        matches = [
            device
            for device in discovered
            if target.device_path in (device.path, device.selector, device.name)
        ]
        if len(matches) != 1:
            blockers.append(f"{target.sensor}: selector matched {len(matches)} devices")
            continue
        device = matches[0]
        if "mirror" in (device.name or "").casefold() or "mirror" in device.path.casefold():
            blockers.append(f"{target.sensor}: mirror device selection is forbidden")
            continue
        if device.errors:
            blockers.extend(f"{target.sensor}: {error}" for error in device.errors)
        if device.path not in targets_by_path:
            targets_by_path[device.path] = {
                "path": device.path,
                "device_name": device.name,
                "devnode": f"/dev/{device.selector}",
                "channels": set(),
                "units": {},
                "source_units": {},
                "channel_scale_paths": {},
                "scale_offset": {},
                "source_scale_offset": {},
                "unit_conversion": {},
                "requested_frequency_hz": {},
                "effective_frequency_hz": {},
                "sampling_frequency_available": {},
                "clock_id": None,
                "timestamp_unit": config.timestamp_unit,
                "length": config.buffer_length,
                "watermark": config.watermark,
                "device_info": device,
                "sensor_roles": set(),
            }
        item = targets_by_path[device.path]
        item["sensor_roles"].add(target.sensor)
        item["requested_frequency_hz"][target.sensor] = target.expected_frequency_hz
        current_frequency = _finite_attribute(
            device.sampling_frequency.get(target.sensor),
            name=f"{target.sensor} sampling_frequency",
        )
        item["effective_frequency_hz"][target.sensor] = current_frequency
        if current_frequency is None or not math.isclose(
            current_frequency, target.expected_frequency_hz, rel_tol=0.001, abs_tol=0.001
        ):
            blockers.append(
                f"{target.sensor}: expected read-back {target.expected_frequency_hz:g} Hz, observed {current_frequency!r}; no ODR write is permitted"
            )
        available_raw = next(
            (
                device.attributes.get(key)
                for key in _AVAILABLE_RATE_KEYS[target.sensor]
                if device.attributes.get(key)
            ),
            None,
        )
        available = _available_rates(available_raw)
        item["sampling_frequency_available"][target.sensor] = available
        if not available or not any(
            math.isclose(value, target.expected_frequency_hz, rel_tol=0.001, abs_tol=0.001)
            for value in available
        ):
            blockers.append(
                f"{target.sensor}: requested/expected ODR is not confirmed in sampling_frequency_available"
            )

        clock_readback = device.attributes.get("current_timestamp_clock")
        if (
            target.clock_id_hint
            and clock_readback
            and _canonical_clock_id(target.clock_id_hint) != _canonical_clock_id(clock_readback)
        ):
            blockers.append(
                f"{target.sensor}: configured timestamp clock disagrees with sysfs read-back"
            )
        clock_id = _canonical_clock_id(clock_readback or target.clock_id_hint) or "unknown"
        if item["clock_id"] is not None and item["clock_id"] != clock_id:
            blockers.append(
                f"{target.sensor}: one IIO device reported conflicting timestamp clock declarations"
            )
        item["clock_id"] = clock_id

        if target.sensor == "acceleration":
            channels = device.channels.get(target.sensor, {})
            required_axes = {"x", "y", "z"}
            if set(channels) != required_axes:
                blockers.append("acceleration: complete XYZ raw channels are required")
            else:
                for channel in channels.values():
                    name = Path(channel.raw_path).name.removesuffix("_raw")
                    item["channels"].add(name)
                    item["units"][name] = channel.unit
                    item["source_units"][name] = channel.unit
                    item["channel_scale_paths"][name] = {
                        "scale": channel.scale_path,
                        "offset": channel.offset_path,
                    }
                    scale = _read_discovered_numeric_attribute(
                        channel.scale_path, name=f"{name} scale", blockers=blockers
                    )
                    offset = (
                        _read_discovered_numeric_attribute(
                            channel.offset_path, name=f"{name} offset", blockers=blockers
                        )
                        if channel.offset_path
                        else 0.0
                    )
                    if scale is None or scale == 0 or channel.unit != "m/s^2":
                        blockers.append(f"{name}: valid scale and m/s^2 unit are required")
                    item["scale_offset"][name] = [scale, offset or 0.0]
                    item["source_scale_offset"][name] = [scale, offset or 0.0]
                    item["unit_conversion"][name] = {
                        "from": channel.unit,
                        "to": "m/s^2",
                        "factor": 1.0,
                    }
        elif target.sensor == "angular_velocity":
            channels = device.channels.get(target.sensor, {})
            if set(channels) != {"x", "y", "z"}:
                blockers.append("angular_velocity: complete XYZ raw channels are required")
            else:
                for channel in channels.values():
                    name = Path(channel.raw_path).name.removesuffix("_raw")
                    item["channels"].add(name)
                    item["units"][name] = "deg/s" if channel.unit == "rad/s" else channel.unit
                    item["source_units"][name] = channel.unit
                    item["channel_scale_paths"][name] = {
                        "scale": channel.scale_path,
                        "offset": channel.offset_path,
                    }
                    scale = _read_discovered_numeric_attribute(
                        channel.scale_path, name=f"{name} scale", blockers=blockers
                    )
                    offset = (
                        _read_discovered_numeric_attribute(
                            channel.offset_path, name=f"{name} offset", blockers=blockers
                        )
                        if channel.offset_path
                        else 0.0
                    )
                    if scale is None or scale == 0 or channel.unit != "rad/s":
                        blockers.append(
                            f"{name}: valid rad/s scale is required before conversion to deg/s"
                        )
                    item["scale_offset"][name] = [
                        (scale * _GYRO_RAD_TO_DEG) if scale is not None else None,
                        offset or 0.0,
                    ]
                    item["source_scale_offset"][name] = [scale, offset or 0.0]
                    item["unit_conversion"][name] = {
                        "from": channel.unit,
                        "to": "deg/s",
                        "factor": _GYRO_RAD_TO_DEG,
                    }
        else:
            temperature = device.temperature
            if temperature is None:
                blockers.append("temperature: selected device does not expose in_temp raw")
            else:
                name = Path(temperature.raw_path).name.removesuffix("_raw")
                item["channels"].add(name)
                item["units"][name] = "degC"
                item["source_units"][name] = "degC"
                item["channel_scale_paths"][name] = {
                    "scale": temperature.scale_path,
                    "offset": temperature.offset_path,
                }
                scale = _read_discovered_numeric_attribute(
                    temperature.scale_path, name=f"{name} scale", blockers=blockers
                )
                offset = (
                    _read_discovered_numeric_attribute(
                        temperature.offset_path, name=f"{name} offset", blockers=blockers
                    )
                    if temperature.offset_path
                    else 0.0
                )
                if scale is None or scale == 0:
                    blockers.append("temperature: valid scale is required for degC conversion")
                item["scale_offset"][name] = [scale, offset or 0.0]
                item["source_scale_offset"][name] = [scale, offset or 0.0]
                item["unit_conversion"][name] = {"from": "degC", "to": "degC", "factor": 1.0}

    result = []
    for item in targets_by_path.values():
        device = item.pop("device_info")
        item["device_attributes"] = dict(device.attributes)
        item["device_selector"] = device.selector
        channels = set(item["channels"])
        channels.add("in_timestamp")
        if "in_timestamp" not in device.scan_elements:
            blockers.append(f"{device.selector}: no in_timestamp scan element is exposed")
        try:
            layout = IioScanLayout.from_device_info(
                device,
                timestamp_unit=item["timestamp_unit"],
                clock_id=item["clock_id"],
                enabled_channel_names=channels,
            )
        except IioBufferError as exc:
            blockers.append(f"{device.selector}: scan layout cannot be planned: {exc}")
            layout = None
        item["channels"] = sorted(channels)
        item["sensor_roles"] = sorted(item["sensor_roles"])
        if layout is not None:
            item["scan_frame_bytes"] = layout.frame_size
            item["scan_layout"] = [
                {
                    "name": channel.name,
                    "index": channel.index,
                    "offset": channel.byte_offset,
                    "size_bytes": channel.scan_type.storage_bytes,
                    "endianness": channel.scan_type.endianness,
                    "signed": channel.scan_type.signed,
                    "real_bits": channel.scan_type.real_bits,
                    "storage_bits": channel.scan_type.storage_bits,
                    "shift": channel.scan_type.shift,
                }
                for channel in layout.channels
            ]
        result.append(item)
    if len({item["path"] for item in result}) != len(result):
        blockers.append("duplicate IIO target paths are not allowed")
    return result, blockers


def build_plan_spec(config: IioCaptureConfig) -> dict[str, Any]:
    targets, blockers = _select_target_devices(config)
    return {
        "schema_version": 1,
        "operation": "iio_buffer_capture",
        "read_only_planning": True,
        "source_kind": "unspecified",
        "sysfs_root": str(config.sysfs_root),
        "devices": targets,
        "duration_s": config.duration_s,
        "max_samples_per_sensor": config.max_samples_per_sensor,
        "max_output_bytes": config.max_output_bytes,
        "batch_frames": config.batch_frames,
        "output": str(config.output),
        "network": {
            "tcp_host": config.tcp_host,
            "tcp_port": config.tcp_port,
            "device_id": config.device_id,
        },
        "execution_blockers": blockers,
        "hardware_writes": [
            "scan_elements/*_en (selected channels)",
            "buffer/length",
            "buffer/watermark",
            "buffer/enable",
        ],
        "not_written": ["sampling_frequency", "scale", "offset", "driver/device-tree settings"],
    }


def build_lifecycle_request(config: IioCaptureConfig) -> dict[str, Any]:
    """Map the read-only discovery plan to the guarded lifecycle contract."""
    from .iio_lifecycle import IioOwnershipError, resolve_iio_identity

    targets, blockers = _select_target_devices(config)
    identities = {}
    for target in targets:
        path = Path(target["path"])
        try:
            identity = resolve_iio_identity(path)
        except IioOwnershipError as exc:
            blockers.append(str(exc))
            continue
        if identity["name"] != target["device_name"]:
            blockers.append(f"{path.name}: IIO sensor name changed during discovery")
        identities[target["path"]] = identity

    asm330lhh = config.identity_profile == "asm330lhh_i2c" or any(
        identity["driver"] == _ASM330LHH_DRIVER for identity in identities.values()
    )
    if asm330lhh:
        for target in targets:
            identity = identities.get(target["path"])
            if identity is None:
                continue
            if identity["driver"] != _ASM330LHH_DRIVER:
                blockers.append(f"{target['path']}: expected driver {_ASM330LHH_DRIVER}")
            for role in target["sensor_roles"]:
                expected_name = _ASM330LHH_NAMES.get(role)
                if expected_name is not None and identity["name"] != expected_name:
                    blockers.append(
                        f"{target['path']}: expected {role} sensor name {expected_name}"
                    )
        if len({identity["parent"] for identity in identities.values()}) > 1:
            blockers.append("ASM330LHH roles must share the same physical I2C parent")
    if blockers:
        raise ConfigurationError("IIO capture plan is blocked: " + "; ".join(blockers))

    devices = []
    for target in targets:
        path = Path(target["path"])
        identity = identities[target["path"]]
        scale_offset_paths = {}
        for channel in target["channels"]:
            if channel == "in_timestamp":
                continue
            # Paths are taken from read-only discovery, never inferred from a
            # numbered device selector.
            paths = target["channel_scale_paths"].get(channel)
            if not paths or paths.get("scale") is None:
                blockers.append(f"{path.name}: no readable scale path for {channel}")
                continue
            scale_offset_paths[channel] = paths
        if blockers:
            continue
        roles = target["sensor_roles"]
        requested_frequencies = list(target["requested_frequency_hz"].values())
        effective_frequencies = list(target["effective_frequency_hz"].values())
        if len(set(requested_frequencies)) != 1:
            blockers.append(
                f"{path.name}: one IIO device cannot be assigned conflicting requested rates"
            )
            continue
        if len(set(effective_frequencies)) != 1:
            blockers.append(f"{path.name}: one IIO device reports conflicting effective rates")
            continue
        rate_pairs = []
        for role in roles:
            current_path = next(
                (key for key in _CURRENT_RATE_KEYS[role] if key in target["device_attributes"]),
                None,
            )
            available_path = next(
                (key for key in _AVAILABLE_RATE_KEYS[role] if key in target["device_attributes"]),
                None,
            )
            if current_path is None or available_path is None:
                blockers.append(
                    f"{path.name}: {role} effective/available sampling-rate attribute pair is missing"
                )
                continue
            rate_pairs.append((current_path, available_path))
        if not rate_pairs:
            blockers.append(f"{path.name}: no effective/available sampling-rate pair is available")
            continue
        if len(set(rate_pairs)) != 1:
            blockers.append(
                f"{path.name}: C5 cannot safely attest different per-sensor sampling-rate attribute pairs on one IIO device"
            )
            continue
        rate_path, available_path = rate_pairs[0]
        rate_attributes = sorted({attribute for pair in rate_pairs for attribute in pair})
        devices.append(
            {
                "path": target["path"],
                "device_name": target["device_name"],
                "expected_driver": identity["driver"],
                "expected_parent": identity["parent"],
                "channels": target["channels"],
                "length": target["length"],
                "watermark": target["watermark"],
                "timestamp_unit": target["timestamp_unit"],
                "clock_id": target["clock_id"],
                "units": target["source_units"],
                "scale_offset_paths": scale_offset_paths,
                "requested_frequency_hz": requested_frequencies[0],
                "effective_frequency_hz": effective_frequencies[0],
                "sampling_frequency_path": rate_path,
                "sampling_frequency_available_path": available_path,
                "rate_attributes": rate_attributes,
                "frames_per_batch": config.batch_frames,
            }
        )
    if blockers:
        raise ConfigurationError("IIO capture plan is blocked: " + "; ".join(blockers))
    return {"schema_version": 1, "sysfs_root": str(config.sysfs_root), "devices": devices}


def make_lifecycle(config: IioCaptureConfig, *, ops=None, hal=None):
    """Create an injectable lifecycle; real operation stays behind the CLI arm."""
    from .iio_lifecycle import IioBufferLifecycle, LocalIioLifecycleOps, select_hal_controller

    return IioBufferLifecycle(
        build_lifecycle_request(config),
        ops=ops or LocalIioLifecycleOps(),
        hal=hal if hal is not None else select_hal_controller(timeout_s=config.hal_timeout_s),
    )


def _operation_plan(config: IioCaptureConfig, lifecycle) -> dict[str, Any]:
    request_snapshot = lifecycle.plan_dict()
    parent = config.output.parent
    nearest_parent = parent
    while not nearest_parent.exists() and nearest_parent != nearest_parent.parent:
        nearest_parent = nearest_parent.parent
    try:
        free_bytes = shutil.disk_usage(nearest_parent).free
        directory_writable = os.access(nearest_parent, os.W_OK)
        output_error = None
    except OSError as exc:
        free_bytes = None
        directory_writable = False
        output_error = str(exc)
    output_exists = os.path.lexists(config.output)
    sidecar_exists = os.path.lexists(
        config.output.with_suffix(config.output.suffix + ".metadata.json")
    )
    output_blockers = []
    if output_exists or sidecar_exists:
        output_blockers.append("output or metadata already exists; refusing overwrite")
    if free_bytes is None or free_bytes < config.max_output_bytes:
        output_blockers.append(
            "insufficient or unknown free space for configured maximum output bytes"
        )
    if not directory_writable:
        output_blockers.append("nearest existing output directory is not writable")
    complete = {
        "schema_version": 1,
        "operation": "iio_buffer_capture",
        "lifecycle": request_snapshot,
        "capture": {
            "duration_s": config.duration_s,
            "max_samples_per_sensor": config.max_samples_per_sensor,
            "max_output_bytes": config.max_output_bytes,
            "batch_frames": config.batch_frames,
            "output": str(config.output),
            "tcp_host": config.tcp_host,
            "tcp_port": config.tcp_port,
            "queue_max_batches": config.queue_max_batches,
            "queue_max_bytes": config.queue_max_bytes,
            "output_preflight": {
                "parent": str(parent),
                "nearest_existing_directory": str(nearest_parent),
                "directory_exists": parent.exists(),
                "directory_writable": directory_writable,
                "free_bytes": free_bytes,
                "required_free_bytes": config.max_output_bytes,
                "output_exists": output_exists,
                "sidecar_exists": sidecar_exists,
                "error": output_error,
                "blockers": output_blockers,
            },
        },
    }
    # The displayed plan keeps the live output preflight for auditability, but
    # transient filesystem observations (free space, writability and existing
    # output files) are rechecked immediately before any capture side effect.
    # They are not operator-approved operation settings and must not make a
    # confirmed digest change while the operator is reviewing the plan.
    approval = {
        "schema_version": complete["schema_version"],
        "operation": complete["operation"],
        "lifecycle": complete["lifecycle"],
        "capture": {
            key: value for key, value in complete["capture"].items() if key != "output_preflight"
        },
    }
    canonical = json.dumps(
        approval, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")
    complete["plan_sha256"] = hashlib.sha256(canonical).hexdigest()
    return complete


def _capture_metadata(config: IioCaptureConfig, plan: dict[str, Any]) -> dict[str, Any]:
    from . import __version__
    from .build_info import BUILD_COMMIT

    return {
        "collector_version": __version__,
        "collector_build_commit": BUILD_COMMIT,
        "provider": "iio_buffer",
        "source": {
            "kind": "measured",
            "declaration": "IIO kernel buffer; data not yet independently hardware-validated",
        },
        "devices": plan["devices"],
        "configuration_snapshot": {
            "requested_configuration": {
                "duration_s": config.duration_s,
                "buffer_length": config.buffer_length,
                "watermark": config.watermark,
            },
            "effective_configuration": {
                "sampling_frequency_hz": {
                    item["device_name"]: item["effective_frequency_hz"] for item in plan["devices"]
                }
            },
        },
        "output_limit_bytes": config.max_output_bytes,
        "timestamp_semantics": "raw Linux IIO scan timestamp with declared clock domain; host read times remain separate",
        "started_utc": datetime.now(timezone.utc).isoformat(),  # noqa: UP017 - Python 3.10 compatibility
        "clock_relationship": {
            "declared_clock_ids": {
                item["device_name"]: item["attributes"]["layout"]["clock_id"]
                for item in plan["devices"]
            },
            "same_declared_clock_domain": len(
                {item["attributes"]["layout"]["clock_id"] for item in plan["devices"]}
            )
            == 1,
            "synchronization_inferred": False,
        },
    }


def _with_gyro_degrees(sample: IioSample) -> IioSample:
    if sample.sensor != "angular_velocity" or sample.unit != "rad/s":
        return sample
    return IioSample(
        sample.sensor,
        sample.sequence,
        sample.sensor_timestamp_ns,
        sample.sensor_clock,
        sample.raw,
        {
            axis: (value * _GYRO_RAD_TO_DEG if value is not None else None)
            for axis, value in sample.physical.items()
        },
        "deg/s",
        sample.host_read_start_monotonic_ns,
        sample.host_read_end_monotonic_ns,
        sample.host_observed_monotonic_ns,
    )


def _enforce_sample_limit(
    batch: IioBatch,
    samples_by_sensor: dict[str, int],
    max_samples_per_sensor: int,
) -> IioBatch:
    """Keep each sensor under its configured cap and report intentionally omitted rows."""
    accepted = []
    gaps = list(batch.gaps)
    batch_counts: dict[str, int] = {}
    for sample in batch.samples:
        count = samples_by_sensor.get(sample.sensor, 0) + batch_counts.get(sample.sensor, 0)
        if count >= max_samples_per_sensor:
            gaps.append(
                IioGap(
                    sample.sensor,
                    sample.sequence,
                    sample.sensor_timestamp_ns,
                    "capture_sample_limit",
                    sample.sensor_clock,
                    sample.host_observed_monotonic_ns,
                )
            )
            continue
        accepted.append(sample)
        batch_counts[sample.sensor] = batch_counts.get(sample.sensor, 0) + 1
    return IioBatch(batch.first_scan_sequence, batch.scan_count, tuple(accepted), tuple(gaps))


def _tcp_sender(config: IioCaptureConfig, plan: dict[str, Any], *, source_kind: str = "measured"):
    if config.tcp_host is None:
        return None
    from imu_wire.protocol import StreamSpec

    from .reliable_stream import ReliableCollectorSender
    from .tcp_client import CollectorTcpClient

    streams = []
    stream_ids = {"acceleration": 1, "angular_velocity": 2, "temperature": 3}
    unit_by_sensor = {}
    clock_by_sensor = {}
    layout_targets, blockers = _select_target_devices(config)
    if blockers:
        raise ConfigurationError("cannot declare TCP streams: " + "; ".join(blockers))
    for target in layout_targets:
        for channel in target["scan_layout"]:
            name = channel["name"]
            if name == "in_timestamp":
                continue
            if name.startswith("in_accel_"):
                sensor = "acceleration"
                unit = "m/s^2"
                axes = ("x", "y", "z")
            elif name.startswith(("in_anglvel_", "in_gyro_")):
                sensor = "angular_velocity"
                unit = "deg/s"
                axes = ("x", "y", "z")
            elif name.startswith("in_temp"):
                sensor = "temperature"
                unit = "degC"
                axes = ("value",)
            else:
                continue
            unit_by_sensor[sensor] = unit
            clock_by_sensor[sensor] = target["clock_id"]
    for sensor, stream_id in stream_ids.items():
        if sensor in unit_by_sensor:
            axes = ("x", "y", "z") if sensor != "temperature" else ("value",)
            streams.append(
                StreamSpec(
                    stream_id,
                    sensor,
                    axes,
                    unit_by_sensor[sensor],
                    clock_by_sensor[sensor],
                    (1 << len(axes)) - 1,
                    "sensor",
                )
            )
    client_args = {
        "device_id": config.device_id,
        "streams": tuple(streams),
        "source_kind": source_kind,
        "source_declaration": (
            "synthetic IIO fixture" if source_kind == "simulated" else "IIO kernel buffer capture"
        ),
        "source_verification_basis": (
            None
            if source_kind == "simulated"
            else "selected IIO device identity, effective rate readback and kernel scan timestamp were recorded; sample accuracy is unvalidated"
        ),
        "device_metadata": {
            "provider": "iio_buffer",
            "collector_instance_id": uuid.uuid4().hex,
            "devices": plan["devices"],
        },
        "connect_timeout_s": config.socket_timeout_s,
        "socket_timeout_s": config.socket_timeout_s,
    }

    def factory():
        return CollectorTcpClient(config.tcp_host, config.tcp_port, **client_args)

    encoder = factory()
    return ReliableCollectorSender(
        factory,
        encoder,
        max_batches=config.queue_max_batches,
        max_bytes=config.queue_max_bytes,
        max_reconnect_attempts=config.reconnect_attempts,
        reconnect_initial_s=config.reconnect_initial_s,
        reconnect_max_s=config.reconnect_max_s,
    )


def execute_capture(
    config: IioCaptureConfig,
    expected_plan_sha256: str,
    *,
    lifecycle=None,
    poller_factory=select.poll,
    monotonic=time.monotonic,
    recording_factory=StreamingCsvRecording,
    stop_requested: Callable[[], bool] = lambda: False,
) -> dict[str, Any]:
    """Run explicitly armed capture with bounded duration, samples and file size."""
    from .iio_lifecycle import IioStopRequested

    lifecycle = lifecycle or make_lifecycle(config)
    plan = lifecycle.plan_dict()
    operation_plan = _operation_plan(config, lifecycle)
    if expected_plan_sha256 != operation_plan["plan_sha256"]:
        raise ConfigurationError(
            "capture configuration or IIO state differs from the displayed plan"
        )
    if plan.get("execution_blockers"):
        raise ConfigurationError("plan has blockers: " + "; ".join(plan["execution_blockers"]))
    output_preflight = operation_plan["capture"]["output_preflight"]
    if output_preflight["blockers"]:
        raise ConfigurationError(
            "output preflight failed: " + "; ".join(output_preflight["blockers"])
        )
    try:
        config.output.parent.mkdir(parents=True, exist_ok=True)
        free_bytes = shutil.disk_usage(config.output.parent).free
    except OSError as exc:
        raise ConfigurationError(f"cannot prepare capture output directory: {exc}") from exc
    if free_bytes < config.max_output_bytes:
        raise ConfigurationError("output free space fell below the planned capture limit")
    if stop_requested():
        return {
            "result": "interrupted",
            "source_kind": "measured",
            "samples": {},
            "gaps": {},
            "files": None,
            "diagnostics": {"capture_status": "partial_interrupted", "stop_reason": "SIGTERM"},
        }
    journal = []
    providers = []
    sender = _tcp_sender(config, plan)
    recording = None
    recovery_errors = []
    primary_error = None
    setup_interrupted = False
    samples_by_sensor: dict[str, int] = {}
    gaps_by_sensor: dict[str, int] = {}
    deadline = monotonic() + config.duration_s
    try:
        # The user confirms the complete operation digest (including output and
        # limits). The lifecycle then independently enforces its hardware-state
        # digest before any side effect.
        opened = lifecycle.apply(
            lifecycle.plan_sha256, journal.append, stop_requested=stop_requested
        )
        providers = [entry[2] for entry in opened]
        for provider in providers:
            provider.start()
        metadata = _capture_metadata(config, plan)
        recording = recording_factory(
            config.output, metadata, max_data_bytes=config.max_output_bytes
        )
        poller = poller_factory()
        active = {provider.fileno: provider for provider in providers}
        for fd in active:
            poller.register(fd, select.POLLIN | select.POLLERR | select.POLLHUP)
        if sender is not None:
            sender.start()
        capture_sensors = {target.sensor for target in config.targets}
        while not stop_requested() and monotonic() < deadline and active:
            remaining = max(0.0, deadline - monotonic())
            ready = poller.poll(max(1, int(min(remaining, 0.5) * 1000)))
            for fd, event in ready:
                if stop_requested():
                    break
                provider = active.get(fd)
                if provider is None:
                    continue
                if event & (select.POLLERR | select.POLLHUP):
                    raise IioBufferError(f"IIO device fd {fd} reported poll event {event}")
                try:
                    batch = provider.read_batch(config.batch_frames)
                except TimeoutError:
                    continue
                if batch is None:
                    raise IioBufferError(f"IIO device fd {fd} reached end of stream")
                transformed_samples = tuple(_with_gyro_degrees(sample) for sample in batch.samples)
                transformed = IioBatch(
                    batch.first_scan_sequence, batch.scan_count, transformed_samples, batch.gaps
                )
                transformed = _enforce_sample_limit(
                    transformed, samples_by_sensor, config.max_samples_per_sensor
                )
                for sample in transformed.samples:
                    recording.write_sample(sample)
                    samples_by_sensor[sample.sensor] = samples_by_sensor.get(sample.sensor, 0) + 1
                for gap in transformed.gaps:
                    recording.write_gap(gap)
                    gaps_by_sensor[gap.sensor] = gaps_by_sensor.get(gap.sensor, 0) + 1
                if sender is not None:
                    sender.submit(transformed)
                provider_sensors = {
                    channel.sensor
                    for channel in provider.layout.channels
                    if channel.sensor in capture_sensors
                }
                if provider_sensors and all(
                    samples_by_sensor.get(sensor, 0) >= config.max_samples_per_sensor
                    for sensor in provider_sensors
                ):
                    try:
                        poller.unregister(fd)
                    except (KeyError, OSError, ValueError):
                        pass
                    del active[fd]
                    provider.stop()
        if not stop_requested() and not {"acceleration", "angular_velocity"}.issubset(
            samples_by_sensor
        ):
            raise CollectorError("IIO capture ended without samples from both ACC and GYRO")
        diagnostics = {
            "devices": {provider.source: provider.diagnostics for provider in providers},
            "sample_counts": samples_by_sensor,
            "gap_counts": gaps_by_sensor,
            "lifecycle_journal": journal,
            "network": sender.snapshot() if sender is not None else None,
        }
    except IioStopRequested:
        setup_interrupted = True
        diagnostics = {
            "sample_counts": samples_by_sensor,
            "gap_counts": gaps_by_sensor,
            "lifecycle_journal": journal,
        }
    except BaseException as exc:  # noqa: BLE001 - restore owned hardware state on every exit
        primary_error = exc
        diagnostics = {
            "sample_counts": samples_by_sensor,
            "gap_counts": gaps_by_sensor,
            "lifecycle_journal": journal,
            "error": f"{type(exc).__name__}: {exc}",
        }
    finally:
        for provider in providers:
            try:
                provider.stop()
            except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001 - close other providers
                diagnostics.setdefault("cleanup_errors", []).append(
                    f"provider {provider.source}: {type(exc).__name__}: {exc}"
                )
                if primary_error is None:
                    primary_error = exc
            try:
                terminal_gaps = provider.terminal_gaps
                if terminal_gaps:
                    for gap in terminal_gaps:
                        if recording is not None:
                            recording.write_gap(gap)
                        gaps_by_sensor[gap.sensor] = gaps_by_sensor.get(gap.sensor, 0) + 1
                    if sender is not None:
                        sender.submit(IioBatch(0, 0, (), terminal_gaps))
            except Exception as exc:  # noqa: BLE001 - preserve cleanup after recording/send errors
                diagnostics.setdefault("cleanup_errors", []).append(
                    f"terminal gaps {provider.source}: {exc}"
                )
                if primary_error is None:
                    primary_error = exc
        if sender is not None:
            try:
                status = sender.finish(timeout_s=max(15.0, config.socket_timeout_s * 4))
                diagnostics["network"] = status
                if status["state"] == "failed" and primary_error is None:
                    primary_error = CollectorError(
                        f"TCP sender failed: {status.get('last_error') or 'unknown'}"
                    )
            except Exception as exc:  # noqa: BLE001 - finish transport after provider closure
                diagnostics.setdefault("cleanup_errors", []).append(f"sender: {exc}")
                if primary_error is None:
                    primary_error = exc
        try:
            recovery_errors = lifecycle.restore(journal.append)
        except Exception as exc:  # noqa: BLE001 - keep recovery failure in the sidecar
            recovery_errors = [f"{type(exc).__name__}: {exc}"]
        interrupted = setup_interrupted or stop_requested()
        if interrupted:
            diagnostics["stop_reason"] = "SIGTERM"
        if primary_error is not None or recovery_errors:
            diagnostics["capture_status"] = "partial_failed"
        elif interrupted:
            diagnostics["capture_status"] = "partial_interrupted"
        else:
            diagnostics["capture_status"] = "complete"
        diagnostics["lifecycle_recovery_errors"] = recovery_errors
        if recording is not None:
            diagnostics["ended_utc"] = datetime.now(timezone.utc).isoformat()  # noqa: UP017 - Python 3.10 compatibility
            try:
                files = recording.finalize(diagnostics)
            except Exception as exc:  # noqa: BLE001 - report finalization failure after restoration
                if primary_error is None:
                    primary_error = exc
        else:
            files = None
    if recovery_errors:
        detail = "IIO resource restoration failed: " + "; ".join(recovery_errors)
        if isinstance(primary_error, KeyboardInterrupt):
            raise primary_error from CollectorError(detail)
        if primary_error is not None:
            detail += f" (capture error: {primary_error})"
        raise CollectorError(detail) from primary_error
    if primary_error is not None:
        if isinstance(primary_error, (KeyboardInterrupt, SystemExit)):
            raise primary_error
        if isinstance(primary_error, CollectorError):
            raise primary_error
        raise CollectorError(f"IIO capture failed: {primary_error}") from primary_error
    return {
        "result": "interrupted" if interrupted else "ok",
        "source_kind": "measured",
        "samples": samples_by_sensor,
        "gaps": gaps_by_sensor,
        "files": files,
        "diagnostics": diagnostics,
    }
