"""Command-line entry points for import, signal analysis, and report export."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import signal
import sys
import threading
from collections.abc import Sequence
from pathlib import Path

if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"


from .csv_io import CsvFormatError


def _iio_layout_metadata(layout) -> tuple[tuple[str, str], ...]:
    from .providers import iio_scan_layout_data

    serialized = json.dumps(
        iio_scan_layout_data(layout), sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    return (("iio_scan_layout", serialized), ("iio_scan_layout_sha256", digest))


def _sysfs_layout_metadata(layout) -> tuple[tuple[str, str], ...]:
    from .providers import sysfs_polling_layout_data

    serialized = json.dumps(
        sysfs_polling_layout_data(layout), sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    return (("sysfs_polling_layout", serialized), ("sysfs_polling_layout_sha256", digest))


def _add_event_capture_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--event-trigger-sensor", choices=("acceleration", "angular_velocity"),
        help="optionally save separate windows when raw axis peak crosses a threshold",
    )
    parser.add_argument("--event-trigger-threshold", type=float, help="threshold in sensor input units")
    parser.add_argument("--event-pre-seconds", type=float, help="requested receiver-time pre-trigger window")
    parser.add_argument("--event-post-seconds", type=float, help="requested receiver-time post-trigger window")
    parser.add_argument("--event-max-batches", type=int, default=4096)
    parser.add_argument("--event-max-samples", type=int, default=1_000_000)
    parser.add_argument("--event-max-bytes", type=int, default=64 * 1024 * 1024)
    parser.add_argument("--event-release-ratio", type=float, default=0.5)
    parser.add_argument("--source-declaration", help="operator's source statement; does not by itself classify data as measured")
    parser.add_argument("--source-verification-basis", help="recorded basis for checking the declared source")


def _make_event_recorder(args, *, metadata=()):
    from .event_capture import EventCaptureBuffer, EventTriggeredRecorder, PeakThresholdTrigger

    required = (
        args.event_trigger_sensor,
        args.event_trigger_threshold,
        args.event_pre_seconds,
        args.event_post_seconds,
    )
    if all(value is None for value in required):
        return None
    if any(value is None for value in required):
        raise ValueError(
            "event capture requires --event-trigger-sensor, --event-trigger-threshold, "
            "--event-pre-seconds and --event-post-seconds together"
        )
    buffer = EventCaptureBuffer(
        pre_seconds=args.event_pre_seconds,
        post_seconds=args.event_post_seconds,
        max_batches=args.event_max_batches,
        max_samples=args.event_max_samples,
        max_bytes=args.event_max_bytes,
    )
    trigger = PeakThresholdTrigger(
        sensor=args.event_trigger_sensor,
        threshold=args.event_trigger_threshold,
        release_ratio=args.event_release_ratio,
    )
    return EventTriggeredRecorder(
        buffer,
        trigger,
        lambda event_id: args.output.with_name(f"{args.output.stem}.{event_id}{args.output.suffix}"),
        metadata=metadata,
    )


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
    scenario_names = [scenario.value for scenario in Scenario]
    scenario_names += [value.replace("_", "-") for value in scenario_names]
    simulate.add_argument("--scenario", choices=scenario_names, default=Scenario.BACKGROUND.value)
    simulate.add_argument("--acc-noise", type=float, default=0.003)
    simulate.add_argument("--gyro-noise", type=float, default=0.2)
    simulate.add_argument("--event-amplitude", type=float, default=0.35)
    simulate.add_argument("--event-count", type=int, default=3)
    simulate.add_argument("--frequency", type=float, default=8.0)

    diagnose = commands.add_parser("diagnose", help="validate a CSV/JSON recording and export a traceable diagnostic")
    diagnose.add_argument("input", type=Path)
    diagnose.add_argument("--format", choices=("json", "markdown", "text"), default="text")
    diagnose.add_argument("--output", type=Path, help="new diagnostic report path; existing files are not overwritten")
    validate = commands.add_parser("validate", help="run repeatable simulated scenarios without claiming real-world accuracy")
    validate.add_argument("--scenario", default="all", choices=("all", *scenario_names))
    validate.add_argument("--seed", type=int, default=123)
    validate.add_argument("--duration", type=float, default=10.0)
    validate.add_argument("--acc-rate", type=float, default=100.0)
    validate.add_argument("--gyro-rate", type=float, default=80.0)
    validate.add_argument("--output-dir", type=Path, default=Path("imu-validation"))

    capture_tcp = commands.add_parser(
        "capture-tcp", help="capture a remote newline-delimited JSON IMU stream to CSV"
    )
    capture_tcp.add_argument("host", help="TCP server host; use 127.0.0.1 for a local stream")
    capture_tcp.add_argument("port", type=int)
    capture_tcp.add_argument("output", type=Path, help="new CSV path; existing files are not overwritten")
    capture_tcp.add_argument("--duration", type=float, help="stop after this many seconds")
    capture_tcp.add_argument("--max-batches", type=int, help="stop after receiving this many batches")
    capture_tcp.add_argument(
        "--unbounded", action="store_true",
        help="allow capture without a duration/batch limit; output storage can grow until Ctrl-C",
    )
    capture_tcp.add_argument("--connect-timeout", type=float, default=3.0)
    capture_tcp.add_argument("--read-timeout", type=float, default=1.0)
    capture_tcp.add_argument("--reconnect-attempts", type=int, default=3)
    capture_tcp.add_argument("--retry-delay", type=float, default=0.25)
    capture_tcp.add_argument("--max-line-bytes", type=int, default=1_048_576)
    _add_event_capture_arguments(capture_tcp)

    capture_collector = commands.add_parser(
        "capture-collector",
        help="listen for a versioned embedded Collector binary stream and capture to CSV",
    )
    capture_collector.add_argument("output", type=Path, help="new CSV path; existing files are not overwritten")
    capture_collector.add_argument("--listen-host", default="0.0.0.0", help="bind address; default accepts LAN interfaces")
    capture_collector.add_argument("--port", type=int, default=9101)
    capture_collector.add_argument("--duration", type=float, help="stop after this many seconds")
    capture_collector.add_argument("--max-batches", type=int, help="stop after receiving this many sample frames")
    capture_collector.add_argument("--unbounded", action="store_true", help="permit open-ended disk growth until the Collector ends")
    capture_collector.add_argument("--accept-timeout", type=float, default=300.0)
    capture_collector.add_argument("--read-timeout", type=float, default=2.0)
    capture_collector.add_argument("--max-samples-per-stream", type=int, default=256)
    _add_event_capture_arguments(capture_collector)

    capture_iio_virtual = commands.add_parser(
        "capture-iio-virtual", help="decode a software IIO scan fixture; never opens or configures hardware"
    )
    capture_iio_virtual.add_argument("scan", type=Path, help="binary fixture with interleaved IIO scan frames")
    capture_iio_virtual.add_argument("output", type=Path, help="new CSV path; existing files are not overwritten")
    capture_iio_virtual.add_argument("--frame-size", type=int, required=True)
    capture_iio_virtual.add_argument(
        "--channel", action="append", required=True,
        help="ROLE:OFFSET:FORMAT:SCALE:OFFSET:UNIT, e.g. timestamp_ns:0:<q:1:0:s",
    )
    capture_iio_virtual.add_argument("--max-batches", type=int)
    capture_iio_virtual.add_argument("--frames-per-batch", type=int, default=64)

    capture_iio = commands.add_parser(
        "capture-iio", help="read a selected preconfigured Linux IIO buffer; never writes device settings"
    )
    capture_iio.add_argument("device", type=Path, help="explicit read-only IIO buffer path, e.g. /dev/iio:device0")
    capture_iio.add_argument("layout", type=Path, help="explicit JSON scan layout; no sysfs auto-discovery")
    capture_iio.add_argument("output", type=Path, help="new CSV output path; existing files are not overwritten")
    capture_iio.add_argument("--duration", type=float, help="stop after this many seconds")
    capture_iio.add_argument("--max-batches", type=int, help="stop after this many batches")
    capture_iio.add_argument("--unbounded", action="store_true", help="explicitly permit open-ended disk growth")
    capture_iio.add_argument("--read-timeout", type=float, default=1.0)
    capture_iio.add_argument("--frames-per-batch", type=int, default=64)
    capture_iio.add_argument(
        "--request-config", action="append", default=[],
        help="record a requested value without writing it, as NAME=VALUE[:UNIT]; effective remains unknown",
    )
    _add_event_capture_arguments(capture_iio)

    capture_sysfs = commands.add_parser(
        "capture-sysfs",
        help="poll explicitly mapped IIO sysfs raw attributes read-only; never touches IIO buffers",
    )
    capture_sysfs.add_argument("layout", type=Path, help="explicit JSON path/scale map; no discovery or writes")
    capture_sysfs.add_argument("output", type=Path, help="new CSV output path; existing files are not overwritten")
    capture_sysfs.add_argument("--duration", type=float, help="stop after this many seconds")
    capture_sysfs.add_argument("--max-batches", type=int, help="stop after this many polling cycles")
    capture_sysfs.add_argument("--unbounded", action="store_true", help="explicitly permit open-ended disk growth")
    capture_sysfs.add_argument(
        "--poll-interval", type=float, default=1 / 104,
        help="host polling interval in seconds; does not configure the sensor ODR",
    )
    _add_event_capture_arguments(capture_sysfs)

    fit_calibration = commands.add_parser(
        "fit-calibration", help="fit a 3-axis affine calibration from known pose vectors"
    )
    fit_calibration.add_argument(
        "input",
        type=Path,
        help="JSON with sensor, input_unit, unit, reference, pose means and known vectors; optional temperatures_c/reference_temperature_c",
    )
    fit_calibration.add_argument("output", type=Path, help="loadable calibration bundle JSON output")

    dataset = commands.add_parser(
        "dataset", help="manage immutable offline annotation datasets and evaluate event detection"
    )
    dataset_commands = dataset.add_subparsers(dest="dataset_command", required=True)
    dataset_init = dataset_commands.add_parser("init", help="create an empty immutable dataset version")
    dataset_init.add_argument("output", type=Path, help="new dataset version ZIP; existing targets are never overwritten")
    dataset_init.add_argument("--dataset-id", required=True)
    dataset_init.add_argument("--reason", default="Initial dataset version")
    dataset_import = dataset_commands.add_parser("add-sample", help="add an existing recording reference as a new version")
    dataset_import.add_argument("parent", type=Path, help="parent dataset ZIP")
    dataset_import.add_argument("output", type=Path, help="new dataset version ZIP; existing targets are never overwritten")
    dataset_import.add_argument("--source-root", type=Path, required=True, help="explicit root containing the recording and CSV sidecar")
    dataset_import.add_argument("--recording", type=Path, required=True, help="recording path, relative to source root or within it")
    dataset_import.add_argument("--sample-id", required=True)
    dataset_import.add_argument("--analysis-start", type=float)
    dataset_import.add_argument("--analysis-end", type=float)
    dataset_import.add_argument("--quiet-baseline-seconds", type=float, default=0.5)
    dataset_import.add_argument("--sensor-context", type=Path, help="JSON object with allowlisted sensor/mount context")
    dataset_import.add_argument("--reason", required=True)
    dataset_label = dataset_commands.add_parser("annotate", help="append or revise an annotation in a new dataset version")
    dataset_label.add_argument("parent", type=Path)
    dataset_label.add_argument("output", type=Path)
    dataset_label.add_argument("--sample-id", required=True)
    dataset_label.add_argument("--start", type=float, required=True)
    dataset_label.add_argument("--end", type=float, required=True)
    dataset_label.add_argument("--label", choices=("impact", "scrape_or_sustained_contact", "normal_vehicle_operation", "environmental_or_road_vibration", "no_event", "unknown"))
    dataset_label.add_argument("--status", choices=("unlabeled", "reviewed", "disputed", "unjudgeable"), required=True)
    dataset_label.add_argument("--annotator-id", help="non-identifying local pseudonym")
    dataset_label.add_argument("--basis", default="", help="short non-identifying annotation rationale")
    dataset_label.add_argument("--supersedes", help="annotation ID being corrected in this new version")
    dataset_label.add_argument("--reason", required=True, help="dataset revision reason")
    dataset_verify = dataset_commands.add_parser("verify", help="verify archive, input bytes, sidecars and fingerprints")
    dataset_verify.add_argument("archive", type=Path)
    dataset_verify.add_argument("--source-root", type=Path, required=True)
    dataset_evaluate = dataset_commands.add_parser("evaluate", help="evaluate deterministic event detection against reviewed labels")
    dataset_evaluate.add_argument("archive", type=Path)
    dataset_evaluate.add_argument("--source-root", type=Path, required=True)
    dataset_evaluate.add_argument("--report", type=Path, help="new JSON report path; existing files are never overwritten")
    dataset_evaluate.add_argument("--format", choices=("text", "json"), default="text")

    commands.add_parser("gui", help="open the desktop waveform viewer")

    analyze = commands.add_parser("analyze", help="analyze selected data and emit raw/derived JSON results")
    analyze.add_argument("input", type=Path)
    analyze.add_argument("--start", type=float, help="inclusive selection start time in seconds")
    analyze.add_argument("--end", type=float, help="inclusive selection end time in seconds")
    analyze.add_argument("--output", type=Path, help="optional path for an unchanged CSV copy with metadata")
    analyze.add_argument("--features", action="store_true", help="include time-domain vibration features")
    analyze.add_argument("--spectrum", action="store_true", help="include FFT, Welch PSD, and STFT analysis")
    analyze.add_argument("--filter", choices=("lowpass", "highpass", "bandpass"), help="analyze a filtered comparison")
    analyze.add_argument("--cutoff", type=float, nargs="+", help="filter cutoff in Hz; bandpass takes LOW HIGH")
    analyze.add_argument("--filter-order", type=int, default=4)
    analyze.add_argument("--resample-rate", type=float, help="explicitly resample both sensors to this uniform rate in Hz")
    analyze.add_argument("--calibration", type=Path, help="optional explicit calibration JSON file")
    analyze.add_argument(
        "--temperature-c",
        type=float,
        help="explicit constant recording temperature in Celsius for calibrations with thermal bias correction",
    )
    analyze.add_argument(
        "--temperature-csv",
        type=Path,
        help="explicit temperature series CSV with time_s,temperature_c columns; interpolation never extrapolates",
    )
    analyze.add_argument("--peak-prominence", type=float, default=0.0, help="minimum time-domain peak prominence")
    analyze.add_argument("--window", choices=("hann", "hamming", "blackman", "boxcar"), default="hann")
    analyze.add_argument("--nperseg", type=int, help="Welch/STFT segment length; default is min(256, samples)")
    analyze.add_argument("--noverlap", type=int, help="Welch/STFT overlap; default is 50 percent")
    analyze.add_argument(
        "--bands", help="optional bands as name=LOW,HIGH;name=LOW,HIGH (Hz); defaults to standard bands"
    )
    analyze.add_argument("--report", type=Path, help="write the complete analysis result to JSON")
    analyze.add_argument("--events", action="store_true", help="detect experimental vibration events")
    analyze.add_argument("--event-baseline-seconds", type=float, default=0.5)
    analyze.add_argument("--event-threshold-sigma", type=float, default=6.0)
    analyze.add_argument(
        "--event-minimum-threshold",
        type=float,
        default=0.01,
        help="exploratory threshold floor in each sensor's analysis unit",
    )
    analyze.add_argument("--event-release-ratio", type=float, default=0.5)
    analyze.add_argument("--event-release-seconds", type=float, default=0.04)
    analyze.add_argument("--event-minimum-duration", type=float, default=0.0)
    analyze.add_argument("--event-baseline-update-rate", type=float, default=0.01)
    analyze.add_argument("--event-rms-window", type=float, default=0.03)
    analyze.add_argument(
        "--event-intensity-bins",
        help="optional ordered bins in the analyzed sensor unit, e.g. low=0,0.05;high=0.05,*",
    )
    return parser


def run(arguments: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(arguments)
    if args.command == "dataset":
        from .dataset_cli import run_dataset

        return run_dataset(args)
    try:
        if args.command == "gui":
            from .ui import main

            return main()
        from .analysis import calculate_recording_time_domain_features, calculate_statistics
        from .calibration import (
            calibrate_sensor,
            fit_calibration,
            load_calibration_bundle,
            separate_dynamic_component,
        )
        from .events import (
            EventDetectionConfig,
            detect_vibration_events,
            event_detection_parameters,
            parse_intensity_bins,
            recording_fingerprint,
        )
        from .filtering import FilterConfig, apply_filter
        from .models import ImuRecording
        from .recording_io import load_recording, save_recording
        from .sampling import diagnose_sampling, resample_uniform
        from .serialization import (
            calibration_bundle_data,
            paths_refer_to_same_file,
            recording_provenance_data,
            report_metadata,
            sensor_waveform,
            to_json_data,
            write_json_report,
        )
        from .simulator import Scenario, simulate_recording
        from .spectral import calculate_spectral_analysis, parse_frequency_bands
        from .temperature import load_temperature_csv

        if args.command == "simulate":
            recording = simulate_recording(
                seed=args.seed,
                duration_s=args.duration,
                acceleration_rate_hz=args.acc_rate,
                angular_rate_hz=args.gyro_rate,
                scenario=Scenario(args.scenario.replace("-", "_")),
                acceleration_noise_std=args.acc_noise,
                gyro_noise_std=args.gyro_noise,
                event_amplitude=args.event_amplitude,
                event_count=args.event_count,
                frequency_hz=args.frequency,
            )
            save_recording(args.output, recording)
            samples = {"acceleration": recording.acceleration.sample_count,
                       "angular_velocity": recording.angular_velocity.sample_count}
            print(json.dumps({"output": str(args.output), "samples": samples}, ensure_ascii=False))
            return 0

        if args.command == "diagnose":
            from .diagnostics import build_input_diagnostic_report, format_diagnostic_report
            from .serialization import paths_refer_to_same_file

            report = build_input_diagnostic_report(args.input)
            rendered = format_diagnostic_report(report, args.format)
            if args.output is not None:
                if paths_refer_to_same_file(args.output, args.input):
                    raise ValueError("diagnostic output must not overwrite its input")
                with args.output.open("x", encoding="utf-8", newline="") as stream:
                    stream.write(rendered)
                print(json.dumps({"report": str(args.output), "status": report["status"]}))
            else:
                print(rendered, end="")
            return 0 if report["status"] == "valid" else 2

        if args.command == "validate":
            from .diagnostics import build_diagnostic_report
            from .events import recording_fingerprint

            scenarios = (
                [Scenario.STILL, Scenario.GENTLE_TAP, Scenario.SPACED_TAPS,
                 Scenario.PERIODIC_VIBRATION, Scenario.IRREGULAR_VIBRATION,
                 Scenario.SLOW_MOTION_ROTATION, Scenario.MIXED_VIBRATION,
                 Scenario.TRANSIENT_IMPACT_LOW, Scenario.TRANSIENT_IMPACT_MEDIUM,
                 Scenario.TRANSIENT_IMPACT_HIGH]
                if args.scenario == "all" else [Scenario(args.scenario.replace("-", "_"))]
            )
            args.output_dir.mkdir(parents=True, exist_ok=True)
            results = []
            for scenario in scenarios:
                settings = {
                    "seed": args.seed, "duration_s": args.duration,
                    "acceleration_rate_hz": args.acc_rate, "angular_rate_hz": args.gyro_rate,
                    "scenario": scenario,
                }
                recording = simulate_recording(**settings)
                repeated = simulate_recording(**settings)
                fingerprint = recording_fingerprint(recording)
                reproducible = fingerprint == recording_fingerprint(repeated)
                output = args.output_dir / f"{scenario.value}.json"
                save_recording(output, recording)
                report = build_diagnostic_report(recording, input_path=output)
                results.append({
                    "scenario": scenario.value,
                    "output": str(output),
                    "seed": args.seed,
                    "reproducible": reproducible,
                    "sample_counts": report["recording"]["sample_counts"],
                    "event_counts": {
                        key: value["event_count"] for key, value in report["analysis"]["events"].items()
                    },
                    "source_kind": report["source_provenance"]["kind"],
                    "detection_performance": "not_assessed_without_independent_labels",
                })
            payload = {
                "schema": "imu_analyzer_validation_run", "schema_version": 1,
                "status": "passed" if all(item["reproducible"] for item in results) else "failed",
                "simulated_only": True,
                "accuracy_claim": "none; no independently labelled real samples supplied",
                "scenarios": results,
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False))
            return 0 if payload["status"] == "passed" else 1

        if args.command == "capture-tcp":
            from .providers import TcpJsonProvider
            from .streaming import CaptureInterruptedError, capture_stream

            if args.duration is None and args.max_batches is None:
                if not args.unbounded:
                    raise ValueError(
                        "set --duration or --max-batches; pass --unbounded to opt into open-ended disk use"
                    )
                print(
                    "imu-analyzer: open-ended capture can grow until storage is exhausted; press Ctrl-C to stop",
                    file=sys.stderr,
                )
            event_recorder = _make_event_recorder(args)
            provider = TcpJsonProvider(
                args.host,
                args.port,
                connect_timeout_s=args.connect_timeout,
                read_timeout_s=args.read_timeout,
                reconnect_attempts=args.reconnect_attempts,
                retry_delay_s=args.retry_delay,
                max_line_bytes=args.max_line_bytes,
            )
            stop_event = threading.Event()
            previous_sigint = None
            if threading.current_thread() is threading.main_thread():
                previous_sigint = signal.getsignal(signal.SIGINT)
                signal.signal(signal.SIGINT, lambda _signum, _frame: stop_event.set())
            try:
                result = capture_stream(
                    provider,
                    args.output,
                    duration_s=args.duration,
                    max_batches=args.max_batches,
                    stop_event=stop_event,
                    event_recorder=event_recorder,
                    source_declaration=args.source_declaration,
                    source_verification_basis=args.source_verification_basis,
                )
            except CaptureInterruptedError as exc:
                print(f"imu-analyzer: {exc}", file=sys.stderr)
                return 3
            finally:
                if previous_sigint is not None:
                    signal.signal(signal.SIGINT, previous_sigint)
            print(json.dumps({
                "output": str(result.output),
                "source": provider.source,
                "recording_kind": provider.source_kind,
                "batches": result.batch_count,
                "acceleration_samples": result.acceleration_samples,
                "angular_velocity_samples": result.angular_velocity_samples,
                "temperature_samples": result.temperature_samples,
                "gap_count": result.gap_count,
                "event_outputs": [str(path) for path in event_recorder.saved] if event_recorder else [],
                "elapsed_s": result.elapsed_s,
            }, ensure_ascii=False))
            return 0

        if args.command == "capture-collector":
            from .providers import CollectorFramedProvider
            from .streaming import CaptureInterruptedError, capture_stream

            if args.duration is None and args.max_batches is None and not args.unbounded:
                raise ValueError(
                    "set --duration or --max-batches; pass --unbounded to allow open-ended capture"
                )
            event_recorder = _make_event_recorder(args)
            stop_event = threading.Event()
            provider = CollectorFramedProvider(
                args.listen_host,
                args.port,
                accept_timeout_s=args.accept_timeout,
                read_timeout_s=args.read_timeout,
                max_samples_per_stream=args.max_samples_per_stream,
                stop_event=stop_event,
            )
            previous_sigint = None
            if threading.current_thread() is threading.main_thread():
                previous_sigint = signal.getsignal(signal.SIGINT)
                signal.signal(signal.SIGINT, lambda _signum, _frame: stop_event.set())
            try:
                print(
                    f"imu-analyzer: listening for unauthenticated Collector v1 peer on "
                    f"{args.listen_host}:{args.port}; use a trusted LAN",
                    file=sys.stderr,
                )
                result = capture_stream(
                    provider,
                    args.output,
                    duration_s=args.duration,
                    max_batches=args.max_batches,
                    stop_event=stop_event,
                    event_recorder=event_recorder,
                    source_declaration=args.source_declaration,
                    source_verification_basis=args.source_verification_basis,
                )
            except CaptureInterruptedError as exc:
                print(f"imu-analyzer: {exc}", file=sys.stderr)
                return 3
            finally:
                if previous_sigint is not None:
                    signal.signal(signal.SIGINT, previous_sigint)
            print(json.dumps({
                "output": str(result.output),
                "batch_count": result.batch_count,
                "acceleration_samples": result.acceleration_samples,
                "angular_velocity_samples": result.angular_velocity_samples,
                "temperature_samples": result.temperature_samples,
                "gap_count": result.gap_count,
            }, ensure_ascii=False))
            return 0

        if args.command == "capture-iio-virtual":
            from .providers import IioChannel, IioScanLayout, VirtualIioProvider
            from .streaming import capture_stream

            channels = []
            for item in args.channel:
                fields = item.split(":", 5)
                if len(fields) != 6:
                    raise ValueError("--channel must be ROLE:OFFSET:FORMAT:SCALE:OFFSET:UNIT")
                role, byte_offset, fmt, scale, offset, unit = fields
                channels.append(IioChannel(
                    role, int(byte_offset), fmt, float(scale), float(offset), unit
                ))
            layout = IioScanLayout(args.frame_size, tuple(channels))
            with args.scan.open("rb") as scan_stream:
                provider = VirtualIioProvider(
                    scan_stream, layout, frames_per_batch=args.frames_per_batch
                )
                result = capture_stream(
                    provider, args.output, max_batches=args.max_batches,
                    metadata=_iio_layout_metadata(layout),
                )
            print(json.dumps({
                "output": str(result.output), "batches": result.batch_count,
                "acceleration_samples": result.acceleration_samples,
                "angular_velocity_samples": result.angular_velocity_samples,
                "temperature_samples": result.temperature_samples,
                "gaps": result.gap_count, "source_kind": "simulated",
            }, ensure_ascii=False))
            return 0

        if args.command == "capture-iio":
            from .providers import IioDeviceProvider, load_iio_scan_layout
            from .providers.core import CaptureConfiguration, ConfigurationSetting
            from .streaming import capture_stream

            if args.duration is None and args.max_batches is None and not args.unbounded:
                raise ValueError("set --duration or --max-batches; pass --unbounded to opt into open-ended disk use")
            if args.unbounded and (args.duration is not None or args.max_batches is not None):
                raise ValueError("--unbounded cannot be combined with --duration or --max-batches")
            if args.unbounded:
                print(
                    "imu-analyzer: open-ended IIO capture can grow until storage is exhausted; press Ctrl-C to stop",
                    file=sys.stderr,
                )
            settings = []
            for item in args.request_config:
                name, separator, raw_value = item.partition("=")
                value_text, unit_separator, unit = raw_value.partition(":")
                if not separator or not name.strip() or not value_text.strip():
                    raise ValueError("--request-config must use NAME=VALUE[:UNIT]")
                try:
                    numeric = float(value_text)
                    value = int(numeric) if numeric.is_integer() else numeric
                except ValueError:
                    value = value_text
                settings.append(ConfigurationSetting(
                    name.strip(), value, None, unit if unit_separator else None, "unknown"
                ))
            requested = CaptureConfiguration(tuple(settings))
            layout = load_iio_scan_layout(args.layout)
            provider = IioDeviceProvider(
                args.device, layout,
                frames_per_batch=args.frames_per_batch, read_timeout_s=args.read_timeout,
            )
            event_recorder = _make_event_recorder(args, metadata=_iio_layout_metadata(layout))
            stop_event = threading.Event()
            previous_sigint = None
            if threading.current_thread() is threading.main_thread():
                previous_sigint = signal.getsignal(signal.SIGINT)
                signal.signal(signal.SIGINT, lambda _signum, _frame: stop_event.set())
            try:
                result = capture_stream(
                    provider, args.output, requested=requested, duration_s=args.duration,
                    max_batches=args.max_batches, stop_event=stop_event,
                    event_recorder=event_recorder,
                    metadata=_iio_layout_metadata(layout),
                    source_declaration=args.source_declaration,
                    source_verification_basis=args.source_verification_basis,
                )
            finally:
                if previous_sigint is not None:
                    signal.signal(signal.SIGINT, previous_sigint)
            print(json.dumps({
                "output": str(result.output), "batches": result.batch_count,
                "acceleration_samples": result.acceleration_samples,
                "angular_velocity_samples": result.angular_velocity_samples,
                "temperature_samples": result.temperature_samples,
                "gaps": result.gap_count, "source_kind": provider.source_kind,
                "configuration_status": "effective values unknown; no hardware settings were written",
                "event_outputs": [str(path) for path in event_recorder.saved] if event_recorder else [],
            }, ensure_ascii=False))
            return 0

        if args.command == "capture-sysfs":
            from .providers import SysfsPollingProvider, load_sysfs_polling_layout
            from .streaming import capture_stream

            if args.duration is None and args.max_batches is None and not args.unbounded:
                raise ValueError("set --duration or --max-batches; pass --unbounded to opt into open-ended disk use")
            if args.unbounded and (args.duration is not None or args.max_batches is not None):
                raise ValueError("--unbounded cannot be combined with --duration or --max-batches")
            if args.unbounded:
                print(
                    "imu-analyzer: open-ended sysfs polling can grow until storage is exhausted; press Ctrl-C to stop",
                    file=sys.stderr,
                )
            layout = load_sysfs_polling_layout(args.layout)
            provider = SysfsPollingProvider(layout, poll_interval_s=args.poll_interval)
            metadata = _sysfs_layout_metadata(layout)
            event_recorder = _make_event_recorder(args, metadata=metadata)
            stop_event = threading.Event()
            previous_sigint = None
            if threading.current_thread() is threading.main_thread():
                previous_sigint = signal.getsignal(signal.SIGINT)
                signal.signal(signal.SIGINT, lambda _signum, _frame: stop_event.set())
            try:
                result = capture_stream(
                    provider,
                    args.output,
                    duration_s=args.duration,
                    max_batches=args.max_batches,
                    stop_event=stop_event,
                    event_recorder=event_recorder,
                    metadata=metadata,
                    source_declaration=args.source_declaration,
                    source_verification_basis=args.source_verification_basis,
                )
            finally:
                if previous_sigint is not None:
                    signal.signal(signal.SIGINT, previous_sigint)
            print(json.dumps({
                "output": str(result.output),
                "source": provider.source,
                "recording_kind": provider.source_kind,
                "batches": result.batch_count,
                "acceleration_samples": result.acceleration_samples,
                "angular_velocity_samples": result.angular_velocity_samples,
                "temperature_samples": result.temperature_samples,
                "gap_count": result.gap_count,
                "host_poll_interval_requested_s": args.poll_interval,
                "sensor_timestamps_available": False,
                "device_settings_written": False,
                "event_outputs": [str(path) for path in event_recorder.saved] if event_recorder else [],
                "elapsed_s": result.elapsed_s,
            }, ensure_ascii=False))
            return 0

        if args.command == "fit-calibration":
            if paths_refer_to_same_file(args.input, args.output):
                raise ValueError("calibration fit output must not overwrite its pose input file")
            pose_data = json.loads(args.input.read_text(encoding="utf-8"))
            if not isinstance(pose_data, dict):
                raise TypeError("pose input JSON must contain an object")
            expected_fields = {
                "sensor",
                "input_unit",
                "unit",
                "reference",
                "measured_means",
                "expected_vectors",
            }
            optional_fields = {"temperatures_c", "reference_temperature_c"}
            unknown = set(pose_data) - expected_fields - optional_fields
            missing = expected_fields - set(pose_data)
            if unknown or missing:
                raise ValueError(
                    f"pose input fields mismatch; missing={sorted(missing)}, unknown={sorted(unknown)}"
                )
            sensor_name = pose_data["sensor"]
            if sensor_name not in {"acceleration", "angular_velocity"}:
                raise ValueError("sensor must be acceleration or angular_velocity")
            unit = pose_data["unit"]
            if not isinstance(unit, str) or not unit.strip():
                raise ValueError("unit must be a non-empty string")
            input_unit = pose_data["input_unit"]
            if not isinstance(input_unit, str) or not input_unit.strip():
                raise ValueError("input_unit must be a non-empty string")
            fit = fit_calibration(
                pose_data["measured_means"],
                pose_data["expected_vectors"],
                reference=pose_data["reference"],
                input_unit=input_unit,
                output_unit=unit,
                temperatures_c=pose_data.get("temperatures_c"),
                reference_temperature_c=pose_data.get("reference_temperature_c"),
            )
            diagnostics = {
                "method": (
                    "affine_least_squares_known_pose_vectors_thermal_v1"
                    if fit.calibration.temperature_coefficient is not None
                    else "affine_least_squares_known_pose_vectors_v1"
                ),
                "sensor": sensor_name,
                "input_unit": input_unit,
                "unit": unit,
                "reference": pose_data["reference"],
                "pose_count": fit.pose_count,
                "residual_rms": fit.residual_rms,
                "maximum_residual": fit.maximum_residual,
                "condition_number": fit.condition_number,
                "residual_vectors": fit.residuals.tolist(),
            }
            calibration = fit.calibration
            if calibration.temperature_coefficient is not None:
                diagnostics.update({
                    "temperature_coefficient": calibration.temperature_coefficient.tolist(),
                    "reference_temperature_c": calibration.reference_temperature_c,
                })
            payload = {
                sensor_name: {
                    "bias": calibration.bias,
                    "transform": calibration.transform,
                    "reference": calibration.reference,
                    "input_unit": calibration.input_unit,
                    "unit": calibration.output_unit,
                    "temperature_coefficient": calibration.temperature_coefficient,
                    "reference_temperature_c": calibration.reference_temperature_c,
                },
                "fit_diagnostics": diagnostics,
            }
            write_json_report(args.output, payload)
            print(json.dumps({"output": str(args.output), **to_json_data(payload)}, ensure_ascii=False, indent=2, allow_nan=False))
            return 0

        if args.temperature_c is not None and args.temperature_csv is not None:
            raise ValueError("--temperature-c and --temperature-csv are mutually exclusive")
        recording = load_recording(args.input)
        if args.start is not None and args.end is None:
            raise ValueError("--end is required when --start is supplied")
        if args.end is not None and args.start is None:
            raise ValueError("--start is required when --end is supplied")
        if not math.isfinite(args.peak_prominence) or args.peak_prominence < 0:
            raise ValueError("--peak-prominence must be finite and non-negative")
        if args.filter and args.cutoff is None:
            raise ValueError("--cutoff is required with --filter")
        if args.cutoff and not args.filter:
            raise ValueError("--filter is required with --cutoff")
        expected_cutoffs = 2 if args.filter == "bandpass" else 1
        if args.cutoff is not None and len(args.cutoff) != expected_cutoffs:
            raise ValueError(f"{args.filter} requires {expected_cutoffs} cutoff value(s)")
        if args.bands and not args.spectrum:
            raise ValueError("--bands requires --spectrum")
        custom_bands = parse_frequency_bands(args.bands)
        intensity_bins = ()
        if args.event_intensity_bins:
            intensity_bins = parse_intensity_bins(args.event_intensity_bins)
        event_configuration = (
            EventDetectionConfig(
                baseline_duration_s=args.event_baseline_seconds,
                threshold_sigma=args.event_threshold_sigma,
                minimum_trigger_threshold=args.event_minimum_threshold,
                release_ratio=args.event_release_ratio,
                release_duration_s=args.event_release_seconds,
                minimum_event_duration_s=args.event_minimum_duration,
                baseline_update_rate=args.event_baseline_update_rate,
                rms_window_s=args.event_rms_window,
            )
            if args.events
            else None
        )
        if args.report is not None:
            for protected_path in (args.input, args.output, args.calibration):
                if protected_path is not None and paths_refer_to_same_file(args.report, protected_path):
                    raise ValueError("--report must not overwrite the input, calibration, or --output file")
        if args.temperature_csv is not None:
            for protected_path in (args.input, args.output, args.calibration, args.report):
                if protected_path is not None and paths_refer_to_same_file(args.temperature_csv, protected_path):
                    raise ValueError("temperature CSV must not be overwritten by an input/output/report path")
        if args.output is not None:
            for protected_path in (args.input, args.calibration):
                if protected_path is not None and paths_refer_to_same_file(args.output, protected_path):
                    raise ValueError("--output must not overwrite the input or calibration file")
        result = {
            "source": recording.source,
            "source_provenance": recording_provenance_data(recording),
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
        raw_sensors = {
            "acceleration": recording.acceleration,
            "angular_velocity": recording.angular_velocity,
        }
        analysis_sensors = dict(raw_sensors)
        temperature_series = (
            load_temperature_csv(args.temperature_csv) if args.temperature_csv is not None else None
        )
        temperature_applied_to: list[str] = []
        dynamic_acceleration = None
        calibration_info = None
        bundle = None
        if args.calibration is not None:
            bundle = load_calibration_bundle(args.calibration)
            has_temperature_model = any(
                calibration is not None and calibration.temperature_coefficient is not None
                for calibration in (bundle.acceleration, bundle.angular_velocity)
            )
            if args.temperature_c is not None and not has_temperature_model:
                raise ValueError("--temperature-c requires a calibration bundle with a temperature model")
            if temperature_series is not None and not has_temperature_model:
                raise ValueError("--temperature-csv requires a calibration bundle with a temperature model")
            if temperature_series is not None:
                temperature_applied_to = [
                    name
                    for name, calibration in (
                        ("acceleration", bundle.acceleration),
                        ("angular_velocity", bundle.angular_velocity),
                    )
                    if calibration is not None and calibration.temperature_coefficient is not None
                ]
            if bundle.acceleration is not None:
                analysis_sensors["acceleration"] = calibrate_sensor(
                    analysis_sensors["acceleration"], bundle.acceleration,
                    temperature_c=(
                        args.temperature_c
                        if bundle.acceleration.temperature_coefficient is not None
                        else None
                    ),
                    temperatures_c=(
                        temperature_series.interpolate(raw_sensors["acceleration"])
                        if temperature_series is not None
                        and bundle.acceleration.temperature_coefficient is not None
                        else None
                    ),
                )
            if bundle.angular_velocity is not None:
                analysis_sensors["angular_velocity"] = calibrate_sensor(
                    analysis_sensors["angular_velocity"], bundle.angular_velocity,
                    temperature_c=(
                        args.temperature_c
                        if bundle.angular_velocity.temperature_coefficient is not None
                        else None
                    ),
                    temperatures_c=(
                        temperature_series.interpolate(raw_sensors["angular_velocity"])
                        if temperature_series is not None
                        and bundle.angular_velocity.temperature_coefficient is not None
                        else None
                    ),
                )
            if bundle.static_acceleration_reference is not None:
                components = separate_dynamic_component(
                    analysis_sensors["acceleration"],
                    static_reference=bundle.static_acceleration_reference,
                )
                analysis_sensors["acceleration"] = components.dynamic
                dynamic_acceleration = components.dynamic
            calibration_info = calibration_bundle_data(bundle)
            calibration_info.update({
                "acceleration_reference": (
                    bundle.acceleration.reference if bundle.acceleration is not None else None
                ),
                "angular_velocity_reference": (
                    bundle.angular_velocity.reference if bundle.angular_velocity is not None else None
                ),
                "static_acceleration_reference": (
                    bundle.static_acceleration_reference.tolist()
                    if bundle.static_acceleration_reference is not None
                    else None
                ),
            })
        elif args.temperature_c is not None or temperature_series is not None:
            raise ValueError("--temperature-c requires --calibration")
        resampling: dict[str, dict[str, float | bool | None]] = {}
        if args.resample_rate is not None:
            for name, sensor in tuple(analysis_sensors.items()):
                source_rate = diagnose_sampling(sensor).nominal_rate_hz
                converted = resample_uniform(sensor, args.resample_rate)
                analysis_sensors[name] = converted.sensor
                resampling[name] = {
                    "source_rate_hz": source_rate,
                    "source_nyquist_hz": source_rate / 2.0,
                    "requested_rate_hz": converted.requested_rate_hz,
                    "effective_rate_hz": converted.effective_rate_hz,
                    "analysis_nyquist_hz": converted.effective_rate_hz / 2.0,
                    "maximum_supported_frequency_hz": min(source_rate, converted.effective_rate_hz) / 2.0,
                    "anti_alias_applied": converted.anti_alias_applied,
                    "cutoff_hz": converted.cutoff_hz,
                }
            if dynamic_acceleration is not None:
                dynamic_acceleration = analysis_sensors["acceleration"]
        analysis_start, analysis_end = args.start, args.end
        if args.resample_rate is not None and args.start is not None and args.end is not None:
            common_start = max(float(sensor.timestamps_s[0]) for sensor in analysis_sensors.values())
            common_end = min(float(sensor.timestamps_s[-1]) for sensor in analysis_sensors.values())
            analysis_start = max(args.start, common_start)
            analysis_end = min(args.end, common_end)
            if analysis_start > analysis_end:
                raise ValueError("selected range does not overlap the resampled sensor axes")
        filtered_sensors = {}
        filter_parameters = None
        if args.filter:
            cutoffs: float | tuple[float, float]
            cutoffs = (
                (float(args.cutoff[0]), float(args.cutoff[1]))
                if args.filter == "bandpass"
                else float(args.cutoff[0])
            )
            filter_parameters = {
                "kind": args.filter,
                "cutoff_hz": cutoffs,
                "order": args.filter_order,
                "phase": "causal; single-pass; phase-distorting",
            }
            for name, sensor in analysis_sensors.items():
                rate = diagnose_sampling(sensor).nominal_rate_hz
                filtered_sensors[name] = apply_filter(
                    sensor, FilterConfig(args.filter, rate, cutoffs, order=args.filter_order)
                ).sensor

        result["analysis_parameters"] = {
            "start_s": args.start,
            "end_s": args.end,
            "effective_start_s": analysis_start,
            "effective_end_s": analysis_end,
            "features": args.features or bool(args.filter),
            "spectrum": args.spectrum,
            "event_detection": (
                event_detection_parameters(event_configuration)
                if event_configuration is not None
                else None
            ),
            "peak_prominence": args.peak_prominence,
            "window": args.window,
            "nperseg": args.nperseg,
            "noverlap": args.noverlap,
            "bands_hz": custom_bands,
            "resampling": resampling,
            "calibration": calibration_info,
            "temperature_c": args.temperature_c,
            "temperature_series": (
                {
                    "source": temperature_series.source,
                    "sha256": temperature_series.sha256,
                    "sample_count": int(temperature_series.timestamps_s.size),
                    "time_range_s": [
                        float(temperature_series.timestamps_s[0]),
                        float(temperature_series.timestamps_s[-1]),
                    ],
                    "alignment": "linear interpolation at each sensor timestamp; no extrapolation",
                    "applied_to": temperature_applied_to,
                }
                if temperature_series is not None
                else None
            ),
            "filter": filter_parameters,
            "source_sampling": {
                name: {
                    "rate_hz": diagnose_sampling(sensor).nominal_rate_hz,
                    "nyquist_hz": diagnose_sampling(sensor).nominal_rate_hz / 2.0,
                }
                for name, sensor in raw_sensors.items()
            },
            "analysis_sampling": {
                name: {
                    "rate_hz": diagnose_sampling(sensor).nominal_rate_hz,
                    "nyquist_hz": diagnose_sampling(sensor).nominal_rate_hz / 2.0,
                    "maximum_supported_frequency_hz": min(
                        diagnose_sampling(raw_sensors[name]).nominal_rate_hz,
                        diagnose_sampling(sensor).nominal_rate_hz,
                    ) / 2.0,
                }
                for name, sensor in analysis_sensors.items()
            },
        }
        if args.features or args.filter:
            result["time_domain"] = to_json_data(
                calculate_recording_time_domain_features(
                    ImuRecording(
                        analysis_sensors["acceleration"],
                        analysis_sensors["angular_velocity"],
                        recording.source,
                        recording.metadata,
                    ),
                    analysis_start,
                    analysis_end,
                    minimum_peak_prominence=args.peak_prominence,
                    dynamic_acceleration=dynamic_acceleration,
                )
            )
        if args.spectrum:
            result["spectral"] = {
                name: to_json_data(
                    calculate_spectral_analysis(
                        sensor,
                        analysis_start,
                        analysis_end,
                        window=args.window,
                        nperseg=args.nperseg,
                        noverlap=args.noverlap,
                        bands_hz=custom_bands,
                        maximum_frequency_hz=min(
                            diagnose_sampling(raw_sensors[name]).nominal_rate_hz,
                            diagnose_sampling(sensor).nominal_rate_hz,
                        ) / 2.0,
                    )
                )
                for name, sensor in analysis_sensors.items()
            }
        if filtered_sensors:
            filtered_recording = ImuRecording(
                filtered_sensors["acceleration"],
                filtered_sensors["angular_velocity"],
                recording.source,
                recording.metadata,
            )
            filtered_dynamic_acceleration = (
                filtered_sensors["acceleration"] if dynamic_acceleration is not None else None
            )
            if args.features or args.filter:
                result["filtered_time_domain"] = to_json_data(
                    calculate_recording_time_domain_features(
                        filtered_recording,
                        analysis_start,
                        analysis_end,
                        minimum_peak_prominence=args.peak_prominence,
                        dynamic_acceleration=filtered_dynamic_acceleration,
                    )
                )
            if args.spectrum:
                result["filtered_spectral"] = {
                    name: to_json_data(
                        calculate_spectral_analysis(
                            sensor,
                            analysis_start,
                            analysis_end,
                            window=args.window,
                            nperseg=args.nperseg,
                            noverlap=args.noverlap,
                            bands_hz=custom_bands,
                            maximum_frequency_hz=min(
                                diagnose_sampling(raw_sensors[name]).nominal_rate_hz,
                                diagnose_sampling(sensor).nominal_rate_hz,
                            ) / 2.0,
                        )
                    )
                    for name, sensor in filtered_sensors.items()
                }
        component_labels = {
            "acceleration": (
                "explicit_dynamic"
                if calibration_info is not None
                and calibration_info["static_acceleration_reference"] is not None
                else "calibrated"
                if calibration_info is not None
                and calibration_info["acceleration_reference"] is not None
                else "raw"
            ),
            "angular_velocity": (
                "calibrated"
                if calibration_info is not None
                and calibration_info["angular_velocity_reference"] is not None
                else "raw"
            ),
        }
        if event_configuration is not None:
            result["events"] = {}
            for name, analyzed_sensor in analysis_sensors.items():
                sensor = filtered_sensors.get(name, analyzed_sensor)
                detection = detect_vibration_events(
                    sensor,
                    event_configuration,
                    start_s=analysis_start,
                    end_s=analysis_end,
                    intensity_bins=intensity_bins,
                )
                event_data = to_json_data(detection)
                event_data.update({
                    "source": recording.source,
                    "source_fingerprint": recording_fingerprint(recording),
                    "recording_kind": recording.source_kind,
                    "source_provenance": recording_provenance_data(recording),
                    "sensor": name,
                    "analysis_component": (
                        f"filtered_{component_labels[name]}" if name in filtered_sensors else component_labels[name]
                    ),
                    "thresholds_calibrated_for_hardware": False,
                })
                for event in event_data["events"]:
                    event["detection"] = {"detected": True, "method": detection.algorithm_version}
                    event["dynamic_intensity"] = {
                        "peak_value": event["peak_dynamic_magnitude"],
                        "unit": sensor.unit,
                        "grade": event["grade"],
                        "grade_range": event["grade_range"],
                        "grade_uncertainty": event["grade_uncertainty"],
                    }
                    event["waveform_type"] = {
                        "label": event["waveform_type"],
                        "confidence": None,
                        "status": event["waveform_type_status"],
                        "rule": event["waveform_type_rule"],
                    }
                    event["behavior_inference"] = {
                        "label": event["behavior_inference"],
                        "confidence": None,
                        "status": "not_inferred",
                    }
                    event["raw_waveform"] = to_json_data(
                        sensor_waveform(
                            raw_sensors[name],
                            event["start_time_s"],
                            event["end_time_s"],
                            component="raw",
                        )
                    )
                event_data["intensity_bins"] = [
                    {"label": label, "lower": lower, "upper": upper, "unit": sensor.unit}
                    for label, lower, upper in intensity_bins
                ]
                result["events"][name] = event_data
        result["waveforms"] = to_json_data({
            name: {
                "raw": sensor_waveform(raw_sensors[name], args.start, args.end, component="raw"),
                "analysis": sensor_waveform(
                    analysis_sensors[name],
                    analysis_start,
                    analysis_end,
                    component=component_labels[name],
                ),
                "filtered": (
                    sensor_waveform(
                        filtered_sensors[name],
                        analysis_start,
                        analysis_end,
                        component=f"filtered_{component_labels[name]}",
                    )
                    if name in filtered_sensors
                    else None
                ),
            }
            for name in raw_sensors
        })
        result["report_metadata"] = report_metadata()
        if args.output:
            save_recording(args.output, recording)
        if args.report:
            write_json_report(args.report, result)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except (CsvFormatError, OSError, TypeError, ValueError) as exc:
        print(f"imu-analyzer: {exc}", file=sys.stderr)
        return 2


def main() -> None:
    raise SystemExit(run())
