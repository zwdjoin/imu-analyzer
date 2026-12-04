"""Command-line entry points for the M1 import and statistics workflow."""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"


from .csv_io import CsvFormatError


def _parser() -> argparse.ArgumentParser:
    from .simulator import Scenario

    parser = argparse.ArgumentParser(prog="imu-analyzer", description="Import, simulate, and inspect six-axis IMU recordings")
    commands = parser.add_subparsers(dest="command", required=True)

    simulate = commands.add_parser("simulate", help="generate a repeatable six-axis CSV recording")
    simulate.add_argument("output", type=Path)
    simulate.add_argument("--seed", type=int, default=0)
    simulate.add_argument("--duration", type=float, default=2.0, help="recording duration in seconds")
    simulate.add_argument("--acc-rate", type=float, default=100.0, help="acceleration sample rate in Hz")
    simulate.add_argument("--gyro-rate", type=float, default=80.0, help="angular velocity sample rate in Hz")
    simulate.add_argument("--scenario", choices=[scenario.value for scenario in Scenario], default=Scenario.BACKGROUND.value)

    commands.add_parser("gui", help="open the desktop waveform viewer")

    analyze = commands.add_parser("analyze", help="print selected raw channel statistics as JSON")
    analyze.add_argument("input", type=Path)
    analyze.add_argument("--start", type=float, help="inclusive selection start time in seconds")
    analyze.add_argument("--end", type=float, help="inclusive selection end time in seconds")
    analyze.add_argument("--output", type=Path, help="optional path for an unchanged CSV copy with metadata")
    return parser


def run(arguments: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(arguments)
    try:
        if args.command == "gui":
            from .ui import main

            return main()
        from .analysis import calculate_statistics
        from .csv_io import load_csv, save_csv
        from .simulator import Scenario, simulate_csv

        if args.command == "simulate":
            samples = simulate_csv(
                args.output,
                seed=args.seed,
                duration_s=args.duration,
                acceleration_rate_hz=args.acc_rate,
                angular_rate_hz=args.gyro_rate,
                scenario=Scenario(args.scenario),
            )
            print(json.dumps({"output": str(args.output), "samples": samples}, ensure_ascii=False))
            return 0

        recording = load_csv(args.input)
        if args.start is not None and args.end is None:
            raise ValueError("--end is required when --start is supplied")
        if args.end is not None and args.start is None:
            raise ValueError("--start is required when --end is supplied")
        if args.output:
            save_csv(args.output, recording)
        result = {
            "source": recording.source,
            "metadata": dict(recording.metadata),
            "acceleration": {
                "unit": recording.acceleration.unit,
                "sample_count": recording.acceleration.sample_count,
                "statistics": {name: stat.to_dict() for name, stat in calculate_statistics(recording.acceleration, args.start, args.end).items()},
            },
            "angular_velocity": {
                "unit": recording.angular_velocity.unit,
                "sample_count": recording.angular_velocity.sample_count,
                "statistics": {name: stat.to_dict() for name, stat in calculate_statistics(recording.angular_velocity, args.start, args.end).items()},
            },
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (CsvFormatError, OSError, ValueError) as exc:
        print(f"imu-analyzer: {exc}", file=sys.stderr)
        return 2


def main() -> None:
    raise SystemExit(run())
