"""Read-only discovery and inspection for Linux IIO sysfs devices."""

import os
import re
import stat
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

from .errors import DiscoveryError
from .models import AccessInfo, ChannelInfo, DeviceInfo

_AXIS_RAW = re.compile(r"^in_(accel|anglvel|gyro)_([xyz])_raw$")
_SENSOR_ROLE = {"accel": "acceleration", "anglvel": "angular_velocity", "gyro": "angular_velocity"}


def _read_optional(path: Path, errors: list[str]) -> str | None:
    try:
        return path.read_text(encoding="ascii").strip()
    except OSError as exc:
        if path.exists():
            errors.append(f"{path.name}: {exc.strerror or exc.__class__.__name__}")
        return None
    except UnicodeError:
        errors.append(f"{path.name}: attribute is not ASCII text")
        return None


def _access(path: Path, access_fn: Callable[[str, int], bool] | None = None) -> AccessInfo:
    if not path.exists():
        return AccessInfo(False, False, False, None, "missing")
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except OSError as exc:
        return AccessInfo(True, False, False, None, exc.strerror or exc.__class__.__name__)
    can_read = (access_fn or os.access)(str(path), os.R_OK)
    return AccessInfo(True, bool(can_read), bool(mode & 0o444), f"{mode:04o}")


def _attribute_path(device_path: Path, candidates: Sequence[str]) -> Path | None:
    for name in candidates:
        path = device_path / name
        if path.exists():
            return path
    return None


def _channel_info(
    device_path: Path,
    sensor: str,
    axis: str,
    raw_name: str,
    access_fn: Callable[[str, int], bool] | None,
) -> ChannelInfo:
    raw_stem = raw_name[:-4]
    scale_candidates = [raw_stem + "_scale"]
    offset_candidates = [raw_stem + "_offset"]
    # Generic IIO devices commonly publish one scale/offset per sensor type.
    prefix = {"acceleration": "in_accel", "angular_velocity": None}[sensor]
    if prefix is None:
        prefix = "in_anglvel" if raw_name.startswith("in_anglvel_") else "in_gyro"
    scale_candidates.extend((prefix + "_scale",))
    offset_candidates.extend((prefix + "_offset",))
    scale_path = _attribute_path(device_path, scale_candidates)
    offset_path = _attribute_path(device_path, offset_candidates)
    unit = (
        "m/s^2" if sensor == "acceleration" else ("rad/s" if sensor == "angular_velocity" else None)
    )
    return ChannelInfo(
        sensor=sensor,
        axis=axis,
        raw_path=str(device_path / raw_name),
        scale_path=str(scale_path) if scale_path else None,
        offset_path=str(offset_path) if offset_path else None,
        raw_access=_access(device_path / raw_name, access_fn),
        scale_access=_access(scale_path, access_fn)
        if scale_path
        else AccessInfo(False, False, False, None, "missing"),
        offset_access=_access(offset_path, access_fn)
        if offset_path
        else AccessInfo(False, False, False, None, "missing"),
        unit=unit,
    )


def _frequency(device_path: Path, prefix: str, errors: list[str]) -> str | None:
    candidates = {
        "acceleration": ("in_accel_sampling_frequency", "sampling_frequency"),
        "angular_velocity": (
            "in_anglvel_sampling_frequency",
            "in_gyro_sampling_frequency",
            "sampling_frequency",
        ),
    }.get(prefix, ("sampling_frequency",))
    path = _attribute_path(device_path, candidates)
    return _read_optional(path, errors) if path else None


