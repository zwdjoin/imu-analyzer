"""Read-only, timestamp-audited polling of explicitly configured IIO sysfs raw files."""
from __future__ import annotations

import json
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..models import RecordingKind, SensorAxis
from .core import (
    CaptureConfiguration,
    ConfigurationSetting,
    ProviderBatch,
    ProviderGap,
    TemperatureBatch,
)

_HOST_CLOCK = "CLOCK_MONOTONIC host observation; sensor timestamp unavailable"


@dataclass(frozen=True, slots=True)
class SysfsRawChannel:
    """One raw sysfs attribute and an explicit read-only raw-to-physical transform."""

    raw_path: Path | str
    unit: str
    scale: float | None = None
    scale_path: Path | str | None = None
    offset: float = 0.0
    offset_path: Path | str | None = None

    def __post_init__(self) -> None:
        raw_path = Path(self.raw_path)
        scale_path = Path(self.scale_path) if self.scale_path is not None else None
        offset_path = Path(self.offset_path) if self.offset_path is not None else None
        if not raw_path.is_absolute():
            raise ValueError("sysfs raw path must be absolute")
        if scale_path is not None and not scale_path.is_absolute():
            raise ValueError("sysfs scale path must be absolute")
        if offset_path is not None and not offset_path.is_absolute():
            raise ValueError("sysfs offset path must be absolute")
        if (self.scale is None) == (scale_path is None):
            raise ValueError("provide exactly one of an explicit scale or read-only scale path")
        if scale_path is None and (
            isinstance(self.scale, bool) or not isinstance(self.scale, (float, int))
            or not math.isfinite(self.scale) or self.scale == 0
        ):
            raise ValueError("explicit sysfs scale must be finite and non-zero")
        if offset_path is not None and self.offset != 0:
            raise ValueError("provide either an explicit offset or a read-only offset path")
        if isinstance(self.offset, bool) or not isinstance(self.offset, (float, int)) or not math.isfinite(self.offset):
            raise ValueError("explicit sysfs offset must be finite")
        if not isinstance(self.unit, str) or not self.unit.strip():
            raise ValueError("sysfs channel unit must not be empty")
        object.__setattr__(self, "raw_path", raw_path)
        object.__setattr__(self, "scale_path", scale_path)
        object.__setattr__(self, "offset_path", offset_path)


@dataclass(frozen=True, slots=True)
class SysfsObservedSetting:
    """A configuration attribute sampled read-only when capture starts."""

    name: str
    path: Path | str
    unit: str | None = None

    def __post_init__(self) -> None:
        path = Path(self.path)
        if not isinstance(self.name, str) or not self.name.strip() or not path.is_absolute():
            raise ValueError("sysfs observed setting requires a name and absolute path")
        if self.unit is not None and (not isinstance(self.unit, str) or not self.unit.strip()):
            raise ValueError("sysfs observed setting unit must not be empty")
        object.__setattr__(self, "path", path)


@dataclass(frozen=True, slots=True)
class SysfsPollingLayout:
    """Explicit ACC/GYRO axis mapping, optional temperature, and observed settings."""

    acceleration: tuple[SysfsRawChannel, SysfsRawChannel, SysfsRawChannel]
    angular_velocity: tuple[SysfsRawChannel, SysfsRawChannel, SysfsRawChannel]
    temperature: SysfsRawChannel | None = None
    observed_settings: tuple[SysfsObservedSetting, ...] = ()
    source_name: str = "sysfs-iio:explicit-profile"

    def __post_init__(self) -> None:
        if len(self.acceleration) != 3 or len(self.angular_velocity) != 3:
            raise ValueError("sysfs acceleration and angular velocity require x/y/z mappings")
        for sensor, channels in (
            ("acceleration", self.acceleration),
            ("angular_velocity", self.angular_velocity),
        ):
            if len({channel.unit for channel in channels}) != 1:
                raise ValueError(f"sysfs {sensor} axes must use one consistent unit")
        if self.temperature is not None and self.temperature.unit != "degC":
            raise ValueError("sysfs temperature transform must produce degC")
        if not self.source_name.startswith("sysfs-iio:"):
            raise ValueError("sysfs source name must start with sysfs-iio:")
        names = [setting.name for setting in self.observed_settings]
        if len(names) != len(set(names)):
            raise ValueError("sysfs observed setting names must be unique")
        raw_paths = [
            str(channel.raw_path)
            for channels in (self.acceleration, self.angular_velocity)
            for channel in channels
        ]
        if self.temperature is not None:
            raw_paths.append(str(self.temperature.raw_path))
        if len(raw_paths) != len(set(raw_paths)):
            raise ValueError("sysfs raw channel paths must be unique")
        configuration_paths = {
            str(path)
            for channel in [*self.acceleration, *self.angular_velocity, self.temperature]
            if channel is not None
            for path in (channel.scale_path, channel.offset_path)
            if path is not None
        }
        configuration_paths.update(str(setting.path) for setting in self.observed_settings)
        if set(raw_paths).intersection(configuration_paths):
            raise ValueError("sysfs raw paths cannot also be configuration paths")


