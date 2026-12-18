"""Command-line handlers for offline annotation datasets."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from .dataset import (
    DatasetError,
    _json_loads,
    add_annotation,
    add_sample,
    create_dataset,
    evaluate_dataset,
    verify_dataset,
)


def _render_text(report: dict[str, Any]) -> str:
    lines = [
        f"Dataset: {report['dataset_id']} v{report['dataset_version']}",
        f"Status: {report['status']}",
        "Evaluation: event detection only; no behavior classification or real-world accuracy claim.",
    ]
    for kind in ("simulated", "measured", "unspecified"):
        item = report["source_strata"][kind]
        lines.append(
            f"{kind}: samples={item['sample_count']} TP={item['tp']} FP={item['fp']} FN={item['fn']} "
            f"precision={_number(item['precision'])} recall={_number(item['recall'])} "
            f"F1={_number(item['f1'])} reviewed_s={item['effective_reviewed_seconds']:.6g} "
            f"FP/hour={_number(item['false_positives_per_hour'])}"
        )
    lines.append(
        f"Matching: {report['matching_rule']['id']} v{report['matching_rule']['version']}, "
        f"tolerance=±{report['matching_rule']['tolerance_seconds_each_side']} s, "
        f"minimum IoU={report['matching_rule']['minimum_tolerant_iou']}"
    )
    return "\n".join(lines) + "\n"


def _number(value: Any) -> str:
    return "N/A" if value is None else f"{value:.6g}"


def _write_new_report(path: Path, report: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError as exc:
        raise DatasetError(f"report output already exists: {path}") from exc
    except (OSError, TypeError, ValueError) as exc:
        raise DatasetError(f"cannot write evaluation report: {exc}") from exc


def _emit(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


def run_dataset(args: Any) -> int:
    try:
        if args.dataset_command == "init":
            _emit(create_dataset(args.output, args.dataset_id, args.reason))
            return 0
        if args.dataset_command == "add-sample":
            context = {}
            if args.sensor_context is not None:
                context = _json_loads(args.sensor_context.read_bytes(), "sensor_context JSON")
                if not isinstance(context, dict):
                    raise DatasetError("sensor_context JSON root must be an object")
            _emit(
                add_sample(
                    args.parent,
                    args.output,
                    source_root=args.source_root,
                    recording_path=args.recording,
                    sample_id=args.sample_id,
                    analysis_start_s=args.analysis_start,
                    analysis_end_s=args.analysis_end,
                    quiet_baseline_seconds=args.quiet_baseline_seconds,
                    sensor_context=context,
                    reason=args.reason,
                )
            )
            return 0
        if args.dataset_command == "annotate":
            _emit(
                add_annotation(
                    args.parent,
                    args.output,
                    sample_id=args.sample_id,
                    start_time_s=args.start,
                    end_time_s=args.end,
                    label=args.label,
                    status=args.status,
                    annotator_id=args.annotator_id,
                    basis=args.basis,
                    supersedes=args.supersedes,
                    reason=args.reason,
                )
            )
            return 0
        if args.dataset_command == "verify":
            _emit(verify_dataset(args.archive, args.source_root))
            return 0
        if args.dataset_command == "evaluate":
            report = evaluate_dataset(args.archive, args.source_root)
            if args.report is not None:
                _write_new_report(args.report, report)
            rendered = (
                json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
                if args.format == "json"
                else _render_text(report)
            )
            sys.stdout.write(rendered)
            return 0
        raise DatasetError(f"unsupported dataset command: {args.dataset_command}")
    except (DatasetError, OSError, TypeError, ValueError) as exc:
        print(f"imu-analyzer: {exc}", file=sys.stderr)
        return 2
