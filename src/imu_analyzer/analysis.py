"""Basic sample statistics for the M1 workflow."""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

from .models import SensorAxis


@dataclass(frozen=True, slots=True)
class ChannelStatistics:
    peak: float
    rms: float
    sample_count: int
    duration_s: float
    unit: str
    component: str = "raw"

    def to_dict(self) -> dict[str, float | int | str]:
        return asdict(self)


def calculate_statistics(
    sensor: SensorAxis,
    start_s: float | None = None,
    end_s: float | None = None,
) -> dict[str, ChannelStatistics]:
    """Compute raw Peak=max(abs(x)) and RMS on inclusive time bounds."""
    start = float(sensor.timestamps_s[0] if start_s is None else start_s)
    end = float(sensor.timestamps_s[-1] if end_s is None else end_s)
    if not np.isfinite([start, end]).all() or start > end:
        raise ValueError("selection start and end must be finite and ordered")
    if start < sensor.timestamps_s[0] or end > sensor.timestamps_s[-1]:
        raise ValueError("selection is outside the sensor time range")
    selected = (sensor.timestamps_s >= start) & (sensor.timestamps_s <= end)
    if not selected.any():
        raise ValueError("selection contains no samples")
    timestamps = sensor.timestamps_s[selected]
    duration = float(timestamps[-1] - timestamps[0])
    result: dict[str, ChannelStatistics] = {}
    for name in ("x", "y", "z"):
        values = getattr(sensor, name)[selected]
        result[name] = ChannelStatistics(
            peak=float(np.max(np.abs(values))),
            rms=float(np.sqrt(np.mean(np.square(values, dtype=np.float64)))),
            sample_count=int(values.size),
            duration_s=duration,
            unit=sensor.unit,
        )
    return result