def _scan_elements(device_path: Path, errors: list[str]) -> dict[str, dict[str, object]]:
    root = device_path / "scan_elements"
    result: dict[str, dict[str, object]] = {}
    if not root.is_dir():
        return result
    try:
        entries = sorted(root.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        errors.append(f"scan_elements: {exc.strerror or exc.__class__.__name__}")
        return result
    for entry in entries:
        for suffix in ("_en", "_index", "_type"):
            if entry.name.endswith(suffix):
                channel_name = entry.name[: -len(suffix)]
                result.setdefault(channel_name, {})[suffix[1:]] = _read_optional(entry, errors)
                break
    return result


def inspect_device(
    path: Path,
    access_fn: Callable[[str, int], bool] | None = None,
) -> DeviceInfo:
    errors: list[str] = []
    name = _read_optional(path / "name", errors)
    channels: dict[str, dict[str, ChannelInfo]] = {"acceleration": {}, "angular_velocity": {}}
    temperature: ChannelInfo | None = None
    try:
        entries = sorted(path.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        entries = []
        errors.append(f"device directory: {exc.strerror or exc.__class__.__name__}")
    for entry in entries:
        match = _AXIS_RAW.match(entry.name)
        if match:
            sensor = _SENSOR_ROLE[match.group(1)]
            channels[sensor][match.group(2)] = _channel_info(
                path, sensor, match.group(2), entry.name, access_fn
            )
        elif entry.name == "in_temp_raw":
            scale = _attribute_path(path, ("in_temp_scale",))
            offset = _attribute_path(path, ("in_temp_offset",))
            temperature = ChannelInfo(
                sensor="temperature",
                axis="",
                raw_path=str(entry),
                scale_path=str(scale) if scale else None,
                offset_path=str(offset) if offset else None,
                raw_access=_access(entry, access_fn),
                scale_access=_access(scale, access_fn)
                if scale
                else AccessInfo(False, False, False, None, "missing"),
                offset_access=_access(offset, access_fn)
                if offset
                else AccessInfo(False, False, False, None, "missing"),
                unit="degC",
            )
    for sensor, axes in channels.items():
        if axes and set(axes) != {"x", "y", "z"}:
            errors.append(
                "{} channels are incomplete; found {}".format(sensor, ",".join(sorted(axes)))
            )
    frequency = {
        "acceleration": _frequency(path, "acceleration", errors),
        "angular_velocity": _frequency(path, "angular_velocity", errors),
        "temperature": _read_optional(path / "in_temp_sampling_frequency", errors),
    }
    names = (
        "in_accel_scale",
        "in_accel_offset",
        "in_anglvel_scale",
        "in_anglvel_offset",
        "in_gyro_scale",
        "in_gyro_offset",
        "in_temp_scale",
        "in_temp_offset",
        "in_accel_sampling_frequency",
        "in_anglvel_sampling_frequency",
        "in_gyro_sampling_frequency",
        "in_temp_sampling_frequency",
        "sampling_frequency",
        "sampling_frequency_available",
        "in_accel_sampling_frequency_available",
        "in_anglvel_sampling_frequency_available",
        "in_gyro_sampling_frequency_available",
        "in_temp_sampling_frequency_available",
        "current_timestamp_clock",
        "available_timestamp_clock",
    )
    attributes = {
        name: _read_optional(path / name, errors) for name in names if (path / name).exists()
    }
    return DeviceInfo(
        selector=path.name,
        path=str(path),
        name=name,
        channels=channels,
        temperature=temperature,
        sampling_frequency=frequency,
        scan_elements=_scan_elements(path, errors),
        attributes=attributes,
        errors=errors,
    )


def discover_devices(
    root: Path = Path("/sys/bus/iio/devices"),
    access_fn: Callable[[str, int], bool] | None = None,
) -> list[DeviceInfo]:
    """Enumerate IIO device directories by discovered entries, never fixed indices."""

    root = Path(root)
    if not root.is_dir():
        raise DiscoveryError(f"IIO sysfs root is not a readable directory: {root}")
    try:
        entries = sorted(root.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise DiscoveryError(f"cannot enumerate {root}: {exc}") from exc
    devices = []
    for entry in entries:
        if not entry.name.startswith("iio:device"):
            continue
        if not entry.is_dir():
            continue
        devices.append(inspect_device(entry, access_fn=access_fn))
    return devices


def select_device(
    devices: Iterable[DeviceInfo],
    sensor: str,
    selector: str | None,
    *,
    allow_implicit_unique: bool = False,
) -> DeviceInfo:
    """Resolve a device only when the match is unique; never guess among mirrors."""

    matches = []
    for device in devices:
        has_sensor = (
            bool(device.channels.get(sensor))
            if sensor != "temperature"
            else device.temperature is not None
        )
        if not has_sensor:
            continue
        if (
            selector is None
            or selector in (device.selector, device.path, device.name)
            or device.name
            and selector.casefold() in device.name.casefold()
        ):
            matches.append(device)
    if selector is None and not allow_implicit_unique:
        raise DiscoveryError(f"explicit device_match is required for {sensor}")
    if not matches:
        raise DiscoveryError(f"no {sensor} IIO device matched selector {selector!r}")
    if len(matches) != 1:
        choices = ", ".join(
            "{} ({})".format(item.name or "unnamed", item.selector) for item in matches
        )
        raise DiscoveryError(
            f"ambiguous {sensor} device match; specify a unique name/path (candidates: {choices})"
        )
    selected = matches[0]
    if "mirror" in (selected.name or "").casefold():
        raise DiscoveryError(f"refusing a device named as a mirror: {selected.name}")
    return selected
