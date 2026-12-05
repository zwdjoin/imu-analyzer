"""Read-only IIO scan decoder and explicit device-file adapter.

The Linux adapter opens only a caller-selected buffer path read-only. It neither
discovers devices nor changes buffer/channel/configuration sysfs attributes.
"""
from __future__ import annotations

import json
import os
import select
import struct
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import BinaryIO, Literal

import numpy as np

from ..models import RecordingKind, SensorAxis
from .core import (
    CaptureConfiguration,
    ConfigurationSetting,
    ProviderBatch,
    TemperatureBatch,
)

IioRole = Literal[
    "timestamp_ns", "timestamp_s", "acc_x", "acc_y", "acc_z",
    "gyro_x", "gyro_y", "gyro_z", "temperature_c",
]
_SUPPORTED_FORMATS = {"<b", "<B", "<h", "<H", "<i", "<I", "<q", "<Q", "<f", "<d",
                      ">b", ">B", ">h", ">H", ">i", ">I", ">q", ">Q", ">f", ">d"}
_MAX_IIO_FRAME_BYTES = 64 * 1024
_MAX_IIO_BATCH_BYTES = 1024 * 1024
_MAX_IIO_FRAMES_PER_BATCH = 256


@dataclass(frozen=True, slots=True)
class IioChannel:
    role: IioRole
    byte_offset: int
    struct_format: str
    scale: float = 1.0
    offset: float = 0.0
    unit: str = ""

    def __post_init__(self) -> None:
        if self.role not in {
            "timestamp_ns", "timestamp_s", "acc_x", "acc_y", "acc_z",
            "gyro_x", "gyro_y", "gyro_z", "temperature_c",
        }:
            raise ValueError("unsupported IIO scan channel role")
        if self.byte_offset < 0 or self.struct_format not in _SUPPORTED_FORMATS:
            raise ValueError("IIO channel requires a non-negative offset and supported scalar format")
        if not np.isfinite([self.scale, self.offset]).all():
            raise ValueError("IIO channel scale and offset must be finite")
        if self.role not in {"timestamp_ns", "timestamp_s"} and not self.unit.strip():
            raise ValueError("physical IIO channels require an explicit unit")
        if self.role == "temperature_c" and self.unit != "degC":
            raise ValueError("temperature_c IIO channels must provide values in degC")

    @property
    def size(self) -> int:
        return struct.calcsize(self.struct_format)


@dataclass(frozen=True, slots=True)
class IioScanLayout:
    frame_size: int
    channels: tuple[IioChannel, ...]
    acceleration_unit: str | None = None
    angular_velocity_unit: str | None = None
    temperature_clock: str = "iio_scan_timestamp"

    def __post_init__(self) -> None:
        if self.frame_size <= 0 or self.frame_size > _MAX_IIO_FRAME_BYTES or not self.channels:
            raise ValueError("IIO scan layout requires channels and a frame size from 1 to 65536 bytes")
        roles = [channel.role for channel in self.channels]
        if len(roles) != len(set(roles)):
            raise ValueError("IIO scan layout roles must be unique")
        if any(channel.byte_offset + channel.size > self.frame_size for channel in self.channels):
            raise ValueError("IIO scan channel exceeds frame size")
        spans = sorted(
            (channel.byte_offset, channel.byte_offset + channel.size, channel.role)
            for channel in self.channels
        )
        if any(current[0] < previous[1] for previous, current in pairwise(spans)):
            raise ValueError("IIO scan channels must not overlap")
        if "timestamp_ns" not in roles and "timestamp_s" not in roles:
            raise ValueError("IIO scan layout requires an explicit timestamp channel")
        if ("timestamp_ns" in roles) and ("timestamp_s" in roles):
            raise ValueError("IIO scan layout must define only one timestamp channel")
        for prefix in ("acc", "gyro"):
            group = {f"{prefix}_{axis}" for axis in "xyz"}
            present = group.intersection(roles)
            if present and present != group:
                raise ValueError(f"IIO {prefix} channels must include x, y and z together")
            if present:
                units = {channel.unit for channel in self.channels if channel.role in group}
                if len(units) != 1:
                    raise ValueError(f"IIO {prefix} axis channels must declare one consistent unit")
                channel_unit = units.pop()
                field = "acceleration_unit" if prefix == "acc" else "angular_velocity_unit"
                layout_unit = getattr(self, field)
                if layout_unit is not None and layout_unit != channel_unit:
                    raise ValueError(
                        f"IIO {prefix} layout unit {layout_unit!r} differs from channel unit {channel_unit!r}"
                    )
                object.__setattr__(self, field, channel_unit)
        if self.acceleration_unit is None:
            object.__setattr__(self, "acceleration_unit", "m/s^2")
        if self.angular_velocity_unit is None:
            object.__setattr__(self, "angular_velocity_unit", "deg/s")


