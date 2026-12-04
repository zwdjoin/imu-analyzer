"""Typed containers for immutable raw IMU samples."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
import numpy.typing as npt

Axis = Literal["x", "y", "z"]
FloatArray = npt.NDArray[np.float64]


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
    """Acceleration and angular velocity samples, with independent clocks."""

    acceleration: SensorAxis
    angular_velocity: SensorAxis
    source: str
    metadata: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if not self.source.strip():
            raise ValueError("source must not be empty")
