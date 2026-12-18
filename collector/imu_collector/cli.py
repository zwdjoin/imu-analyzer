"""Command line interface for the standalone Python 3.10 Collector."""

import argparse
import json
import logging
import os
import platform
import signal
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from . import __version__
from .build_info import BUILD_COMMIT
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
    stream = sub.add_parser(
        "stream",
        help="send bounded read-only sysfs polling batches to an Analyzer Collector v1 listener",
    )
    stream.add_argument("--config", required=True, help="JSON device/network configuration")
    stream.set_defaults(action="stream")
    status = sub.add_parser("status", help="read the latest bounded stream status snapshot")
    status.add_argument("--file", default="imu-collector-status.json", help="status JSON file")
    status.set_defaults(action="status")
    diagnostics = sub.add_parser("diagnostics", help="summarize a capture sidecar")
    diagnostics.add_argument("recording", help="recording sidecar path or data file path")
    diagnostics.set_defaults(action="diagnostics")
    for command, help_text in (
        ("plan-iio-buffer", "show a read-only, ownership-aware IIO buffer operation plan"),
        ("capture-iio-buffer", "plan or explicitly execute bounded IIO buffer capture"),
    ):
        iio = sub.add_parser(command, help=help_text)
        iio.add_argument(
            "--config", required=True, help="strict English JSON IIO buffer configuration"
        )
        iio.add_argument("--duration", type=float, help="bounded capture duration in seconds")
        iio.add_argument("--output", help="CSV output path; must not already exist")
        iio.add_argument("--device-acc", help="exact discovered IIO selector, path or name")
        iio.add_argument("--device-gyro", help="exact discovered IIO selector, path or name")
        iio.add_argument(
            "--device-temp", help="optional exact discovered temperature IIO selector/path/name"
        )
        iio.add_argument(
            "--acc-rate", type=float, help="read-only expected ACC sampling rate in Hz"
        )
        iio.add_argument(
            "--gyro-rate", type=float, help="read-only expected GYRO sampling rate in Hz"
        )
        iio.add_argument("--buffer-length", type=int, help="requested per-device buffer length")
        iio.add_argument("--watermark", type=int, help="requested per-device buffer watermark")
        iio.add_argument("--tcp-host", help="optional Ubuntu Analyzer TCP listener host")
        iio.add_argument("--tcp-port", type=int, help="optional Ubuntu Analyzer TCP listener port")
        iio.add_argument(
            "--execute",
            action="store_true",
            help="arm capture; hardware writes require a separate operator authorization",
        )
        iio.add_argument("--confirm-plan-sha256", help="exact digest printed by the read-only plan")
        iio.set_defaults(action=command)
    return parser


def _iio_capture_config(args):
    from .iio_capture import load_iio_capture_config

    device_overrides = {
        sensor: value
        for sensor, value in (
            ("acceleration", args.device_acc),
            ("angular_velocity", args.device_gyro),
            ("temperature", args.device_temp),
        )
        if value is not None
    }
    rate_overrides = {
        sensor: value
        for sensor, value in (
            ("acceleration", args.acc_rate),
            ("angular_velocity", args.gyro_rate),
        )
        if value is not None
    }
    return load_iio_capture_config(
        Path(args.config),
        device_overrides=device_overrides,
        rate_overrides=rate_overrides,
        output_override=Path(args.output) if args.output else None,
        duration_override=args.duration,
        buffer_length_override=args.buffer_length,
        watermark_override=args.watermark,
        tcp_host_override=args.tcp_host,
        tcp_port_override=args.tcp_port,
    )


def _iio_plan_or_capture(args, *, stop_requested=lambda: False) -> dict[str, Any]:
    from .iio_capture import _operation_plan, execute_capture, make_lifecycle

    config = _iio_capture_config(args)
    lifecycle = make_lifecycle(config)
    if args.action == "plan-iio-buffer" and args.execute:
        raise CollectorError(
            "plan-iio-buffer is read-only; use capture-iio-buffer for explicitly armed execution"
        )
    plan = _operation_plan(config, lifecycle)
    result = {"plan": plan, "plan_sha256": plan["plan_sha256"]}
    if not args.execute:
        result["mode"] = "read_only_plan"
        result["writes_performed"] = False
        return result
    if not args.confirm_plan_sha256:
        raise CollectorError(
            "--execute requires --confirm-plan-sha256 matching the displayed read-only plan"
        )
    capture = execute_capture(
        config, args.confirm_plan_sha256, lifecycle=lifecycle, stop_requested=stop_requested
    )
    return {"mode": "executed", "plan_sha256": lifecycle.plan_sha256, "capture": capture}


