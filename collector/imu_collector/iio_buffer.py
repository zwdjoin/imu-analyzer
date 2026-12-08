"""Standard-library IIO scan layout decoder and fail-closed read-only adapter."""

import math
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

_TYPE_PATTERN = re.compile(r"^(le|be):([su])(\d+)/(\d+)>>(\d+)$")
_AXIS_PATTERN = re.compile(r"^in_(accel|anglvel|gyro)_([xyz])$")
_MAX_FRAME_BYTES = 64 * 1024
_MAX_BATCH_BYTES = 1024 * 1024
_MAX_FRAMES_PER_BATCH = 256
_MAX_SCAN_CHANNELS = 128
_SENSORS = ("acceleration", "angular_velocity", "temperature")


class IioBufferError(Exception):
    """Invalid IIO metadata, sample data, or buffer stream."""


class UnsafeBufferAccessError(IioBufferError):
    """The collector cannot prove it exclusively owns a pre-enabled buffer."""


@dataclass(frozen=True)
class IioScanType:
    endianness: str
    signed: bool
    real_bits: int
    storage_bits: int
    shift: int

    @classmethod
    def parse(cls, value: str) -> "IioScanType":
        if not isinstance(value, str) or len(value) > 64:
            raise IioBufferError("IIO scan type is missing or exceeds 64 characters")
        match = _TYPE_PATTERN.fullmatch(value.strip())
        if not match:
            raise IioBufferError(f"unsupported IIO scan type: {value!r}")
        endian, sign, real_text, storage_text, shift_text = match.groups()
        try:
            real_bits, storage_bits, shift = int(real_text), int(storage_text), int(shift_text)
        except ValueError as exc:
            raise IioBufferError("IIO scan type contains an invalid bit count") from exc
        if storage_bits not in (8, 16, 32, 64):
            raise IioBufferError("IIO storage bits must be 8, 16, 32, or 64")
        if not 1 <= real_bits <= storage_bits or shift < 0 or shift + real_bits > storage_bits:
            raise IioBufferError("IIO real bits and shift do not fit the storage word")
        return cls(endian, sign == "s", real_bits, storage_bits, shift)

    @property
    def storage_bytes(self) -> int:
        return self.storage_bits // 8

    @property
    def byteorder(self) -> str:
        return "little" if self.endianness == "le" else "big"

    def decode(self, frame: memoryview, byte_offset: int) -> int:
        end = byte_offset + self.storage_bytes
        if byte_offset < 0 or end > len(frame):
            raise IioBufferError("IIO channel exceeds the provided frame")
        value = int.from_bytes(frame[byte_offset:end], self.byteorder, signed=False)
        value = (value >> self.shift) & ((1 << self.real_bits) - 1)
        if self.signed and value & (1 << (self.real_bits - 1)):
            value -= 1 << self.real_bits
        return value


@dataclass(frozen=True)
class IioScanChannel:
    name: str
    index: int
    scan_type: IioScanType
    byte_offset: int
    sensor: str | None
    axis: str | None
    scale: float | None
    offset: float
    unit: str | None


@dataclass(frozen=True)
class IioDecodedScan:
    sensor_timestamp_ns: int
    values_by_channel: dict[str, int]


@dataclass(frozen=True)
class IioSample:
    sensor: str
    sequence: int
    sensor_timestamp_ns: int
    sensor_clock: str
    raw: dict[str, int]
    physical: dict[str, float | None]
    unit: str
    host_read_start_monotonic_ns: int | None = None
    host_read_end_monotonic_ns: int | None = None
    host_observed_monotonic_ns: int | None = None


@dataclass(frozen=True)
class IioGap:
    sensor: str
    sequence: int
    sensor_timestamp_ns: int | None
    reason: str
    sensor_clock: str | None = None
    host_observed_monotonic_ns: int | None = None


@dataclass(frozen=True)
class IioBatch:
    first_scan_sequence: int
    scan_count: int
    samples: tuple[IioSample, ...]
    gaps: tuple[IioGap, ...]