class IioBufferProvider:
    """Decode an injected IIO binary scan stream without touching real devices."""

    def __init__(
        self,
        stream: BinaryIO,
        layout: IioScanLayout,
        *,
        source: str = "virtual-iio:fixture",
        source_kind: RecordingKind | None = None,
        frames_per_batch: int = 64,
    ) -> None:
        if not source.startswith(("virtual-iio:", "iio:")):
            raise ValueError("IIO scan source must be marked virtual-iio: or iio:")
        expected_kind: RecordingKind = "simulated" if source.startswith("virtual-iio:") else "unspecified"
        if source_kind is not None and source_kind != expected_kind:
            raise ValueError(f"{source} source kind must be {expected_kind}")
        if not 0 < frames_per_batch <= _MAX_IIO_FRAMES_PER_BATCH:
            raise ValueError("frames_per_batch must be between 1 and 256")
        self._stream = stream
        self.layout = layout
        self._source = source
        self._source_kind = expected_kind
        self.frames_per_batch = frames_per_batch
        self._sequence = 0
        self._running = False
        self._remainder = bytearray()

    @property
    def source(self) -> str:
        return self._source

    @property
    def source_kind(self) -> RecordingKind:
        return self._source_kind

    def start(self, requested: CaptureConfiguration) -> CaptureConfiguration:
        if self._running:
            raise RuntimeError("provider is already running")
        self._running = True
        # This software provider never writes device settings; effective values are unknown.
        return CaptureConfiguration(tuple(
            ConfigurationSetting(
                setting.name, setting.requested, None, setting.unit, "unknown"
            )
            for setting in requested.settings
        ))

    def read_batch(self, max_samples: int = 256) -> ProviderBatch | None:
        if not self._running:
            raise RuntimeError("provider has not been started")
        if max_samples <= 0:
            raise ValueError("max_samples must be positive")
        frame_count = min(
            max_samples, self.frames_per_batch, _MAX_IIO_BATCH_BYTES // self.layout.frame_size
        )
        if frame_count < 1:
            raise ValueError("IIO scan frame exceeds the maximum batch byte budget")
        needed = frame_count * self.layout.frame_size
        would_block = False
        while len(self._remainder) < needed:
            try:
                chunk = self._stream.read(needed - len(self._remainder))
            except BlockingIOError:
                would_block = True
                break
            if not chunk:
                break
            self._remainder.extend(chunk)
        complete_bytes = len(self._remainder) - len(self._remainder) % self.layout.frame_size
        if complete_bytes == 0:
            if self._remainder:
                if would_block:
                    raise TimeoutError("IIO buffer has no complete scan frame yet")
                raise ValueError("IIO stream ended with a truncated scan frame")
            if would_block:
                raise TimeoutError("IIO buffer has no readable scan frame yet")
            return None
        use_bytes = min(complete_bytes, needed)
        data = bytes(self._remainder[:use_bytes])
        del self._remainder[:use_bytes]
        timestamps: list[float] = []
        channels: dict[str, list[float]] = {channel.role: [] for channel in self.layout.channels}
        for base in range(0, len(data), self.layout.frame_size):
            frame = data[base:base + self.layout.frame_size]
            values = {
                channel.role: float(struct.unpack_from(channel.struct_format, frame, channel.byte_offset)[0])
                for channel in self.layout.channels
            }
            time_channel = "timestamp_ns" if "timestamp_ns" in values else "timestamp_s"
            timestamp = values[time_channel] * (1e-9 if time_channel == "timestamp_ns" else 1.0)
            if timestamps and timestamp <= timestamps[-1]:
                raise ValueError("IIO scan timestamps must increase")
            timestamps.append(timestamp)
            for channel in self.layout.channels:
                if channel.role not in {"timestamp_ns", "timestamp_s"}:
                    raw = values[channel.role]
                    channels[channel.role].append((raw + channel.offset) * channel.scale)

        times = np.asarray(timestamps)
        acceleration = None
        if "acc_x" in channels:
            acceleration = SensorAxis(
                times, *(channels[f"acc_{axis}"] for axis in "xyz"), self.layout.acceleration_unit
            )
        angular_velocity = None
        if "gyro_x" in channels:
            angular_velocity = SensorAxis(
                times, *(channels[f"gyro_{axis}"] for axis in "xyz"), self.layout.angular_velocity_unit
            )
        temperature = None
        if "temperature_c" in channels:
            temperature = TemperatureBatch(times, channels["temperature_c"], self.layout.temperature_clock)
        batch = ProviderBatch(
            sequence=self._sequence,
            acceleration=acceleration,
            angular_velocity=angular_velocity,
            temperature=temperature,
            acceleration_clock=(
                "iio_scan_timestamp_ns" if acceleration is not None and "timestamp_ns" in channels
                else "iio_scan_timestamp_s" if acceleration is not None else None
            ),
            angular_velocity_clock=(
                "iio_scan_timestamp_ns" if angular_velocity is not None and "timestamp_ns" in channels
                else "iio_scan_timestamp_s" if angular_velocity is not None else None
            ),
            clock_metadata=((
                "iio_timestamp_encoding",
                "signed/int scan timestamp converted from ns to seconds"
                if "timestamp_ns" in channels
                else "scan timestamp expressed in seconds",
            ),),
        )
        self._sequence += 1
        return batch

    def stop(self) -> None:
        self._running = False


