"""Command line interface for the standalone Python 3.10 Collector."""

import argparse
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

from . import __version__
from .config import load_config
from .discovery import discover_devices
from .errors import CollectorError
from .models import GapRecord, SensorSample
from .provider import SysfsPollingProvider
from .recording import write_recording

_LOG = logging.getLogger("imu_collector")


def _json_print(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="imu-collector", description="Read-only standalone IIO sysfs collector (C1)"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    version = sub.add_parser("version", help="show collector version and Python compatibility")
    version.set_defaults(action="version")
    discover = sub.add_parser("discover", help="enumerate IIO devices and read-only capabilities")
    discover.add_argument(
        "--root", default="/sys/bus/iio/devices", help="IIO sysfs directory (default: %(default)s)"
    )
    discover.add_argument("--json", action="store_true", dest="as_json")
    discover.set_defaults(action="discover")
    inspect = sub.add_parser(
        "inspect", help="inspect one discovered device by current selector or name"
    )
    inspect.add_argument("--root", default="/sys/bus/iio/devices")
    inspect.add_argument(
        "--device", required=True, help="device selector, exact path, or exact name"
    )
    inspect.set_defaults(action="inspect")
    capture = sub.add_parser(
        "capture", help="perform bounded read-only sysfs polling and save a local recording"
    )
    capture.add_argument(
        "--config", required=True, help="JSON configuration with explicit primary device paths"
    )
    capture.add_argument(
        "--source-kind",
        choices=("unspecified", "simulated"),
        default="unspecified",
        help="declare a simulated fixture only when the selected sysfs tree is synthetic",
    )
    capture.set_defaults(action="capture")
    diagnostics = sub.add_parser("diagnostics", help="summarize a capture sidecar")
    diagnostics.add_argument("recording", help="recording sidecar path or data file path")
    diagnostics.set_defaults(action="diagnostics")
    return parser


def _find_device(root: Path, selector: str) -> dict[str, Any]:
    devices = discover_devices(root)
    matches = [item for item in devices if selector in (item.selector, item.path, item.name)]
    if len(matches) != 1:
        raise CollectorError(
            f"device selector must identify exactly one discovered device; found {len(matches)}"
        )
    return matches[0].to_dict()


def _capture(config_path: Path, source_kind: str = "unspecified") -> dict[str, Any]:
    config = load_config(config_path)
    logging.basicConfig(
        level=getattr(logging, config.log_level),
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stderr,
    )
    provider = SysfsPollingProvider(config, source_kind=source_kind)
    samples: list[SensorSample] = []
    gaps: list[GapRecord] = []
    end_at = time.monotonic() + config.duration_s
    next_poll = time.monotonic()
    _LOG.info(
        "capture started: provider=sysfs_polling sensors=%s source=%s",
        ",".join(provider.active_sensors()),
        source_kind,
    )
    while time.monotonic() < end_at and any(
        provider.can_read_more(sensor) for sensor in provider.active_sensors()
    ):
        for sensor in provider.active_sensors():
            if not provider.can_read_more(sensor):
                continue
            sample, gap = provider.sample_attempt(sensor)
            if sample is not None:
                samples.append(sample)
            if gap is not None:
                gaps.append(gap)
        next_poll += config.poll_interval_s
        remaining = next_poll - time.monotonic()
        if remaining > 0 and time.monotonic() < end_at:
            time.sleep(remaining)
        elif remaining < -config.poll_interval_s:
            # Avoid a tight catch-up loop after a slow sysfs read.
            next_poll = time.monotonic()
    diagnostics = provider.diagnostics()
    saved = write_recording(
        config.output, config.output_format, provider.metadata, samples, gaps, diagnostics
    )
    _LOG.info("capture completed: samples=%d gaps=%d", len(samples), len(gaps))
    return {
        "result": "ok",
        "source_kind": source_kind,
        "samples": len(samples),
        "gaps": len(gaps),
        "diagnostics": diagnostics,
        "files": saved,
    }


def _diagnostics(path: Path) -> dict[str, Any]:
    sidecar = (
        path
        if path.name.endswith(".metadata.json")
        else path.with_suffix(path.suffix + ".metadata.json")
    )
    try:
        document = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise CollectorError(f"cannot read recording metadata {sidecar}: {exc}") from exc
    return {
        "sidecar": str(sidecar),
        "source": document.get("metadata", {}).get("source"),
        "diagnostics": document.get("diagnostics"),
        "data_file_sha256": document.get("data_file_sha256"),
    }


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.action == "version":
            print(f"imu-collector {__version__} (Python >=3.10, standard library only)")
            return 0
        if args.action == "discover":
            devices = [device.to_dict() for device in discover_devices(Path(args.root))]
            if args.as_json:
                _json_print({"devices": devices})
            else:
                if not devices:
                    print("No IIO devices found.")
                for device in devices:
                    roles = [role for role, channels in device["channels"].items() if channels]
                    if device["temperature"]:
                        roles.append("temperature")
                    print(
                        "{} name={!r} roles={} path={}".format(
                            device["selector"],
                            device["name"],
                            ",".join(roles) or "none",
                            device["path"],
                        )
                    )
                    for issue in device["errors"]:
                        print(f"  warning: {issue}")
            return 0
        if args.action == "inspect":
            _json_print(_find_device(Path(args.root), args.device))
            return 0
        if args.action == "capture":
            result = _capture(Path(args.config), source_kind=args.source_kind)
            _json_print(result)
            return 0
        if args.action == "diagnostics":
            _json_print(_diagnostics(Path(args.recording)))
            return 0
    except CollectorError as exc:
        print(f"imu-collector: error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("imu-collector: interrupted; partial output was not published", file=sys.stderr)
        return 130
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