def _iio_plan_or_capture_with_sigterm_cleanup(args) -> dict[str, Any]:
    if (
        args.action != "capture-iio-buffer"
        or not args.execute
        or threading.current_thread() is not threading.main_thread()
    ):
        return _iio_plan_or_capture(args)

    previous_handler = signal.getsignal(signal.SIGTERM)
    requested = False

    def request_stop(_signum, _frame):
        nonlocal requested
        requested = True

    signal.signal(signal.SIGTERM, request_stop)
    try:
        return _iio_plan_or_capture(args, stop_requested=lambda: requested)
    finally:
        signal.signal(signal.SIGTERM, previous_handler)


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
    if config.output is None:
        raise CollectorError("capture requires an output path")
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


def _stream(config_path: Path) -> dict[str, Any]:
    config = load_config(config_path, require_output=False)
    if not config.server_host or config.server_port is None or not config.device_id:
        raise CollectorError("stream config requires server_host, server_port and device_id")
    logging.basicConfig(
        level=getattr(logging, config.log_level),
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stderr,
    )
    provider = SysfsPollingProvider(config, source_kind=config.source_kind)
    if not {"acceleration", "angular_velocity"}.issubset(provider.active_sensors()):
        raise CollectorError("stream requires selected acceleration and angular_velocity devices")

    from imu_wire.protocol import StreamSpec

    from .iio_buffer import IioBatch, IioGap, IioSample
    from .reliable_stream import CollectorRuntimeControl, ReliableCollectorSender
    from .tcp_client import CollectorTcpClient

    streams: list[StreamSpec] = []
    for sensor, stream_id, axes in (
        ("acceleration", 1, ("x", "y", "z")),
        ("angular_velocity", 2, ("x", "y", "z")),
        ("temperature", 3, ("value",)),
    ):
        device = provider.selected[sensor]
        if device is None:
            continue
        channels = (
            device.channels[sensor]
            if sensor != "temperature"
            else {"value": device.temperature}
        )
        units = {channel.unit for channel in channels.values() if channel is not None}
        if len(units) != 1 or None in units:
            raise CollectorError(f"{sensor} channels do not provide one explicit physical unit")
        streams.append(
            StreamSpec(
                stream_id,
                sensor,
                axes,
                next(iter(units)),
                "CLOCK_MONOTONIC:host_observation",
                (1 << len(axes)) - 1,
                "host_observation",
            )
        )

    device_snapshot = {
        sensor: {
            "selector": device.selector,
            "name": device.name,
            "path": device.path,
            "sampling_frequency": device.sampling_frequency.get(sensor),
        }
        for sensor, device in provider.selected.items()
        if device is not None
    }
    collector_instance_id = uuid.uuid4().hex
    runtime_control = CollectorRuntimeControl(
        {
            "device_id": config.device_id,
            "collector_instance_id": collector_instance_id,
            "collector_build_commit": BUILD_COMMIT,
            "provider": "sysfs_polling",
            "source_kind": config.source_kind,
            "devices": device_snapshot,
        }
    )
    requested = [{"name": "sysfs_poll_interval_s", "value": config.poll_interval_s, "unit": "s"}]
    effective = [
        {
            "name": f"sampling_frequency_{sensor}_hz",
            "value": device.sampling_frequency.get(sensor),
            "unit": "Hz",
            "status": (
                config.source_kind
                if config.source_kind == "simulated" and device.sampling_frequency.get(sensor) is not None
                else "observed" if device.sampling_frequency.get(sensor) is not None else "unknown"
            ),
        }
        for sensor, device in provider.selected.items()
        if device is not None
    ]

    def make_client() -> CollectorTcpClient:
        return CollectorTcpClient(
            config.server_host,
            config.server_port,
            device_id=config.device_id,
            streams=tuple(streams),
            source_kind=config.source_kind,
            source_declaration="read-only sysfs polling; XYZ axes are read sequentially",
            requested_configuration=requested,
            effective_configuration=effective,
            device_metadata={
                "provider": "sysfs_polling",
                "collector_build_commit": BUILD_COMMIT,
                "collector_instance_id": collector_instance_id,
                "timestamp_semantics": "host monotonic midpoint of sequential axis reads; not sensor time",
                "inter_sensor_synchronization": False,
                "poll_interval_s": config.poll_interval_s,
                "devices": device_snapshot,
            },
            connect_timeout_s=config.socket_timeout_s,
            socket_timeout_s=config.socket_timeout_s,
            command_handler=runtime_control.handle,
        )

    encoder = make_client()
    sender = ReliableCollectorSender(
        make_client,
        encoder,
        max_batches=config.queue_max_batches,
        max_bytes=config.queue_max_bytes,
        max_reconnect_attempts=config.reconnect_attempts,
        reconnect_initial_s=config.reconnect_initial_s,
        reconnect_max_s=config.reconnect_max_s,
    )
    attempts = 0
    sample_counts = {sensor: 0 for sensor in provider.active_sensors()}
    gap_counts = {sensor: 0 for sensor in provider.active_sensors()}
    end_at = time.monotonic() + config.duration_s
    next_poll = time.monotonic()
    _LOG.info(
        "stream started: provider=sysfs_polling destination=%s:%d source=%s",
        config.server_host,
        config.server_port,
        config.source_kind,
    )
    status_path = config.status_file or (config_path.resolve().parent / "imu-collector-status.json")
    sender.start()
    try:
        while time.monotonic() < end_at and any(
            provider.can_read_more(sensor) for sensor in provider.active_sensors()
        ):
            if sender.snapshot()["state"] == "failed":
                break
            if not runtime_control.active:
                status_snapshot = sender.snapshot()
                status_snapshot["capture_state"] = "stopped"
                _write_status(status_path, status_snapshot)
                next_poll = time.monotonic()
                time.sleep(min(config.poll_interval_s, 0.25))
                continue
            samples: list[IioSample] = []
            gaps: list[IioGap] = []
            for sensor in provider.active_sensors():
                if not provider.can_read_more(sensor):
                    continue
                sample, gap = provider.sample_attempt(sensor)
                if sample is not None:
                    samples.append(
                        IioSample(
                            sensor,
                            sample.sequence,
                            sample.host_observed_monotonic_ns,
                            "CLOCK_MONOTONIC:host_observation",
                            sample.raw,
                            sample.physical,
                            sample.unit or "",
                        )
                    )
                    sample_counts[sensor] += 1
                if gap is not None:
                    gaps.append(
                        IioGap(sensor, gap.sequence, gap.host_observed_monotonic_ns, gap.reason)
                    )
                    gap_counts[sensor] += 1
            sender.submit(IioBatch(attempts, 1, tuple(samples), tuple(gaps)))
            attempts += 1
            status_snapshot = sender.snapshot()
            status_snapshot["capture_state"] = "running"
            _write_status(status_path, status_snapshot)
            next_poll += config.poll_interval_s
            remaining = next_poll - time.monotonic()
            if remaining > 0 and time.monotonic() < end_at:
                time.sleep(remaining)
            elif remaining < -config.poll_interval_s:
                next_poll = time.monotonic()
    except (OSError, ValueError) as exc:
        raise CollectorError(f"Collector TCP stream failed: {exc}") from exc
    finally:
        status = sender.finish(timeout_s=max(15.0, config.socket_timeout_s * 4))
        status["capture_state"] = "stopped"
        _write_status(status_path, status)
    if status["state"] == "failed":
        raise CollectorError(f"Collector TCP stream stopped: {status.get('last_error') or 'retry limit reached'}")
    _LOG.info("stream completed: batches=%d samples=%s gaps=%s", attempts, sample_counts, gap_counts)
    return {
        "result": "ok",
        "source_kind": config.source_kind,
        "destination": f"{config.server_host}:{config.server_port}",
        "timestamp_kind": "host_observation",
        "sensor_timestamps_available": False,
        "batches": attempts,
        "samples": sample_counts,
        "gaps": gap_counts,
        "diagnostics": provider.diagnostics(),
        "status_file": str(status_path),
        "network_status": status,
    }


