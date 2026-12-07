"""Read-only, bounded sysfs polling. No IIO buffer is opened or changed."""

import itertools
import math
import os
import re
import time
from pathlib import Path
from typing import Any

from . import __version__
from .build_info import BUILD_COMMIT
from .config import CollectorConfig
from .discovery import discover_devices
from .errors import CaptureError, DiscoveryError
from .models import ChannelInfo, DeviceInfo, GapRecord, SensorSample

_INTEGER = re.compile(r"^[+-]?[0-9]+$")
_SENSOR_ORDER = ("acceleration", "angular_velocity", "temperature")


def _read_text(path: Path) -> str:
    return path.read_text(encoding="ascii").strip()


def _float_attribute(path: str | None, default: float | None = None) -> tuple[float | None, str]:
    if path is None:
        return default, "not_exposed"
    try:
        value = float(_read_text(Path(path)))
    except (OSError, UnicodeError, ValueError) as exc:
        return None, f"unreadable:{exc.__class__.__name__}"
    if not math.isfinite(value):
        return None, "invalid_non_finite"
    return value, "observed"


def _channel_snapshot(channel: ChannelInfo) -> dict[str, Any]:
    scale, scale_status = _float_attribute(channel.scale_path)
    offset, offset_status = _float_attribute(channel.offset_path, default=0.0)
    if scale is not None and scale == 0:
        scale_status = "invalid_zero"
        scale = None
    if offset is not None and offset_status == "not_exposed":
        offset_status = "not_exposed_zero_used"
    return {
        "raw_path": channel.raw_path,
        "scale_path": channel.scale_path,
        "scale": scale,
        "scale_status": scale_status,
        "offset_path": channel.offset_path,
        "offset": offset,
        "offset_status": offset_status,
        "unit": channel.unit,
        "raw_access": channel.raw_access.__dict__,
    }


def _device_by_primary_path(
    devices: list[DeviceInfo],
    sensor: str,
    selected_path: str | None,
) -> DeviceInfo | None:
    if selected_path is None:
        return None
    requested = os.path.normpath(selected_path)
    matches = []
    for device in devices:
        same_path = os.path.normpath(device.path) == requested
        try:
            same_real_path = os.path.realpath(device.path) == os.path.realpath(requested)
        except OSError:
            same_real_path = False
        has_sensor = (
            bool(device.channels.get(sensor))
            if sensor != "temperature"
            else device.temperature is not None
        )
        if has_sensor and (same_path or same_real_path):
            matches.append(device)
    if len(matches) != 1:
        raise DiscoveryError(
            f"configured primary {sensor} path is absent or ambiguous: {selected_path}"
        )
    device = matches[0]
    mirror_markers = ((device.name or "") + " " + Path(device.path).resolve().as_posix()).casefold()
    if "mirror" in mirror_markers:
        raise DiscoveryError(f"refusing a device named as a mirror: {device.name}")
    return device


def resolve_primary_devices(
    config: CollectorConfig,
) -> tuple[dict[str, DeviceInfo | None], list[DeviceInfo]]:
    devices = discover_devices(config.sysfs_root)
    selected: dict[str, DeviceInfo | None] = {}
    for sensor in _SENSOR_ORDER:
        path = config.primary_device_paths.get(sensor)
        device = _device_by_primary_path(devices, sensor, path)
        selected[sensor] = device
    if config.require_temperature and selected["temperature"] is None:
        raise DiscoveryError(
            "temperature is required but no selected temperature device was discovered"
        )
    return selected, devices


def _read_integer(path: str) -> int:
    text = _read_text(Path(path))
    if not _INTEGER.fullmatch(text):
        raise ValueError("raw value is not a base-10 integer")
    return int(text, 10)


def _roles_channels(device: DeviceInfo, sensor: str) -> list[tuple[str, ChannelInfo]]:
    if sensor == "temperature":
        if device.temperature is None:
            raise CaptureError("selected device has no temperature raw channel")
        return [("", device.temperature)]
    channels = device.channels.get(sensor, {})
    if set(channels) != {"x", "y", "z"}:
        raise CaptureError(f"selected {sensor} device does not expose complete XYZ raw channels")
    return [(axis, channels[axis]) for axis in ("x", "y", "z")]


