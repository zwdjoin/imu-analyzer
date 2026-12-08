#!/usr/bin/env python3
"""C5 metadata-only companion to scripts/tbox_imu_readonly_check.sh."""
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import re
import subprocess
import sys

sys.dont_write_bytecode = True

BUFFER_NAMES = {"enable", "length", "watermark", "data_available", "scan_bytes",
                "length_align_bytes", "hwfifo_enabled", "hwfifo_watermark",
                "hwfifo_watermark_min", "hwfifo_watermark_max"}
CONFIG_ATTR = re.compile(
    r"(?:in_(?:accel|anglvel|gyro|temp)(?:_[xyz])?_)?"
    r"(?:sampling_frequency(?:_available)?|scale(?:_available)?|offset(?:_available)?)"
    r"|current_timestamp_clock|available_timestamp_clock|timestamp_clock|scan_bytes|hwfifo_(?:enabled|watermark(?:_min|_max)?|overrun_count)"
)


def observe(function, *args):
    try:
        return {"value": function(*args)}
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def read(path):
    return path.read_text(encoding="ascii").strip()


def metadata(path):
    return {entry.name: observe(read, entry) for entry in sorted(path.iterdir())
            if CONFIG_ATTR.fullmatch(entry.name)}


def buffers(path):
    return {directory.name: {entry.name: observe(read, entry)
                             for entry in sorted(directory.iterdir())
                             if entry.name in BUFFER_NAMES}
            for directory in sorted(path.iterdir())
            if re.fullmatch(r"buffer(?:\d+)?", directory.name) and directory.is_dir()}


def hal_pids():
    result = {"pids": [], "permission_errors": 0}
    for path in Path("/proc").iterdir():
        if not path.name.isdecimal():
            continue
        try:
            name = (path / "comm").read_text().strip()
            if name == "sensor_hal_daemon" or (
                name == "sensor_hal_daem"
                and (path / "exe").readlink().name == "sensor_hal_daemon"
            ):
                result["pids"].append(int(path.name))
        except FileNotFoundError:
            continue
        except PermissionError:
            result["permission_errors"] += 1
    result["pids"].sort()
    return result


def collector(argv, package, *command):
    run = subprocess.run(
        [sys.executable, "-I", "-B", str(package), *command], cwd=argv.cwd,
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=40, check=False,
    )
    try:
        output = json.loads(run.stdout) if run.stdout.strip() else None
    except json.JSONDecodeError:
        output = run.stdout
    return {"exit_code": run.returncode, "stdout": output, "stderr": run.stderr}


def layout_summary(layout):
    cursor = 0
    channels = []
    for channel in layout.channels:
        entry = asdict(channel)
        entry["padding_before_bytes"] = channel.byte_offset - cursor
        cursor = channel.byte_offset + channel.scan_type.storage_bytes
        channels.append(entry)
    return {"parser_stride_bytes": layout.frame_size, "channels": channels,
            "tail_padding_bytes": layout.frame_size - cursor}


def gather(args, report):
    package = args.zipapp.resolve(strict=True)
    with package.open("rb") as handle:
        digest = hashlib.sha256()
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    sha = digest.hexdigest()
    report["artifact"] = {"path": str(package), "sha256": sha,
                          "size_bytes": package.stat().st_size,
                          "expected_sha256": args.sha256, "matched": sha == args.sha256}
    if sha != args.sha256:
        raise ValueError("zipapp SHA-256 differs from operator-supplied trusted digest")
    sys.path.insert(0, str(package))
    from imu_collector.discovery import discover_devices
    from imu_collector.iio_buffer import IioScanLayout, IioScanType
    from imu_collector.iio_capture import build_plan_spec, load_iio_capture_config
    from imu_collector.iio_lifecycle import AndroidInitHalController, LocalIioLifecycleOps

    ops = LocalIioLifecycleOps()
    report["cli"] = {
        name: observe(collector, args, package, *command)
        for name, command in {
            "version": ["version"], "help": ["--help"],
            "plan_help": ["plan-iio-buffer", "--help"],
            "discover": ["discover", "--root", str(args.root), "--json"],
        }.items()
    }
    report["hal"] = {"android_init_state": observe(AndroidInitHalController().state),
                     "process_snapshot": observe(hal_pids)}
    report["devices"] = devices = []
    for device in discover_devices(args.root):
        path = Path(device.path)
        item = device.to_dict()
        devices.append(item)
        item["identity_probe"] = observe(ops.device_identity, path)
        item["resolved_sysfs_path"] = str(path.resolve())
        item["fd_probe"] = observe(lambda: asdict(ops.probe_device_fds(Path("/dev") / path.name)))
        if "mirror" in f"{path} {path.resolve()} {device.name}".casefold():
            item["additional_metadata"] = "mirror excluded from supplemental configuration reads"
            continue
        item["configuration"] = observe(metadata, path)
        item["buffers"] = observe(buffers, path)
        item["decoded_types"] = {
            name: observe(lambda: asdict(IioScanType.parse(attrs.get("type"))))
            for name, attrs in device.scan_elements.items()
        }
        item["currently_enabled_parser_layout"] = observe(
            lambda: layout_summary(IioScanLayout.from_device_info(
                device, timestamp_unit="ns", clock_id="structural_only"
            ))
        )
        item["inspect"] = observe(collector, args, package, "inspect", "--root", str(args.root),
                                  "--device", device.selector)
    report["config_status"] = "not_supplied"
    if args.config:
        config_file = args.config.resolve(strict=True)
        parsed = observe(load_iio_capture_config, config_file)
        report["config_status"] = "parsed" if "value" in parsed else parsed
        if "value" in parsed:
            report["proposed_layout_and_blockers"] = observe(build_plan_spec, parsed["value"])
            report["proposed_plan"] = observe(
                collector, args, package, "plan-iio-buffer", "--config", str(config_file)
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zipapp", type=Path)
    parser.add_argument("--sha256", required=True, help="Trusted digest for this exact zipapp")
    parser.add_argument("--config", type=Path, help="Operator-confirmed C5 primary-device config")
    parser.add_argument("--root", type=Path, default=Path("/sys/bus/iio/devices"))
    parser.add_argument("--cwd", type=Path, default=Path.cwd(), help="C5 plan working directory")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9a-fA-F]{64}", args.sha256):
        parser.error("--sha256 requires 64 hexadecimal digits")
    args.sha256 = args.sha256.lower()
    report = {"schema_version": 1, "evidence_kind": "operator_metadata_snapshot",
              "utc_time": datetime.now(timezone.utc).isoformat(),
              "runtime": {"machine": platform.machine(), "release": platform.release(),
                          "python": platform.python_version(), "libc": platform.libc_ver()},
              "iio_root": str(args.root), "config_path": str(args.config) if args.config else None,
              "kernel_stride_observed_from_samples": None,
              "actual_sample_rate_hz": None}
    result = observe(gather, args, report)
    report["status"] = "collection_error" if "error" in result else (
        "metadata_collected" if report["devices"] else "no_iio_devices_observed"
    )
    if "error" in result:
        report["error"] = result["error"]
    print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))
    return 2 if "error" in result else 0


if __name__ == "__main__":
    raise SystemExit(main())