def sysfs_polling_layout_data(layout: SysfsPollingLayout) -> dict:
    """Return a stable, serializable description of every explicitly read path."""

    def channel_data(channel: SysfsRawChannel) -> dict:
        return {
            "raw_path": str(channel.raw_path),
            "unit": channel.unit,
            "scale": channel.scale,
            "scale_path": str(channel.scale_path) if channel.scale_path else None,
            "offset": channel.offset,
            "offset_path": str(channel.offset_path) if channel.offset_path else None,
        }

    return {
        "source_name": layout.source_name,
        "timestamp_policy": _HOST_CLOCK,
        "acceleration": {axis: channel_data(channel) for axis, channel in zip("xyz", layout.acceleration)},
        "angular_velocity": {axis: channel_data(channel) for axis, channel in zip("xyz", layout.angular_velocity)},
        "temperature": channel_data(layout.temperature) if layout.temperature else None,
        "observed_settings": [
            {"name": setting.name, "path": str(setting.path), "unit": setting.unit}
            for setting in layout.observed_settings
        ],
    }


def load_sysfs_polling_layout(path: str | Path) -> SysfsPollingLayout:
    """Load an explicit sysfs profile. It does not discover devices or write attributes."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    allowed = {"source_name", "acceleration", "angular_velocity", "temperature", "observed_settings"}
    if not isinstance(data, dict) or set(data) - allowed:
        raise ValueError("sysfs layout must be an object with only documented fields")

    def channel(item: object) -> SysfsRawChannel:
        fields = {"raw_path", "unit", "scale", "scale_path", "offset", "offset_path"}
        if not isinstance(item, dict) or set(item) - fields or not {"raw_path", "unit"}.issubset(item):
            raise ValueError("sysfs channel requires raw_path and unit")
        return SysfsRawChannel(**item)

    def vector(item: object, name: str) -> tuple[SysfsRawChannel, SysfsRawChannel, SysfsRawChannel]:
        if not isinstance(item, dict) or set(item) != {"x", "y", "z"}:
            raise ValueError(f"sysfs {name} must define exactly x, y and z")
        return tuple(channel(item[axis]) for axis in "xyz")  # type: ignore[return-value]

    raw_settings = data.get("observed_settings", [])
    if not isinstance(raw_settings, list):
        raise TypeError("sysfs observed_settings must be a list")
    settings = []
    for item in raw_settings:
        if not isinstance(item, dict) or set(item) - {"name", "path", "unit"} or not {"name", "path"}.issubset(item):
            raise ValueError("sysfs observed setting requires name and path")
        settings.append(SysfsObservedSetting(**item))

    raw_temperature = data.get("temperature")
    return SysfsPollingLayout(
        acceleration=vector(data.get("acceleration"), "acceleration"),
        angular_velocity=vector(data.get("angular_velocity"), "angular_velocity"),
        temperature=channel(raw_temperature) if raw_temperature is not None else None,
        observed_settings=tuple(settings),
        source_name=data.get("source_name", "sysfs-iio:explicit-profile"),
    )


class SysfsPollingProvider:
    """Poll explicitly mapped sysfs raw files without enabling or opening IIO buffers.

    Timestamps are host ``CLOCK_MONOTONIC`` observation midpoints, never sensor
    timestamps. Every read's raw/converted value and start/end/duration is included
    in batch clock metadata. The provider remains ``unspecified`` until source
    provenance is independently verified.
    """

    def __init__(
        self,
        layout: SysfsPollingLayout,
        *,
        poll_interval_s: float = 1 / 104,
        clock_ns: Callable[[], int] | None = None,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        if not math.isfinite(poll_interval_s) or poll_interval_s <= 0:
            raise ValueError("host poll interval must be finite and positive")
        self.layout = layout
        self.poll_interval_s = poll_interval_s
        self._clock_ns = clock_ns or (lambda: time.clock_gettime_ns(time.CLOCK_MONOTONIC))
        self._sleep = sleeper
        self._source = layout.source_name
        self._sequence = 0
        self._running = False
        self._next_scale_offset: dict[SysfsRawChannel, tuple[float, float]] = {}
        self._configuration = CaptureConfiguration()
        self._next_poll_ns: int | None = None
        self._previous_cycle_start_ns: int | None = None

    @property
    def source(self) -> str:
        return self._source

    @property
    def source_kind(self) -> RecordingKind:
        return "unspecified"

    def start(self, requested: CaptureConfiguration) -> CaptureConfiguration:
        if self._running:
            raise RuntimeError("sysfs provider is already running")
        channels = [
            (f"acceleration.{axis}", channel)
            for axis, channel in zip("xyz", self.layout.acceleration, strict=True)
        ] + [
            (f"angular_velocity.{axis}", channel)
            for axis, channel in zip("xyz", self.layout.angular_velocity, strict=True)
        ]
        if self.layout.temperature is not None:
            channels.append(("temperature", self.layout.temperature))
        settings: dict[str, ConfigurationSetting] = {item.name: item for item in requested.settings}
        scale_offset: dict[SysfsRawChannel, tuple[float, float]] = {}
        try:
            for channel_name, channel in channels:
                scale = channel.scale if channel.scale_path is None else self._read_float(channel.scale_path)
                offset = channel.offset if channel.offset_path is None else self._read_float(channel.offset_path)
                if not math.isfinite(scale) or scale == 0 or not math.isfinite(offset):
                    raise ValueError(f"invalid transform values for {channel.raw_path}")
                scale_offset[channel] = (scale, offset)
                for label, path, value, unit in (
                    ("scale", channel.scale_path, scale, f"{channel.unit}/LSB"),
                    ("offset", channel.offset_path, offset, "raw LSB"),
                ):
                    if path is None:
                        continue
                    name = f"sysfs.{channel_name}.{label}"
                    previous = settings.get(name)
                    settings[name] = ConfigurationSetting(
                        name,
                        previous.requested if previous is not None else None,
                        value,
                        unit,
                        "observed",
                    )
            for observed in self.layout.observed_settings:
                value_text = observed.path.read_text(encoding="ascii").strip()
                if not value_text:
                    raise ValueError(f"empty sysfs setting {observed.path}")
                try:
                    value: str | float | int = float(value_text)
                except ValueError:
                    value = value_text
                else:
                    if not math.isfinite(value):
                        raise ValueError(f"non-finite sysfs setting {observed.path}")
                    if value.is_integer():
                        value = int(value)
                previous = settings.get(observed.name)
                if previous is not None:
                    settings[observed.name] = ConfigurationSetting(
                        observed.name, previous.requested, value, observed.unit, "observed"
                    )
                else:
                    settings[observed.name] = ConfigurationSetting(
                        observed.name, None, value, observed.unit, "observed"
                    )
        except (OSError, UnicodeError, ValueError):
            self._next_scale_offset.clear()
            raise
        self._next_scale_offset = scale_offset
        self._configuration = CaptureConfiguration(tuple(settings.values()))
        self._sequence = 0
        self._next_poll_ns = None
        self._previous_cycle_start_ns = None
        self._running = True
        return self._configuration

    @staticmethod
    def _read_float(path: Path) -> float:
        value = float(path.read_text(encoding="ascii").strip())
        if not math.isfinite(value):
            raise ValueError(f"non-finite sysfs setting {path}")
        return value

    def _read_channel(self, name: str, channel: SysfsRawChannel) -> tuple[float | None, dict]:
        start_ns = self._clock_ns()
        observation = {
            "channel": name,
            "raw_path": str(channel.raw_path),
            "started_ns": start_ns,
        }
        try:
            text = channel.raw_path.read_text(encoding="ascii").strip()
            raw = int(text, 10)
            scale, offset = self._next_scale_offset[channel]
            converted = (raw + offset) * scale
            if not math.isfinite(converted):
                raise ValueError("converted sysfs sample is non-finite")
            observation.update({"raw": raw, "converted": converted, "unit": channel.unit})
            return converted, observation
        except (OSError, UnicodeError, ValueError, OverflowError) as exc:
            observation["error"] = f"{type(exc).__name__}: {exc}"
            return None, observation
        finally:
            end_ns = self._clock_ns()
            observation["ended_ns"] = end_ns
            if end_ns < start_ns:
                observation["clock_error"] = "CLOCK_MONOTONIC moved backwards during read"
                observation["duration_ns"] = None
            else:
                observation["duration_ns"] = end_ns - start_ns

    def _read_vector(self, sensor: str, channels: tuple[SysfsRawChannel, ...]) -> tuple[SensorAxis | None, list[dict], list[dict]]:
        values: list[float] = []
        observations: list[dict] = []
        errors: list[dict] = []
        for axis, channel in zip("xyz", channels, strict=True):
            value, observation = self._read_channel(f"{sensor}.{axis}", channel)
            observations.append(observation)
            if value is None:
                errors.append(observation)
            else:
                values.append(value)
        if errors:
            return None, observations, errors
        timestamp_ns = (observations[0]["started_ns"] + observations[-1]["ended_ns"]) // 2
        timestamp_s = timestamp_ns / 1_000_000_000
        axis = SensorAxis(
            np.asarray([timestamp_s]),
            np.asarray([values[0]]),
            np.asarray([values[1]]),
            np.asarray([values[2]]),
            channels[0].unit,
        )
        return axis, observations, errors

    def read_batch(self, max_samples: int = 256) -> ProviderBatch:
        if not self._running:
            raise RuntimeError("sysfs provider has not been started")
        if max_samples <= 0:
            raise ValueError("max_samples must be positive")
        if self._next_poll_ns is not None:
            remaining_ns = self._next_poll_ns - self._clock_ns()
            if remaining_ns > 0:
                self._sleep(remaining_ns / 1_000_000_000)
        cycle_start_ns = self._clock_ns()
        observed_interval_ns = (
            cycle_start_ns - self._previous_cycle_start_ns
            if self._previous_cycle_start_ns is not None else None
        )
        gaps: list[ProviderGap] = []
        observations: list[dict] = []
        failed: dict[str, list[dict]] = {}
        acc, acc_reads, acc_errors = self._read_vector("acceleration", self.layout.acceleration)
        observations.extend(acc_reads)
        if acc_errors:
            failed["acceleration"] = acc_errors
            gaps.append(ProviderGap(
                "acceleration", "one or more sysfs raw axis reads failed",
                acc_reads[0]["started_ns"] / 1e9, acc_reads[-1]["ended_ns"] / 1e9,
            ))
        gyro, gyro_reads, gyro_errors = self._read_vector("angular_velocity", self.layout.angular_velocity)
        observations.extend(gyro_reads)
        if gyro_errors:
            failed["angular_velocity"] = gyro_errors
            gaps.append(ProviderGap(
                "angular_velocity", "one or more sysfs raw axis reads failed",
                gyro_reads[0]["started_ns"] / 1e9, gyro_reads[-1]["ended_ns"] / 1e9,
            ))
        temp = None
        if self.layout.temperature is not None:
            temp_value, temp_observation = self._read_channel("temperature", self.layout.temperature)
            observations.append(temp_observation)
            if temp_value is None:
                failed["temperature"] = [temp_observation]
                gaps.append(ProviderGap(
                    "temperature", "sysfs temperature raw read failed",
                    temp_observation["started_ns"] / 1e9,
                    temp_observation["ended_ns"] / 1e9,
                ))
            else:
                temp_time = (temp_observation["started_ns"] + temp_observation["ended_ns"]) / 2e9
                temp = TemperatureBatch([temp_time], [temp_value], _HOST_CLOCK)
        cycle_end_ns = self._clock_ns()
        timestamp_policy = {
            "clock": "CLOCK_MONOTONIC",
            "sensor_timestamps_available": False,
            "vector_timestamp_policy": "midpoint of first axis read start and last axis read end",
            "temperature_timestamp_policy": "raw read start/end midpoint",
            "poll_interval_requested_ns": round(self.poll_interval_s * 1e9),
            "poll_interval_observed_ns": observed_interval_ns,
            "cycle_start_ns": cycle_start_ns,
            "cycle_end_ns": cycle_end_ns,
            "cycle_duration_ns": max(0, cycle_end_ns - cycle_start_ns),
            "reads": observations,
            "failed_reads": failed,
            "duplicate_sensor_sample_detection": "unavailable_without_sensor_timestamp_or_sequence",
            "hardware_sample_loss_detection": "unavailable_from_sysfs_raw_polling",
        }
        self._sequence += 1
        self._previous_cycle_start_ns = cycle_start_ns
        self._next_poll_ns = cycle_start_ns + round(self.poll_interval_s * 1e9)
        return ProviderBatch(
            sequence=self._sequence - 1,
            acceleration=acc,
            angular_velocity=gyro,
            temperature=temp,
            gaps=tuple(gaps),
            acceleration_clock=_HOST_CLOCK if acc is not None else None,
            angular_velocity_clock=_HOST_CLOCK if gyro is not None else None,
            clock_metadata=(("sysfs_observation", json.dumps(timestamp_policy, sort_keys=True, separators=(",", ":"))),),
        )

    def stop(self) -> None:
        self._running = False