def capture_metadata(
    config: CollectorConfig,
    selected: dict[str, DeviceInfo | None],
    *,
    source_kind: str = "unspecified",
) -> dict[str, Any]:
    device_info: dict[str, Any] = {}
    transform_snapshot: dict[str, Any] = {}
    for sensor, device in selected.items():
        if device is None:
            device_info[sensor] = None
            transform_snapshot[sensor] = None
            continue
        device_info[sensor] = device.to_dict()
        items = _roles_channels(device, sensor)
        transform_snapshot[sensor] = {
            axis or "value": _channel_snapshot(channel) for axis, channel in items
        }
    return {
        "schema_version": 1,
        "collector_version": __version__,
        "collector_build_commit": BUILD_COMMIT,
        "source": {
            "kind": source_kind,
            "declaration": "sysfs polling; device identity and physical origin are not independently authenticated",
            "verification_basis": "not available in C1",
        },
        "sequence_policy": {
            "source": "host poll attempt order, independent per sensor",
            "is_sensor_hardware_sequence": False,
        },
        "clock_policy": {
            "sensor_timestamp": "unavailable for sysfs raw polling; never synthesized",
            "host_observation_clock": "time.monotonic_ns",
            "host_wall_clock": "UTC metadata only",
        },
        "devices": device_info,
        "configuration_snapshot": {
            "provider": "sysfs_polling",
            "poll_interval_requested_s": config.poll_interval_s,
            "duration_requested_s": config.duration_s,
            "max_samples_per_sensor": config.max_samples_per_sensor,
            "primary_device_paths": dict(config.primary_device_paths),
            "require_temperature": config.require_temperature,
            "capture_context": dict(config.capture_context),
            "requested_hardware_configuration": "none; Collector C1 performs no sysfs writes",
            "effective_configuration": {
                "sampling_frequency": {
                    key: device.sampling_frequency.get(key) if device else None
                    for key, device in selected.items()
                },
                "scale_offset_by_sensor_axis": transform_snapshot,
            },
        },
    }