class VirtualIioProvider(IioBufferProvider):
    """Software-only IIO scan provider for fixtures and decoder integration tests."""

    def __init__(self, stream: BinaryIO, layout: IioScanLayout, *, frames_per_batch: int = 64) -> None:
        super().__init__(
            stream, layout, source="virtual-iio:injected-scan-stream",
            frames_per_batch=frames_per_batch,
        )


class _NonblockingIioStream:
    """Small os.read adapter that preserves EAGAIN instead of treating it as EOF."""

    def __init__(self, descriptor: int) -> None:
        self._descriptor = descriptor

    def fileno(self) -> int:
        return self._descriptor

    def read(self, size: int) -> bytes:
        return os.read(self._descriptor, size)

    def close(self) -> None:
        if self._descriptor >= 0:
            os.close(self._descriptor)
            self._descriptor = -1


def load_iio_scan_layout(path: str | Path) -> IioScanLayout:
    """Load an explicit, reviewed scan layout; never infer sysfs or device settings."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    allowed = {
        "frame_size", "channels", "acceleration_unit", "angular_velocity_unit", "temperature_clock"
    }
    if not isinstance(data, dict) or set(data) - allowed:
        raise ValueError("IIO layout must be an object with only documented fields")
    if not isinstance(data.get("channels"), list):
        raise TypeError("IIO layout channels must be a list")
    channels = []
    channel_fields = {"role", "byte_offset", "struct_format", "scale", "offset", "unit"}
    for item in data["channels"]:
        if not isinstance(item, dict) or set(item) - channel_fields or not {
            "role", "byte_offset", "struct_format"
        }.issubset(item):
            raise ValueError("IIO layout channel has missing or unknown fields")
        channels.append(IioChannel(**item))
    return IioScanLayout(
        data.get("frame_size"), tuple(channels),
        data.get("acceleration_unit"), data.get("angular_velocity_unit"),
        data.get("temperature_clock", "iio_scan_timestamp"),
    )


def iio_scan_layout_data(layout: IioScanLayout) -> dict[str, object]:
    """Return the complete normalized decoder contract for sidecar traceability."""
    return {
        "frame_size": layout.frame_size,
        "acceleration_unit": layout.acceleration_unit,
        "angular_velocity_unit": layout.angular_velocity_unit,
        "temperature_clock": layout.temperature_clock,
        "channels": [
            {
                "role": channel.role,
                "byte_offset": channel.byte_offset,
                "struct_format": channel.struct_format,
                "scale": channel.scale,
                "offset": channel.offset,
                "unit": channel.unit,
            }
            for channel in layout.channels
        ],
    }


class IioDeviceProvider:
    """Read an explicitly selected, externally preconfigured Linux IIO buffer.

    Source identity defaults to unspecified. No sysfs setting is written and the
    caller-supplied layout is not checked against device metadata.
    """

    def __init__(
        self,
        device_path: str | Path,
        layout: IioScanLayout,
        *,
        frames_per_batch: int = 64,
        read_timeout_s: float = 1.0,
    ) -> None:
        if not 0 < frames_per_batch <= _MAX_IIO_FRAMES_PER_BATCH:
            raise ValueError("frames_per_batch must be between 1 and 256")
        if not np.isfinite(read_timeout_s) or read_timeout_s <= 0:
            raise ValueError("IIO read timeout must be finite and positive")
        self.device_path = Path(device_path)
        self.layout = layout
        self.frames_per_batch = frames_per_batch
        self.read_timeout_s = read_timeout_s
        self._source = f"iio:{self.device_path.name}"
        self._source_kind: RecordingKind = "unspecified"
        self._stream: _NonblockingIioStream | None = None
        self._decoder: IioBufferProvider | None = None

    @property
    def source(self) -> str:
        return self._source

    @property
    def source_kind(self) -> RecordingKind:
        return self._source_kind

    def start(self, requested: CaptureConfiguration) -> CaptureConfiguration:
        if self._decoder is not None:
            raise RuntimeError("IIO provider is already running")
        descriptor = os.open(self.device_path, os.O_RDONLY | os.O_NONBLOCK)
        self._stream = _NonblockingIioStream(descriptor)
        self._decoder = IioBufferProvider(
            self._stream, self.layout, source=self._source,
            frames_per_batch=self.frames_per_batch,
        )
        try:
            return self._decoder.start(requested)
        except (OSError, RuntimeError, ValueError):
            self.stop()
            raise

    def read_batch(self, max_samples: int = 256) -> ProviderBatch | None:
        if self._decoder is None or self._stream is None:
            raise RuntimeError("IIO provider has not been started")
        ready, _, _ = select.select([self._stream], [], [], self.read_timeout_s)
        if not ready:
            raise TimeoutError("IIO buffer read timed out")
        return self._decoder.read_batch(max_samples)

    def stop(self) -> None:
        if self._decoder is not None:
            self._decoder.stop()
            self._decoder = None
        if self._stream is not None:
            self._stream.close()
            self._stream = None
