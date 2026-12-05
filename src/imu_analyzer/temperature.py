"""Explicit timestamped temperature input for thermal sensor calibration."""
from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .models import FloatArray, SensorAxis


@dataclass(frozen=True, slots=True)
class TemperatureSeries:
    """Temperature samples on their own monotonic time axis."""

    timestamps_s: FloatArray
    temperature_c: FloatArray
    source: str
    sha256: str

    def __post_init__(self) -> None:
        times = np.array(self.timestamps_s, dtype=np.float64, copy=True)
        temperatures = np.array(self.temperature_c, dtype=np.float64, copy=True)
        if times.ndim != 1 or times.size < 2 or not np.isfinite(times).all():
            raise ValueError("temperature timestamps must contain at least two finite values")
        if np.any(np.diff(times) <= 0):
            raise ValueError("temperature timestamps must be strictly increasing")
        if temperatures.shape != times.shape or not np.isfinite(temperatures).all():
            raise ValueError("temperature values must be finite and match the timestamps")
        if not isinstance(self.source, str) or not self.source.strip():
            raise ValueError("temperature source must not be empty")
        if len(self.sha256) != 64 or any(char not in "0123456789abcdef" for char in self.sha256):
            raise ValueError("temperature source sha256 must be lowercase hexadecimal")
        times.setflags(write=False)
        temperatures.setflags(write=False)
        object.__setattr__(self, "timestamps_s", times)
        object.__setattr__(self, "temperature_c", temperatures)

    def interpolate(self, sensor: SensorAxis) -> FloatArray:
        """Interpolate to sensor samples, refusing to extrapolate beyond input."""
        requested = sensor.timestamps_s
        if requested[0] < self.timestamps_s[0] or requested[-1] > self.timestamps_s[-1]:
            raise ValueError(
                "temperature series must cover the full sensor time range; extrapolation is not allowed"
            )
        result = np.interp(requested, self.timestamps_s, self.temperature_c)
        result.setflags(write=False)
        return result


def load_temperature_csv(source: str | Path) -> TemperatureSeries:
    """Read exactly ``time_s,temperature_c`` rows and retain source digest."""
    path = Path(source)
    try:
        payload = path.read_bytes()
        text = payload.decode("utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise ValueError(f"cannot read temperature CSV {path}: {exc}") from exc
    reader = csv.DictReader(text.splitlines())
    if reader.fieldnames != ["time_s", "temperature_c"]:
        raise ValueError("temperature CSV header must be exactly time_s,temperature_c")
    timestamps: list[float] = []
    temperatures: list[float] = []
    for row in reader:
        if None in row or set(row) != {"time_s", "temperature_c"}:
            raise ValueError(f"temperature CSV row {reader.line_num} has an invalid column count")
        try:
            timestamp = float(row["time_s"].strip())
            temperature = float(row["temperature_c"].strip())
        except (AttributeError, ValueError) as exc:
            raise ValueError(f"temperature CSV row {reader.line_num} must contain numeric values") from exc
        if not np.isfinite([timestamp, temperature]).all():
            raise ValueError(f"temperature CSV row {reader.line_num} must contain finite values")
        timestamps.append(timestamp)
        temperatures.append(temperature)
    try:
        return TemperatureSeries(
            np.asarray(timestamps),
            np.asarray(temperatures),
            str(path),
            hashlib.sha256(payload).hexdigest(),
        )
    except ValueError as exc:
        raise ValueError(f"invalid temperature CSV {path}: {exc}") from exc