class SysfsPollingProvider:
    """Poll explicitly selected primary sysfs channels with bounded samples."""

    def __init__(self, config: CollectorConfig, *, source_kind: str = "unspecified") -> None:
        if source_kind not in ("unspecified", "simulated"):
            raise ValueError("source_kind must be unspecified or simulated")
        self.config = config
        self.source_kind = source_kind
        self.selected, self.devices = resolve_primary_devices(config)
        self.metadata = capture_metadata(config, self.selected, source_kind=source_kind)
        self._last_observed_ns: dict[str, int | None] = {name: None for name in _SENSOR_ORDER}
        self._sequences: dict[str, int] = {name: 0 for name in _SENSOR_ORDER}
        self._attempts: dict[str, int] = {name: 0 for name in _SENSOR_ORDER}
        self._sample_times: dict[str, list[int]] = {name: [] for name in _SENSOR_ORDER}
        self._read_durations_ns: dict[str, list[int]] = {name: [] for name in _SENSOR_ORDER}
        self._gap_counts: dict[str, int] = {name: 0 for name in _SENSOR_ORDER}
        self._gap_reason_counts: dict[str, dict[str, int]] = {name: {} for name in _SENSOR_ORDER}
        self._warnings: list[str] = []
        for sensor, device in self.selected.items():
            if device is not None:
                for _, channel in _roles_channels(device, sensor):
                    if not channel.raw_access.readable:
                        raise DiscoveryError(
                            f"selected {sensor} raw path is not readable: {channel.raw_path}"
                        )

    def active_sensors(self) -> list[str]:
        return [sensor for sensor in _SENSOR_ORDER if self.selected[sensor] is not None]

    def can_read_more(self, sensor: str) -> bool:
        return (
            self.selected[sensor] is not None
            and self._attempts[sensor] < self.config.max_samples_per_sensor
        )

    def _record_gap(self, sensor: str, reason: str) -> None:
        self._gap_counts[sensor] += 1
        reasons = self._gap_reason_counts[sensor]
        if reason in reasons or len(reasons) < 16:
            reasons[reason] = reasons.get(reason, 0) + 1
        else:
            reasons["other_unlisted_errors"] = reasons.get("other_unlisted_errors", 0) + 1

    def sample_attempt(self, sensor: str) -> tuple[SensorSample | None, GapRecord | None]:
        device = self.selected[sensor]
        if device is None:
            return None, None
        sequence = self._sequences[sensor]
        self._sequences[sensor] += 1
        self._attempts[sensor] += 1
        group_start = time.monotonic_ns()
        raw_values: dict[str, int] = {}
        physical_values: dict[str, float | None] = {}
        unit: str | None = None
        errors: list[str] = []
        duration_total = 0
        channels = _roles_channels(device, sensor)
        snapshots = self.metadata["configuration_snapshot"]["effective_configuration"][
            "scale_offset_by_sensor_axis"
        ][sensor]
        for axis, channel in channels:
            axis_name = axis or "value"
            read_start = time.monotonic_ns()
            try:
                if not channel.raw_access.readable:
                    raise PermissionError("raw sysfs path is not readable")
                raw = _read_integer(channel.raw_path)
            except (OSError, UnicodeError, ValueError, PermissionError) as exc:
                errors.append(f"{axis_name}: {exc.__class__.__name__}: {exc}")
                duration_total += max(0, time.monotonic_ns() - read_start)
                continue
            read_end = time.monotonic_ns()
            duration_total += max(0, read_end - read_start)
            raw_values[axis_name] = raw
            snapshot = snapshots[axis_name]
            scale = snapshot.get("scale")
            offset = snapshot.get("offset")
            if scale is None or offset is None:
                physical_values[axis_name] = None
                self._warnings.append(
                    "{} {} physical conversion unavailable ({}/{})".format(
                        sensor,
                        axis_name,
                        snapshot.get("scale_status"),
                        snapshot.get("offset_status"),
                    )
                )
            else:
                try:
                    physical = (raw + offset) * scale
                except OverflowError:
                    errors.append(f"{axis_name}: converted value overflowed")
                    continue
                if not math.isfinite(physical):
                    errors.append(f"{axis_name}: converted value is non-finite")
                    continue
                physical_values[axis_name] = physical
            unit = channel.unit
        group_end = time.monotonic_ns()
        observed = group_start + ((group_end - group_start) // 2)
        self._read_durations_ns[sensor].append(duration_total)
        if errors:
            reason = "; ".join(errors)
            self._record_gap(sensor, reason)
            return None, GapRecord(sensor, sequence, observed, reason)
        expected_keys = {axis or "value" for axis, _ in channels}
        if set(raw_values) != expected_keys:
            reason = "incomplete sensor sample"
            self._record_gap(sensor, reason)
            return None, GapRecord(sensor, sequence, observed, reason)
        previous = self._last_observed_ns[sensor]
        if previous is not None and observed <= previous:
            reason = "host monotonic observation timestamp did not increase"
            self._record_gap(sensor, reason)
            return None, GapRecord(
                sensor, sequence, observed, reason
            )
        self._last_observed_ns[sensor] = observed
        self._sample_times[sensor].append(observed)
        return SensorSample(
            sensor=sensor,
            sequence=sequence,
            sensor_timestamp_ns=None,
            sensor_clock="unavailable_sysfs_raw",
            host_read_start_monotonic_ns=group_start,
            host_read_end_monotonic_ns=group_end,
            host_observed_monotonic_ns=observed,
            raw=raw_values,
            physical=physical_values,
            unit=unit,
        ), None

    def diagnostics(self) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for sensor in _SENSOR_ORDER:
            times = self._sample_times[sensor]
            intervals = [
                (right - left) / 1_000_000_000.0 for left, right in itertools.pairwise(times)
            ]
            mean_interval = sum(intervals) / len(intervals) if intervals else None
            variance = (
                sum((value - mean_interval) ** 2 for value in intervals) / len(intervals)
                if intervals and mean_interval is not None
                else None
            )
            durations = self._read_durations_ns[sensor]
            abnormal = 0
            if intervals:
                abnormal = sum(
                    1
                    for value in intervals
                    if value > self.config.poll_interval_s * 2.0
                    or value < self.config.poll_interval_s * 0.25
                )
            result[sensor] = {
                "attempts": self._attempts[sensor],
                "samples": len(times),
                "gaps": self._gap_counts[sensor],
                "read_error_reasons": dict(self._gap_reason_counts[sensor]),
                "sensor_timestamp_available": False,
                "host_observation_time_range_ns": {
                    "first": times[0] if times else None,
                    "last": times[-1] if times else None,
                },
                "host_observation_frequency_hz": 1.0 / mean_interval
                if mean_interval and mean_interval > 0
                else None,
                "host_observation_interval_s": {
                    "count": len(intervals),
                    "minimum": min(intervals) if intervals else None,
                    "mean": mean_interval,
                    "maximum": max(intervals) if intervals else None,
                    "standard_deviation": math.sqrt(variance) if variance is not None else None,
                    "abnormal_count_vs_poll_interval": abnormal,
                },
                "read_duration_ns": {
                    "maximum": max(durations) if durations else None,
                    "mean": sum(durations) / len(durations) if durations else None,
                },
            }
        result["warnings"] = sorted(set(self._warnings))
        result["alignment"] = {
            "status": "independent clocks; sysfs raw reads are sequential observations",
            "acceleration_angular_velocity_synchronized": False,
            "sensor_timestamp_inferred": False,
        }
        return result
