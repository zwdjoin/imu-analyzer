"""Small, dependency-free data models used by the standalone Collector."""

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class AccessInfo:
    exists: bool
    readable: bool
    read_mode_bits: bool
    mode_octal: str | None
    error: str | None = None


@dataclass(frozen=True)
class ChannelInfo:
    sensor: str
    axis: str
    raw_path: str
    scale_path: str | None
    offset_path: str | None
    raw_access: AccessInfo
    scale_access: AccessInfo
    offset_access: AccessInfo
    unit: str | None


@dataclass
class DeviceInfo:
    selector: str
    path: str
    name: str | None
    channels: dict[str, dict[str, ChannelInfo]] = field(default_factory=dict)
    temperature: ChannelInfo | None = None
    sampling_frequency: dict[str, str | None] = field(default_factory=dict)
    scan_elements: dict[str, dict[str, Any]] = field(default_factory=dict)
    attributes: dict[str, str | None] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        return value


@dataclass(frozen=True)
class SensorSample:
    sensor: str
    sequence: int
    sensor_timestamp_ns: int | None
    sensor_clock: str
    host_read_start_monotonic_ns: int
    host_read_end_monotonic_ns: int
    host_observed_monotonic_ns: int
    raw: dict[str, int]
    physical: dict[str, float | None]
    unit: str | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class GapRecord:
    sensor: str
    sequence: int
    host_observed_monotonic_ns: int
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