def _write_status(path: Path, status: dict[str, object]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            json.dump(status, handle, ensure_ascii=False, sort_keys=True, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
    except (OSError, TypeError, ValueError) as exc:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise CollectorError(f"cannot write Collector status {path}: {exc}") from exc


def _status(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CollectorError(f"cannot read Collector status {path}: {exc}") from exc
    if not isinstance(document, dict):
        raise CollectorError("Collector status file must contain a JSON object")
    document["status_file"] = str(path)
    return document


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
    if not isinstance(document, dict) or not isinstance(document.get("metadata"), dict):
        raise CollectorError("recording sidecar must contain a metadata object")
    metadata = document["metadata"]
    configuration = metadata.get("configuration_snapshot", {})
    if not isinstance(configuration, dict):
        raise CollectorError("recording configuration snapshot must be an object")
    effective = configuration.get("effective_configuration", {})
    if not isinstance(effective, dict):
        effective = {}
    diagnostics = document.get("diagnostics")
    observed_rate: dict[str, Any] = {}
    observed_ranges: dict[str, Any] = {}
    if isinstance(diagnostics, dict):
        for sensor, values in diagnostics.items():
            if not isinstance(values, dict):
                continue
            if "host_observation_frequency_hz" in values:
                observed_rate[sensor] = values["host_observation_frequency_hz"]
            if "host_observation_time_range_ns" in values:
                observed_ranges[sensor] = values["host_observation_time_range_ns"]
    configured_rate = effective.get("sampling_frequency", {})
    return {
        "sidecar": str(sidecar),
        "data_file": document.get("data_file"),
        "format": document.get("format"),
        "software": {
            "name": "imu-collector",
            "version": metadata.get("collector_version", __version__),
            "build_commit": metadata.get("collector_build_commit", BUILD_COMMIT),
            "python_runtime": platform.python_version(),
        },
        "source": metadata.get("source"),
        "devices": metadata.get("devices"),
        "configuration_snapshot": configuration,
        "sampling_interpretation": {
            "configured_sampling_frequency_hz": configured_rate,
            "host_observation_frequency_hz": observed_rate,
            "host_observation_time_range_ns": observed_ranges,
            "hardware_output_frequency_proven": False,
            "hardware_sample_loss_or_duplicate_count_proven": False,
            "note": "sysfs raw polling measures user-space observations, not sensor conversion timing or FIFO completeness",
        },
        "diagnostics": diagnostics,
        "data_file_sha256": document.get("data_file_sha256"),
    }


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.action == "version":
            print(
                f"imu-collector {__version__} build_commit={BUILD_COMMIT} "
                f"runtime_python={platform.python_version()} "
                "(Python >=3.10, standard library only)"
            )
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
        if args.action == "stream":
            _json_print(_stream(Path(args.config)))
            return 0
        if args.action == "status":
            _json_print(_status(Path(args.file)))
            return 0
        if args.action == "diagnostics":
            _json_print(_diagnostics(Path(args.recording)))
            return 0
        if args.action in ("plan-iio-buffer", "capture-iio-buffer"):
            result = _iio_plan_or_capture_with_sigterm_cleanup(args)
            _json_print(result)
            return (
                128 + signal.SIGTERM
                if result.get("capture", {}).get("result") == "interrupted"
                else 0
            )
    except CollectorError as exc:
        print(f"imu-collector: error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt as exc:
        if isinstance(exc.__cause__, CollectorError):
            print(f"imu-collector: error: {exc.__cause__}", file=sys.stderr)
        print(
            "imu-collector: interrupted; inspect the output and metadata sidecar before retrying",
            file=sys.stderr,
        )
        return 130
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
