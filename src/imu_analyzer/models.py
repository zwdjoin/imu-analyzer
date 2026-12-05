"""Typed containers for immutable raw IMU samples."""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

import numpy as np
import numpy.typing as npt

Axis = Literal["x", "y", "z"]
RecordingKind = Literal["simulated", "measured", "unspecified"]
FloatArray = npt.NDArray[np.float64]

if TYPE_CHECKING:
    from .temperature import TemperatureSeries


def _immutable_vector(
    values: npt.ArrayLike,
    name: str,
    *,
    strictly_increasing: bool = False,
) -> FloatArray:
    vector = np.array(values, dtype=np.float64, copy=True)
    if vector.ndim != 1 or vector.size == 0:
        raise ValueError(f"{name} must be a non-empty one-dimensional array")
    if not np.isfinite(vector).all():
        raise ValueError(f"{name} contains a non-finite value")
    if strictly_increasing and np.any(np.diff(vector) <= 0):
        raise ValueError(f"{name} must be strictly increasing")
    vector.setflags(write=False)
    return vector


@dataclass(frozen=True, slots=True)
class SensorAxis:
    """One sensor's independent monotonic time axis and three channels."""

    timestamps_s: FloatArray
    x: FloatArray
    y: FloatArray
    z: FloatArray
    unit: str

    def __post_init__(self) -> None:
        timestamps = _immutable_vector(
            self.timestamps_s,
            "timestamps_s",
            strictly_increasing=True,
        )
        channels = tuple(_immutable_vector(values, name) for name, values in (("x", self.x), ("y", self.y), ("z", self.z)))
        if any(values.size != timestamps.size for values in channels):
            raise ValueError("each channel must have one sample per timestamp")
        if not self.unit.strip():
            raise ValueError("unit must not be empty")
        object.__setattr__(self, "timestamps_s", timestamps)
        for name, values in zip(("x", "y", "z"), channels, strict=True):
            object.__setattr__(self, name, values)

    @property
    def sample_count(self) -> int:
        return int(self.timestamps_s.size)

    @property
    def duration_s(self) -> float:
        return float(self.timestamps_s[-1] - self.timestamps_s[0])


@dataclass(frozen=True, slots=True)
class ImuRecording:
    """Raw sensor samples and explicit recording provenance on independent clocks."""

    acceleration: SensorAxis
    angular_velocity: SensorAxis
    source: str
    metadata: tuple[tuple[str, str], ...] = ()
    temperature: TemperatureSeries | None = None
    source_kind: RecordingKind | None = None
    source_declaration: str | None = None
    source_verification_basis: str | None = None
    source_classification_basis: str | None = None

    def __post_init__(self) -> None:
        if not self.source.strip():
            raise ValueError("source must not be empty")
        source_kind = self.source_kind
        # Preserve the M1/M3 simulator convention while making all other sources
        # explicitly unknown unless their acquisition metadata says otherwise.
        if source_kind is None:
            source_kind = "simulated" if self.source.startswith("simulator:") else "unspecified"
            basis = (
                "legacy simulator: source prefix"
                if source_kind == "simulated"
                else "no explicit source classification"
            )
            object.__setattr__(self, "source_kind", source_kind)
            object.__setattr__(self, "source_classification_basis", basis)
        if not isinstance(source_kind, str) or source_kind not in {
            "simulated", "measured", "unspecified"
        }:
            raise ValueError("source_kind must be simulated, measured or unspecified")
        if self.source_classification_basis is None:
            object.__setattr__(self, "source_classification_basis", "explicit recording metadata")
        elif not self.source_classification_basis.strip():
            raise ValueError("source_classification_basis must be a non-empty string")
        for value, name in (
            (self.source_declaration, "source_declaration"),
            (self.source_verification_basis, "source_verification_basis"),
        ):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{name} must be a non-empty string or None")
        if source_kind == "measured" and not (
            self.source_declaration and self.source_declaration.strip()
            and self.source_verification_basis and self.source_verification_basis.strip()
        ):
            raise ValueError(
                "measured recordings require a source declaration and verification basis"
            )
        if self.temperature is not None:
            from .temperature import TemperatureSeries

            if not isinstance(self.temperature, TemperatureSeries):
                raise TypeError("temperature must be a TemperatureSeries or None")
