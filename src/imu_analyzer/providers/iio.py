"""Read-only IIO scan decoder with an injectable binary stream for virtual tests.

This module does not discover devices, write sysfs configuration, or open hardware.
The stream adapter and scan layout can be supplied by an authorized device layer later.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from itertools import pairwise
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
        if self.frame_size <= 0 or not self.channels:
            raise ValueError("IIO scan layout requires a positive frame size and channels")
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
        frames_per_batch: int = 64,
    ) -> None:
        if not source.startswith("virtual-iio:"):
            raise ValueError("software IIO streams must be explicitly marked virtual-iio:")
        if frames_per_batch <= 0:
            raise ValueError("frames_per_batch must be positive")
        self._stream = stream
        self.layout = layout
        self._source = source
        self.frames_per_batch = frames_per_batch
        self._sequence = 0
        self._running = False
        self._remainder = bytearray()

    @property
    def source(self) -> str:
        return self._source

    @property
    def source_kind(self) -> RecordingKind:
        return "simulated"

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
        frame_count = min(max_samples, self.frames_per_batch)
        needed = frame_count * self.layout.frame_size
        while len(self._remainder) < needed:
            chunk = self._stream.read(needed - len(self._remainder))
            if not chunk:
                break
            self._remainder.extend(chunk)
        complete_bytes = len(self._remainder) - len(self._remainder) % self.layout.frame_size
        if complete_bytes == 0:
            if self._remainder:
                raise ValueError("IIO stream ended with a truncated scan frame")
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