@dataclass(frozen=True)
class BufferOwnershipReport:
    """A platform-specific ownership probe result; unknown fields fail closed."""

    buffer_enabled: bool | None
    owner: str | None
    exclusive: bool | None
    sensor_hal_conflict: bool | None
    evidence: str

    @classmethod
    def unknown(
        cls, evidence: str = "generic Linux IIO exposes no verified owner"
    ) -> "BufferOwnershipReport":
        return cls(None, None, None, None, evidence)

    def require_safe_read(self) -> None:
        if not isinstance(self.evidence, str):
            raise UnsafeBufferAccessError("buffer ownership evidence is missing")
        if self.buffer_enabled is not True:
            raise UnsafeBufferAccessError(
                "IIO buffer is not confirmed enabled; collector never enables it"
            )
        if self.owner != "imu-collector" or self.exclusive is not True:
            raise UnsafeBufferAccessError("exclusive imu-collector buffer ownership is not proven")
        if self.sensor_hal_conflict is not False:
            raise UnsafeBufferAccessError("Sensor HAL/mirror buffer conflict is unknown or present")
        if not self.evidence.strip():
            raise UnsafeBufferAccessError("buffer ownership evidence is missing")


def _sensor_role(name: str) -> tuple[str | None, str | None]:
    if name == "in_timestamp":
        return "timestamp", None
    match = _AXIS_PATTERN.fullmatch(name)
    if match:
        kind, axis = match.groups()
        return ("acceleration" if kind == "accel" else "angular_velocity"), axis
    if name == "in_temp":
        return "temperature", "value"
    return None, None


