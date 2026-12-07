"""Shared acquisition contract; providers never silently align or fill raw samples."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

import numpy as np

from ..models import ImuRecording, RecordingKind, SensorAxis
from ..temperature import TemperatureSeries

SensorName = Literal["acceleration", "angular_velocity", "temperature", "stream"]
ConfigStatus = Literal["observed", "simulated", "unknown"]


@dataclass(frozen=True, slots=True)
class ConfigurationSetting:
    """Requested and effective values, with the origin of the effective value."""

    name: str
    requested: str | float | int | None
    effective: str | float | int | None
    unit: str | None = None
    effective_status: ConfigStatus = "unknown"

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("configuration setting name must not be empty")
        if self.effective_status not in {"observed", "simulated", "unknown"}:
            raise ValueError("effective_status must be observed, simulated or unknown")
        if self.effective_status == "unknown" and self.effective is not None:
            raise ValueError("unknown effective configuration must not have a value")
        if self.effective_status == "observed" and self.effective is None:
            raise ValueError("observed effective configuration requires a value")
        for value in (self.requested, self.effective):
            if isinstance(value, float) and not np.isfinite(value):
                raise ValueError("numeric configuration values must be finite")


@dataclass(frozen=True, slots=True)
class CaptureConfiguration:
    settings: tuple[ConfigurationSetting, ...] = ()

    def __post_init__(self) -> None:
        names = [setting.name for setting in self.settings]
        if len(names) != len(set(names)):
            raise ValueError("configuration setting names must be unique")


@dataclass(frozen=True, slots=True)
class ProviderGap:
    sensor: SensorName
    reason: str
    start_time_s: float | None = None
    end_time_s: float | None = None
    missing_samples: int | None = None
    missing_batches: int | None = None

    def __post_init__(self) -> None:
        if self.sensor not in {"acceleration", "angular_velocity", "temperature", "stream"}:
            raise ValueError("gap sensor is invalid")
        if not self.reason.strip():
            raise ValueError("gap reason must not be empty")
        bounds = (self.start_time_s, self.end_time_s)
        if any(value is not None and not np.isfinite(value) for value in bounds):
            raise ValueError("gap times must be finite")
        if all(value is not None for value in bounds) and self.start_time_s > self.end_time_s:
            raise ValueError("gap start must not be after gap end")
        if self.missing_samples is not None and self.missing_samples < 0:
            raise ValueError("missing sample count must be non-negative")
        if self.missing_batches is not None and self.missing_batches < 0:
            raise ValueError("missing batch count must be non-negative")


@dataclass(frozen=True, slots=True)
class TemperatureBatch:
    timestamps_s: np.ndarray
    temperature_c: np.ndarray
    source_clock: str

    def __post_init__(self) -> None:
        times = np.array(self.timestamps_s, dtype=np.float64, copy=True)
        values = np.array(self.temperature_c, dtype=np.float64, copy=True)
        if times.ndim != 1 or not times.size or not np.isfinite(times).all():
            raise ValueError("temperature batch timestamps must be a non-empty finite vector")
        if np.any(np.diff(times) <= 0):
            raise ValueError("temperature batch timestamps must be strictly increasing")
        if values.shape != times.shape or not np.isfinite(values).all():
            raise ValueError("temperature batch values must be finite and match timestamps")
        if not self.source_clock.strip():
            raise ValueError("temperature source clock must not be empty")
        times.setflags(write=False)
        values.setflags(write=False)
        object.__setattr__(self, "timestamps_s", times)
        object.__setattr__(self, "temperature_c", values)


@dataclass(frozen=True, slots=True)
class ProviderRawSample:
    """Exact source integer values retained beside their physical-value batch."""

    sensor: Literal["acceleration", "angular_velocity", "temperature"]
    sequence: int
    timestamp_ns: int
    source_clock: str
    raw_values: tuple[tuple[str, int], ...]

    def __post_init__(self) -> None:
        axes = {
            "acceleration": {"x", "y", "z"},
            "angular_velocity": {"x", "y", "z"},
            "temperature": {"value"},
        }
        if self.sensor not in axes:
            raise ValueError("raw sample sensor is invalid")
        if (
            not isinstance(self.sequence, int)
            or isinstance(self.sequence, bool)
            or self.sequence < 0
        ):
            raise ValueError("raw sample sequence must be non-negative")
        if isinstance(self.timestamp_ns, bool) or not isinstance(self.timestamp_ns, int):
            raise TypeError("raw sample timestamp_ns must be an integer")
        if not self.source_clock.strip():
            raise ValueError("raw sample source clock must not be empty")
        keys = [key for key, _ in self.raw_values]
        if set(keys) != axes[self.sensor] or len(keys) != len(set(keys)):
            raise ValueError("raw sample axes must exactly match its sensor")
        if any(
            isinstance(value, bool) or not isinstance(value, int) for _, value in self.raw_values
        ):
            raise ValueError("raw sample values must be integers")


@dataclass(frozen=True, slots=True)
class ProviderBatch:
    sequence: int
    acceleration: SensorAxis | None = None
    angular_velocity: SensorAxis | None = None
    temperature: TemperatureBatch | None = None
    gaps: tuple[ProviderGap, ...] = ()
    acceleration_clock: str | None = None
    angular_velocity_clock: str | None = None
    clock_metadata: tuple[tuple[str, str], ...] = ()
    raw_samples: tuple[ProviderRawSample, ...] = ()

    def __post_init__(self) -> None:
        if self.sequence < 0:
            raise ValueError("batch sequence must be non-negative")
        if not any(
            (
                self.acceleration,
                self.angular_velocity,
                self.temperature,
                self.gaps,
                self.raw_samples,
            )
        ):
            raise ValueError("batch must contain samples or an explicit gap")
        for name, samples, clock in (
            ("acceleration", self.acceleration, self.acceleration_clock),
            ("angular_velocity", self.angular_velocity, self.angular_velocity_clock),
        ):
            if samples is not None and clock is not None and not clock.strip():
                raise ValueError(f"{name} clock description must not be empty")
        keys = [key for key, _ in self.clock_metadata]
        if any(not key.strip() for key in keys) or len(keys) != len(set(keys)):
            raise ValueError("clock metadata keys must be non-empty and unique per batch")


@runtime_checkable
class Provider(Protocol):
    """Pull-based provider lifecycle. configure() must not imply hardware writes."""

    @property
    def source(self) -> str: ...

    @property
    def source_kind(self) -> RecordingKind: ...

    def start(self, requested: CaptureConfiguration) -> CaptureConfiguration: ...

    def read_batch(self, max_samples: int = 256) -> ProviderBatch | None: ...

    def stop(self) -> None: ...


class RecordingAssembler:
    """Collect provider batches while preserving each sensor's source clock."""

    def __init__(
        self,
        *,
        source: str,
        source_kind: RecordingKind,
        configuration: CaptureConfiguration,
        source_declaration: str | None = None,
        source_verification_basis: str | None = None,
        source_classification_basis: str | None = None,
        metadata: tuple[tuple[str, str], ...] = (),
    ) -> None:
        self.source = source
        self.source_kind = source_kind
        self.configuration = configuration
        self.source_declaration = source_declaration
        self.source_verification_basis = source_verification_basis
        self.source_classification_basis = source_classification_basis or (
            f"software provider {source}"
            if source_kind == "simulated"
            else "source classification supplied by capture operator"
        )
        self.metadata = metadata
        self._batches: list[ProviderBatch] = []
        self._last_sequence = -1
        self._last_times: dict[str, float] = {}
        self._sequence_gaps: list[ProviderGap] = []
        self._source_clock_names: dict[str, str] = {}
        self._sensor_units: dict[str, str] = {}

    def append(self, batch: ProviderBatch) -> None:
        if batch.sequence <= self._last_sequence:
            raise ValueError("provider batch sequence must increase")
        current_times: dict[str, float] = {}
        for name, samples in (
            ("acceleration", batch.acceleration),
            ("angular_velocity", batch.angular_velocity),
            ("temperature", batch.temperature),
        ):
            if samples is None:
                continue
            timestamps = samples.timestamps_s
            if name in self._last_times and timestamps[0] <= self._last_times[name]:
                raise ValueError(f"{name} timestamps must increase across batches")
            current_times[name] = float(timestamps[-1])
        current_clocks: dict[str, str] = {}
        if batch.acceleration is not None:
            current_clocks["acceleration"] = (
                batch.acceleration_clock or "provider_timestamp_seconds"
            )
        if batch.angular_velocity is not None:
            current_clocks["angular_velocity"] = (
                batch.angular_velocity_clock or "provider_timestamp_seconds"
            )
        if batch.temperature is not None:
            current_clocks["temperature"] = batch.temperature.source_clock
        for name, clock in current_clocks.items():
            previous_clock = self._source_clock_names.get(name)
            if previous_clock is not None and clock != previous_clock:
                raise ValueError(f"{name} source clock cannot change within a recording")
        for name, samples in (
            ("acceleration", batch.acceleration),
            ("angular_velocity", batch.angular_velocity),
        ):
            if samples is None:
                continue
            previous_unit = self._sensor_units.get(name)
            if previous_unit is not None and samples.unit != previous_unit:
                raise ValueError(f"{name} unit cannot change within a recording")
            self._sensor_units[name] = samples.unit
        if self._last_sequence >= 0 and batch.sequence > self._last_sequence + 1:
            self._sequence_gaps.append(
                ProviderGap(
                    "stream",
                    "provider batch sequence discontinuity",
                    missing_batches=batch.sequence - self._last_sequence - 1,
                )
            )
        self._last_times.update(current_times)
        self._source_clock_names.update(current_clocks)
        self._batches.append(batch)
        self._last_sequence = batch.sequence

    def finish(self) -> ImuRecording:
        acc = [batch.acceleration for batch in self._batches if batch.acceleration is not None]
        gyro = [
            batch.angular_velocity for batch in self._batches if batch.angular_velocity is not None
        ]
        temp = [batch.temperature for batch in self._batches if batch.temperature is not None]
        if not acc or not gyro:
            raise ValueError(
                "recording requires real ACC and GYRO samples; missing channels are not synthesized"
            )
        acceleration = _join_axes(acc)
        angular_velocity = _join_axes(gyro)
        temperature = None
        if temp:
            timestamps = np.concatenate([item.timestamps_s for item in temp])
            values = np.concatenate([item.temperature_c for item in temp])
            digest = hashlib.sha256(
                np.asarray(timestamps, dtype="<f8").tobytes()
                + np.asarray(values, dtype="<f8").tobytes()
            ).hexdigest()
            temperature = TemperatureSeries(
                timestamps,
                values,
                source=f"{self.source}:temperature",
                sha256=digest,
            )
        gap_data = [
            {
                "sensor": gap.sensor,
                "reason": gap.reason,
                "start_time_s": gap.start_time_s,
                "end_time_s": gap.end_time_s,
                "missing_samples": gap.missing_samples,
                "missing_batches": gap.missing_batches,
            }
            for gap in self._sequence_gaps
        ] + [
            {
                "sensor": gap.sensor,
                "reason": gap.reason,
                "start_time_s": gap.start_time_s,
                "end_time_s": gap.end_time_s,
                "missing_samples": gap.missing_samples,
                "missing_batches": gap.missing_batches,
            }
            for batch in self._batches
            for gap in batch.gaps
        ]
        settings = [
            {
                "name": setting.name,
                "requested": setting.requested,
                "effective": setting.effective,
                "effective_status": setting.effective_status,
                "unit": setting.unit,
            }
            for setting in self.configuration.settings
        ]
        metadata = dict(self.metadata)
        metadata["capture_configuration"] = json.dumps(
            settings, sort_keys=True, separators=(",", ":")
        )
        metadata["sample_gaps"] = json.dumps(gap_data, sort_keys=True, separators=(",", ":"))
        metadata["source_clocks"] = json.dumps(_source_clocks(self._batches), sort_keys=True)
        clock_metadata = [
            {"sequence": batch.sequence, "metadata": dict(batch.clock_metadata)}
            for batch in self._batches
            if batch.clock_metadata
        ]
        metadata["source_clock_metadata"] = json.dumps(clock_metadata, sort_keys=True)
        return ImuRecording(
            acceleration,
            angular_velocity,
            self.source,
            tuple(sorted(metadata.items())),
            temperature,
            self.source_kind,
            self.source_declaration,
            self.source_verification_basis,
            self.source_classification_basis,
        )


def _join_axes(axes: list[SensorAxis]) -> SensorAxis:
    if any(axis.unit != axes[0].unit for axis in axes[1:]):
        raise ValueError("sensor units cannot change within a recording")
    return SensorAxis(
        np.concatenate([axis.timestamps_s for axis in axes]),
        *(np.concatenate([getattr(axis, channel) for axis in axes]) for channel in "xyz"),
        axes[0].unit,
    )


def _source_clocks(batches: list[ProviderBatch]) -> dict[str, list[str]]:
    clocks: dict[str, set[str]] = {
        "acceleration": set(),
        "angular_velocity": set(),
        "temperature": set(),
    }
    for batch in batches:
        if batch.acceleration is not None:
            clocks["acceleration"].add(batch.acceleration_clock or "provider_timestamp_seconds")
        if batch.angular_velocity is not None:
            clocks["angular_velocity"].add(
                batch.angular_velocity_clock or "provider_timestamp_seconds"
            )
        if batch.temperature is not None:
            clocks["temperature"].add(batch.temperature.source_clock)
    return {name: sorted(values) for name, values in clocks.items()}