def _finite_optional(value: object, name: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise IioBufferError(f"{name} must be finite numeric metadata")
    try:
        converted = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise IioBufferError(f"{name} must be finite numeric metadata") from exc
    if not math.isfinite(converted):
        raise IioBufferError(f"{name} must be finite numeric metadata")
    return converted


class IioScanLayout:
    """Layout computed from enabled scan_elements, in scan-index order."""

    def __init__(
        self,
        channels: tuple[IioScanChannel, ...],
        frame_size: int,
        timestamp_unit: str,
        clock_id: str,
    ) -> None:
        self.channels = channels
        self.frame_size = frame_size
        self.timestamp_unit = timestamp_unit
        self.clock_id = clock_id
        self.sensor_channels: dict[str, dict[str, IioScanChannel]] = {
            sensor: {} for sensor in _SENSORS
        }
        for channel in channels:
            if channel.sensor in self.sensor_channels and channel.axis is not None:
                if channel.axis in self.sensor_channels[channel.sensor]:
                    raise IioBufferError(f"duplicate IIO role {channel.sensor}.{channel.axis}")
                self.sensor_channels[channel.sensor][channel.axis] = channel

    @classmethod
    def from_scan_elements(
        cls,
        elements: dict[str, dict[str, object]],
        *,
        timestamp_unit: str,
        clock_id: str,
        scale_offset: dict[str, tuple[float | None, float]] | None = None,
        units: dict[str, str] | None = None,
        max_frame_bytes: int = _MAX_FRAME_BYTES,
    ) -> "IioScanLayout":
        if timestamp_unit not in ("ns", "s"):
            raise IioBufferError("timestamp_unit must be explicitly declared as ns or s")
        if not isinstance(clock_id, str) or not clock_id.strip():
            raise IioBufferError("timestamp clock_id must be explicitly declared")
        if not isinstance(elements, dict) or not elements or len(elements) > _MAX_SCAN_CHANNELS:
            raise IioBufferError("scan_elements must contain 1 to 128 channels")
        if scale_offset is not None and not isinstance(scale_offset, dict):
            raise IioBufferError("scale/offset metadata must be a mapping")
        if units is not None and not isinstance(units, dict):
            raise IioBufferError("unit metadata must be a mapping")
        scale_offset = scale_offset or {}
        units = units or {}
        prepared = []
        seen_indices = set()
        for name, attributes in elements.items():
            if not isinstance(name, str) or not isinstance(attributes, dict):
                raise IioBufferError("malformed scan_elements entry")
            enabled = attributes.get("en")
            enabled_is_valid = (isinstance(enabled, str) and enabled in ("0", "1")) or (
                type(enabled) is int and enabled in (0, 1)
            )
            if not enabled_is_valid:
                raise IioBufferError(f"{name} _en must be 0 or 1")
            if int(enabled) == 0:
                continue
            index_value, type_value = attributes.get("index"), attributes.get("type")
            if isinstance(index_value, bool) or not isinstance(index_value, (str, int)):
                raise IioBufferError(f"{name} has an invalid scan index")
            if isinstance(index_value, str) and (
                not index_value.isascii() or not index_value.isdecimal() or len(index_value) > 10
            ):
                raise IioBufferError(f"{name} has an invalid scan index")
            try:
                index = int(index_value)  # type: ignore[arg-type]
            except (TypeError, ValueError) as exc:
                raise IioBufferError(f"{name} has an invalid scan index") from exc
            if index < 0 or index > 2_147_483_647 or index in seen_indices:
                raise IioBufferError("enabled IIO scan indices must be unique and non-negative")
            seen_indices.add(index)
            if not isinstance(type_value, str):
                raise IioBufferError(f"{name} is missing its scan type")
            scan_type = IioScanType.parse(type_value)
            sensor, axis = _sensor_role(name)
            transform = scale_offset.get(name, (None, 0.0))
            if not isinstance(transform, tuple) or len(transform) != 2:
                raise IioBufferError(f"{name} scale/offset metadata is malformed")
            scale = _finite_optional(transform[0], f"{name} scale")
            offset = _finite_optional(transform[1], f"{name} offset")
            if offset is None:
                offset = 0.0
            if scale == 0:
                scale = None
            unit = units.get(name)
            if sensor not in (None, "timestamp") and (
                not isinstance(unit, str) or not unit.strip()
            ):
                raise IioBufferError(f"{name} requires an explicit physical unit")
            if sensor == "temperature" and unit != "degC":
                raise IioBufferError("in_temp physical unit must be degC")
            if sensor == "timestamp" and (
                scan_type.real_bits != scan_type.storage_bits or scan_type.shift != 0
            ):
                raise IioBufferError("timestamp scan type must use its full unshifted storage word")
            prepared.append((name, index, scan_type, sensor, axis, scale, offset, unit))

        prepared.sort(key=lambda item: item[1])
        timestamp_channels = [item for item in prepared if item[3] == "timestamp"]
        if len(timestamp_channels) != 1:
            raise IioBufferError("exactly one enabled in_timestamp channel is required")
        sensor_axes: dict[str, set] = {sensor: set() for sensor in _SENSORS}
        for item in prepared:
            if item[3] in sensor_axes and item[4] is not None:
                if item[4] in sensor_axes[item[3]]:
                    raise IioBufferError(f"duplicate IIO role {item[3]}.{item[4]}")
                sensor_axes[item[3]].add(item[4])
        for sensor, axes in sensor_axes.items():
            if axes and axes != ({"value"} if sensor == "temperature" else {"x", "y", "z"}):
                raise IioBufferError(f"enabled IIO {sensor} channels are incomplete")
        if not any(sensor_axes.values()):
            raise IioBufferError("scan layout contains no supported ACC/GYRO/TEMP channels")

        cursor = 0
        max_alignment = 1
        channels = []
        for name, index, scan_type, sensor, axis, scale, offset, unit in prepared:
            alignment = min(scan_type.storage_bytes, 8)
            cursor = ((cursor + alignment - 1) // alignment) * alignment
            channels.append(
                IioScanChannel(name, index, scan_type, cursor, sensor, axis, scale, offset, unit)
            )
            cursor += scan_type.storage_bytes
            max_alignment = max(max_alignment, alignment)
        frame_size = ((cursor + max_alignment - 1) // max_alignment) * max_alignment
        if frame_size < 1 or frame_size > max_frame_bytes:
            raise IioBufferError(f"computed IIO scan frame size exceeds {max_frame_bytes} bytes")
        return cls(tuple(channels), frame_size, timestamp_unit, clock_id)

    @classmethod
    def from_device_info(
        cls,
        device: object,
        *,
        timestamp_unit: str,
        clock_id: str,
        enabled_channel_names: set[str] | None = None,
        max_frame_bytes: int = _MAX_FRAME_BYTES,
    ) -> "IioScanLayout":
        """Build from C1 read-only metadata without selecting or modifying a device."""
        path = Path(device.path)
        elements = device.scan_elements
        if enabled_channel_names is not None:
            if not isinstance(enabled_channel_names, set) or not enabled_channel_names:
                raise IioBufferError("enabled_channel_names must be a non-empty set")
            unknown = enabled_channel_names - set(elements)
            if unknown:
                raise IioBufferError(
                    "requested channels are absent from scan_elements: "
                    + ", ".join(sorted(unknown))
                )
            elements = {
                name: {**attributes, "en": "1" if name in enabled_channel_names else "0"}
                for name, attributes in elements.items()
            }
        scale_offset: dict[str, tuple[float | None, float]] = {}
        units: dict[str, str] = {}
        device_channels = device.channels
        for axes in device_channels.values():
            for channel in axes.values():
                name = Path(channel.raw_path).name.removesuffix("_raw")
                scale_offset[name] = (
                    _read_numeric_attribute(channel.scale_path),
                    _read_numeric_attribute(channel.offset_path) or 0.0,
                )
                if channel.unit:
                    units[name] = channel.unit
        temperature = device.temperature
        if temperature is not None:
            name = Path(temperature.raw_path).name.removesuffix("_raw")
            scale_offset[name] = (
                _read_numeric_attribute(temperature.scale_path),
                _read_numeric_attribute(temperature.offset_path) or 0.0,
            )
            if temperature.unit:
                units[name] = temperature.unit
        # Keep the path lookup explicit for future platform adapters; this method reads only metadata.
        _ = path
        return cls.from_scan_elements(
            elements,
            timestamp_unit=timestamp_unit,
            clock_id=clock_id,
            scale_offset=scale_offset,
            units=units,
            max_frame_bytes=max_frame_bytes,
        )

    def decode(self, frame: bytes) -> IioDecodedScan:
        if len(frame) != self.frame_size:
            raise IioBufferError(f"scan frame length {len(frame)} does not match {self.frame_size}")
        view = memoryview(frame)
        values = {
            channel.name: channel.scan_type.decode(view, channel.byte_offset)
            for channel in self.channels
        }
        timestamp_channel = next(
            channel for channel in self.channels if channel.sensor == "timestamp"
        )
        timestamp = values[timestamp_channel.name]
        if self.timestamp_unit == "s":
            timestamp_ns = timestamp * 1_000_000_000
        else:
            timestamp_ns = timestamp
        if timestamp_ns < 0:
            raise IioBufferError("IIO timestamp must not be negative")
        return IioDecodedScan(int(timestamp_ns), values)


def _read_numeric_attribute(path: str | None) -> float | None:
    if path is None:
        return None
    try:
        value = float(Path(path).read_text(encoding="ascii").strip())
    except (OSError, UnicodeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) else None


class IioBufferProvider:
    """Bounded decoder for an injected IIO byte stream; no buffer settings are written."""

    def __init__(
        self,
        stream: BinaryIO,
        layout: IioScanLayout,
        *,
        source: str = "virtual-iio:fixture",
        owns_stream: bool = False,
        frames_per_batch: int = 64,
        expected_frequency_hz: float | None = None,
    ) -> None:
        if not isinstance(source, str) or len(source) > 512:
            raise ValueError("IIO source declaration must be a string of at most 512 characters")
        if not source.startswith(("virtual-iio:", "iio:")):
            raise ValueError("IIO source must be marked virtual-iio: or iio:")
        if "mirror" in source.casefold():
            raise UnsafeBufferAccessError("refusing an IIO mirror source")
        if not 0 < frames_per_batch <= _MAX_FRAMES_PER_BATCH:
            raise ValueError(f"frames_per_batch must be between 1 and {_MAX_FRAMES_PER_BATCH}")
        if expected_frequency_hz is not None and (
            isinstance(expected_frequency_hz, bool)
            or not isinstance(expected_frequency_hz, (int, float))
            or not math.isfinite(expected_frequency_hz)
            or expected_frequency_hz <= 0
        ):
            raise ValueError("expected_frequency_hz must be finite and positive")
        self.stream = stream
        self.layout = layout
        self.source = source
        self.source_kind = "simulated" if source.startswith("virtual-iio:") else "unspecified"
        self.owns_stream = owns_stream
        self.frames_per_batch = frames_per_batch
        self.expected_frequency_hz = expected_frequency_hz
        self._running = False
        self._remainder = bytearray()
        self._next_scan_sequence = 0
        self._sequences = {sensor: 0 for sensor in _SENSORS}
        self._last_timestamp_ns: int | None = None
        self._closed = False
        self._close_error: str | None = None
        self.invalid_scan_frames = 0
        self.truncated_scan_bytes = 0
        self._terminal_gaps: tuple[IioGap, ...] = ()
        self._timestamp_stats: dict[str, dict[str, int | float | None]] = {
            sensor: {
                "timestamp_count": 0,
                "interval_count": 0,
                "interval_min_ns": None,
                "interval_max_ns": None,
                "interval_mean_ns": None,
                "intervals_over_1_5_expected_period": 0,
                "duplicate_timestamps": 0,
                "backward_timestamps": 0,
                "last_timestamp_ns": None,
            }
            for sensor in _SENSORS
        }

    @property
    def fileno(self) -> int:
        """Underlying descriptor for readiness polling by the bounded capture loop."""
        value = getattr(self.stream, "fileno", None)
        if not callable(value):
            raise IioBufferError("IIO stream does not expose a pollable file descriptor")
        return int(value())

    def _record_timestamp(self, sensor: str, timestamp_ns: int) -> None:
        stats = self._timestamp_stats[sensor]
        stats["timestamp_count"] = int(stats["timestamp_count"] or 0) + 1
        previous = stats["last_timestamp_ns"]
        if previous is not None:
            interval = timestamp_ns - int(previous)
            if interval == 0:
                stats["duplicate_timestamps"] = int(stats["duplicate_timestamps"] or 0) + 1
            elif interval < 0:
                stats["backward_timestamps"] = int(stats["backward_timestamps"] or 0) + 1
            else:
                old_count = int(stats["interval_count"] or 0)
                mean = float(stats["interval_mean_ns"] or 0.0)
                stats["interval_count"] = old_count + 1
                stats["interval_mean_ns"] = mean + (interval - mean) / (old_count + 1)
                minimum = stats["interval_min_ns"]
                maximum = stats["interval_max_ns"]
                stats["interval_min_ns"] = (
                    interval if minimum is None else min(int(minimum), interval)
                )
                stats["interval_max_ns"] = (
                    interval if maximum is None else max(int(maximum), interval)
                )
                if (
                    self.expected_frequency_hz is not None
                    and interval > 1.5 * 1_000_000_000 / self.expected_frequency_hz
                ):
                    stats["intervals_over_1_5_expected_period"] = (
                        int(stats["intervals_over_1_5_expected_period"] or 0) + 1
                    )
        if previous is None or timestamp_ns > int(previous):
            stats["last_timestamp_ns"] = timestamp_ns

    @classmethod
    def open_readonly(
        cls,
        path: Path,
        layout: IioScanLayout,
        ownership: BufferOwnershipReport,
        *,
        device_name: str | None,
        frames_per_batch: int = 64,
        expected_frequency_hz: float | None = None,
    ) -> "IioBufferProvider":
        """Open only an externally enabled, independently proven collector-owned node."""
        ownership.require_safe_read()
        path = Path(path)
        resolved = path.resolve(strict=False).as_posix().casefold()
        if "mirror" in resolved or "mirror" in (device_name or "").casefold():
            raise UnsafeBufferAccessError("refusing to open an IIO mirror path or device")
        fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        try:
            stream = os.fdopen(fd, "rb", buffering=0)
        except BaseException:
            os.close(fd)
            raise
        return cls(
            stream,
            layout,
            source=f"iio:{path}",
            owns_stream=True,
            frames_per_batch=frames_per_batch,
            expected_frequency_hz=expected_frequency_hz,
        )

    @staticmethod
    def require_safe_access(ownership: BufferOwnershipReport) -> None:
        ownership.require_safe_read()

    @property
    def metadata(self) -> dict[str, object]:
        return {
            "provider": "iio_buffer_readonly",
            "source": {"kind": self.source_kind, "declaration": self.source},
            "sensor_timestamp": "kernel IIO scan timestamp",
            "clock_id": self.layout.clock_id,
            "timestamp_unit": self.layout.timestamp_unit,
            "buffer_settings_modified": False,
        }

    @property
    def diagnostics(self) -> dict[str, object]:
        """Bounded counters and per-sensor timestamp interval summaries."""
        return {
            "next_scan_sequence": self._next_scan_sequence,
            "invalid_scan_frames": self.invalid_scan_frames,
            "truncated_scan_bytes": self.truncated_scan_bytes,
            "fifo_overflow_count": None,
            "fifo_overflow_observable": False,
            "timestamp_statistics": {
                sensor: {key: value for key, value in stats.items() if key != "last_timestamp_ns"}
                for sensor, stats in self._timestamp_stats.items()
                if stats["timestamp_count"]
            },
            "timestamp_frequency_hz": {
                sensor: (
                    1_000_000_000 / float(stats["interval_mean_ns"])
                    if stats["interval_mean_ns"]
                    else None
                )
                for sensor, stats in self._timestamp_stats.items()
                if stats["timestamp_count"]
            },
        }

    def start(self) -> None:
        if self._close_error is not None:
            raise IioBufferError(self._close_error)
        if self._closed:
            raise RuntimeError("provider is closed")
        if self._running:
            raise RuntimeError("provider is already running")
        self._running = True

    def read_batch(self, max_frames: int = 64) -> IioBatch | None:
        if not self._running:
            raise RuntimeError("provider has not been started")
        if isinstance(max_frames, bool) or not isinstance(max_frames, int) or max_frames <= 0:
            raise ValueError("max_frames must be a positive integer")
        frame_limit = min(max_frames, self.frames_per_batch, _MAX_FRAMES_PER_BATCH)
        frame_limit = min(frame_limit, _MAX_BATCH_BYTES // self.layout.frame_size)
        if frame_limit < 1:
            raise IioBufferError("IIO scan frame exceeds the maximum batch byte budget")
        needed = frame_limit * self.layout.frame_size
        host_read_start_ns = time.monotonic_ns()
        would_block = False
        while len(self._remainder) < needed:
            request_size = needed - len(self._remainder)
            try:
                chunk = self.stream.read(request_size)
            except BlockingIOError:
                would_block = True
                break
            except OSError as exc:
                raise IioBufferError(f"IIO buffer read failed: {exc}") from exc
            if chunk is None:
                # Raw nonblocking FileIO returns None, rather than b"", when no
                # bytes are currently available. Preserve any partial scan.
                would_block = True
                break
            if not chunk:
                break
            if not isinstance(chunk, (bytes, bytearray)) or len(chunk) > request_size:
                raise IioBufferError("IIO stream returned an invalid or oversized read")
            self._remainder.extend(chunk)
        complete_count = len(self._remainder) // self.layout.frame_size
        if complete_count == 0:
            if self._remainder and not would_block:
                self.truncated_scan_bytes += len(self._remainder)
                raise IioBufferError("IIO buffer ended with a truncated scan frame")
            if would_block or self._remainder:
                raise TimeoutError("IIO buffer has no complete scan frame yet")
            return None
        host_read_end_ns = time.monotonic_ns()
        host_observed_ns = host_read_end_ns
        use_size = complete_count * self.layout.frame_size
        data = bytes(self._remainder[:use_size])
        del self._remainder[:use_size]
        first_sequence = self._next_scan_sequence
        self._next_scan_sequence += complete_count
        samples: list[IioSample] = []
        gaps: list[IioGap] = []
        for base in range(0, len(data), self.layout.frame_size):
            try:
                decoded = self.layout.decode(data[base : base + self.layout.frame_size])
            except IioBufferError as exc:
                # The byte frame exists, but it does not contain a trustworthy scan
                # timestamp. Advance per-sensor sequence numbers and record gaps.
                for sensor, axes in self.layout.sensor_channels.items():
                    if not axes:
                        continue
                    sequence = self._sequences[sensor]
                    self._sequences[sensor] += 1
                    gaps.append(
                        IioGap(
                            sensor,
                            sequence,
                            None,
                            f"invalid IIO scan: {exc}",
                            self.layout.clock_id,
                            host_observed_ns,
                        )
                    )
                self.invalid_scan_frames += 1
                continue
            timestamp_ns = decoded.sensor_timestamp_ns
            scan_is_monotonic = (
                self._last_timestamp_ns is None or timestamp_ns > self._last_timestamp_ns
            )
            for sensor, axes in self.layout.sensor_channels.items():
                if axes:
                    self._record_timestamp(sensor, timestamp_ns)
            if scan_is_monotonic:
                self._last_timestamp_ns = timestamp_ns
            for sensor, axes in self.layout.sensor_channels.items():
                if not axes:
                    continue
                sequence = self._sequences[sensor]
                self._sequences[sensor] += 1
                if not scan_is_monotonic:
                    gaps.append(
                        IioGap(
                            sensor,
                            sequence,
                            timestamp_ns,
                            "non-monotonic or duplicate IIO timestamp",
                            self.layout.clock_id,
                            host_observed_ns,
                        )
                    )
                    continue
                raw: dict[str, int] = {}
                physical: dict[str, float | None] = {}
                unit: str | None = None
                error: str | None = None
                for axis, channel in axes.items():
                    raw_value = decoded.values_by_channel[channel.name]
                    raw[axis] = raw_value
                    unit = channel.unit
                    if channel.scale is None:
                        physical[axis] = None
                        continue
                    try:
                        value = (raw_value + channel.offset) * channel.scale
                    except OverflowError:
                        error = f"{axis}: physical conversion overflowed"
                        break
                    if not math.isfinite(value):
                        error = f"{axis}: physical conversion is non-finite"
                        break
                    physical[axis] = value
                if error:
                    gaps.append(
                        IioGap(
                            sensor,
                            sequence,
                            timestamp_ns,
                            error,
                            self.layout.clock_id,
                            host_observed_ns,
                        )
                    )
                elif unit is None:
                    gaps.append(
                        IioGap(
                            sensor,
                            sequence,
                            timestamp_ns,
                            "physical unit metadata is missing",
                            self.layout.clock_id,
                            host_observed_ns,
                        )
                    )
                else:
                    samples.append(
                        IioSample(
                            sensor,
                            sequence,
                            timestamp_ns,
                            self.layout.clock_id,
                            raw,
                            physical,
                            unit,
                            host_read_start_ns,
                            host_read_end_ns,
                            host_observed_ns,
                        )
                    )
        return IioBatch(first_sequence, complete_count, tuple(samples), tuple(gaps))

    def stop(self) -> None:
        if self._close_error is not None:
            raise IioBufferError(self._close_error)
        if self._closed:
            return
        self._running = False
        if self._remainder:
            partial_bytes = len(self._remainder)
            self.truncated_scan_bytes += partial_bytes
            observed = time.monotonic_ns()
            terminal_gaps = []
            for sensor, axes in self.layout.sensor_channels.items():
                if axes:
                    sequence = self._sequences[sensor]
                    self._sequences[sensor] += 1
                    terminal_gaps.append(
                        IioGap(
                            sensor,
                            sequence,
                            None,
                            f"capture stopped with {partial_bytes} bytes of an incomplete scan",
                            self.layout.clock_id,
                            observed,
                        )
                    )
            self._terminal_gaps = tuple(terminal_gaps)
            self._remainder.clear()
        if self.owns_stream:
            try:
                self.stream.close()
            except BaseException as exc:
                # close may have released the OS descriptor before failing.
                # Keep the outcome uncertain and never retry an ambiguous close.
                self._close_error = (
                    f"{self.source}: stream close failed: {type(exc).__name__}: {exc}"
                )
                if not isinstance(exc, Exception):
                    raise
                raise IioBufferError(self._close_error) from exc
        self._closed = True

    @property
    def terminal_gaps(self) -> tuple[IioGap, ...]:
        """Incomplete trailing bytes at stop, represented as gaps rather than samples."""
        return self._terminal_gaps


def inspect_buffer_state(device_path: Path) -> BufferOwnershipReport:
    """Read IIO enable state but report ownership as unknown by default."""
    device_path = Path(device_path)
    if "mirror" in device_path.as_posix().casefold():
        return BufferOwnershipReport.unknown("device path is marked mirror")
    enable_path = device_path / "buffer" / "enable"
    try:
        value = enable_path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return BufferOwnershipReport.unknown(f"cannot read {enable_path}; owner is unknown")
    if value not in ("0", "1"):
        return BufferOwnershipReport.unknown(f"invalid buffer enable value {value!r}")
    return BufferOwnershipReport(
        buffer_enabled=value == "1",
        owner=None,
        exclusive=None,
        sensor_hal_conflict=None,
        evidence=f"read-only sysfs value {enable_path}={value}; ownership is not exposed by generic IIO",
    )
