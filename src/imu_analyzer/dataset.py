"""Immutable offline annotation datasets and deterministic event evaluation."""

from __future__ import annotations

import errno
import hashlib
import heapq
import json
import math
import os
import re
import stat
import tempfile
import zipfile
from collections import defaultdict
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

import numpy as np

from .events import (
    EventDetectionConfig,
    detect_vibration_events,
    recording_fingerprint,
)
from .recording_io import load_recording

DATASET_SCHEMA = "imu_analyzer_annotation_dataset"
DATASET_SCHEMA_VERSION = 1
DATASET_TOOL_VERSION = "0.1"
MATCH_RULE_ID = "event_window_match_v1"
MATCH_TOLERANCE_S = 0.05
MATCH_MINIMUM_IOU = 0.25
MAX_ARCHIVE_MEMBER_BYTES = 32 * 1024 * 1024
MAX_ARCHIVE_TOTAL_BYTES = 40 * 1024 * 1024
MAX_ANNOTATION_ROWS = 200_000
MAX_MATCH_ITEMS_PER_SAMPLE = 256
_MATCH_SCORE_SCALE = 1_000_000_000

EVENT_LABELS = (
    "impact",
    "scrape_or_sustained_contact",
    "normal_vehicle_operation",
    "environmental_or_road_vibration",
)
ALL_LABELS = (*EVENT_LABELS, "no_event", "unknown")
LABEL_DEFINITIONS = {
    "impact": {
        "meaning": "人工观察到的瞬态冲击或撞击。",
        "includes": ["由独立观察或记录确认的接触/敲击及其 IMU 时间窗口"],
        "excludes": ["仅凭波形推断的车辆碰撞", "没有独立事件依据的传感器脉冲"],
    },
    "scrape_or_sustained_contact": {
        "meaning": "由独立人工依据确认的剐蹭或持续物理接触。",
        "includes": ["可观察到的持续接触、摩擦及其时间窗口"],
        "excludes": ["没有接触证据的持续振动", "仅由算法波形类型推断的剐蹭"],
    },
    "normal_vehicle_operation": {
        "meaning": "由独立人工依据确认的正常车辆操作。",
        "includes": ["有观察依据的车门/后备箱开关、人员上下车或其他正常操作"],
        "excludes": ["仅凭传感器波形推断的操作", "来源不明的机械或环境振动"],
    },
    "environmental_or_road_vibration": {
        "meaning": "由独立人工依据确认的环境或路面振动。",
        "includes": ["可观察到的道路、天气、施工或邻近环境振动及其时间窗口"],
        "excludes": ["无法定位来源的振动", "有明确车辆操作或物理接触依据的事件"],
    },
    "no_event": {
        "meaning": "人工完整审核该闭区间且没有上述目标事件。",
        "includes": ["标注者明确完成检查的正常背景时间"],
        "excludes": ["未检查的空白区间", "unknown、disputed、unlabeled 或不可判断区间"],
    },
    "unknown": {
        "meaning": "无法可靠确定事件类别、来源或时间。",
        "includes": ["可观测到信号但缺少独立事件依据的区间"],
        "excludes": ["把它转换为正常、no_event 或算法分类结果"],
    },
}
TAXONOMY = {
    "id": "imu_behavior_v1",
    "version": 1,
    "definitions": LABEL_DEFINITIONS,
}
ANNOTATION_STATUSES = ("unlabeled", "reviewed", "disputed", "unjudgeable")
CONTEXT_ENUMS = {
    "mount_type": {"rigid", "flexible", "unknown", "not_applicable"},
    "mount_location": {
        "body_front",
        "body_rear",
        "body_side",
        "cabin",
        "bench",
        "other",
        "unknown",
        "not_applicable",
    },
    "vehicle_state": {"parked", "moving", "unknown", "not_applicable"},
}
SAMPLE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
ANNOTATOR_ID_RE = SAMPLE_ID_RE
SENSITIVE_TEXT_RE = re.compile(
    r"(?:\b[A-Z0-9]{17}\b|\b\d{10,}\b|\b[^\s@]+@[^\s@]+\.[^\s@]+\b)", re.IGNORECASE
)


class DatasetError(ValueError):
    """Dataset inputs violate the versioned, offline dataset contract."""


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise DatasetError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise DatasetError(f"non-finite JSON number {value} is not allowed")


def _json_loads(raw: bytes | str, context: str) -> Any:
    try:
        return json.loads(
            raw,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise DatasetError(f"invalid {context}: {exc}") from exc


def _canonical_json(value: Any) -> bytes:
    return (
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        + "\n"
    ).encode("utf-8")


def _pretty_json(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            while chunk := stream.read(1024 * 1024):
                digest.update(chunk)
    except OSError as exc:
        raise DatasetError(f"cannot read source file {path.name}: {exc}") from exc
    return digest.hexdigest()


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _finite_number(value: Any, name: str, *, minimum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DatasetError(f"{name} must be a finite number")
    result = float(value)
    if not math.isfinite(result) or (minimum is not None and result < minimum):
        raise DatasetError(f"{name} is outside its supported range")
    return result


def _exact_keys(value: Any, expected: set[str], name: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != expected:
        raise DatasetError(f"{name} must contain exactly {sorted(expected)}")
    return value


def _safe_id(value: Any, name: str, pattern: re.Pattern[str] = SAMPLE_ID_RE) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise DatasetError(f"{name} must use 1–64 ASCII letters, digits, dot, underscore or hyphen")
    return value


def _safe_text(value: Any, name: str, *, maximum: int, required: bool = False) -> str:
    if not isinstance(value, str) or len(value) > maximum or (required and not value.strip()):
        raise DatasetError(
            f"{name} must be {'non-empty and ' if required else ''}text up to {maximum} characters"
        )
    if SENSITIVE_TEXT_RE.search(value):
        raise DatasetError(
            f"{name} resembles personal or vehicle-identifying data; use a non-identifying pseudonym or note"
        )
    return value


def _validate_timestamp(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.endswith("Z"):
        raise DatasetError(f"{name} must be an ISO-8601 UTC timestamp ending in Z")
    try:
        datetime.fromisoformat(value)
    except ValueError as exc:
        raise DatasetError(f"{name} is not a valid ISO-8601 timestamp") from exc
    return value


def _validate_context(value: Any) -> dict[str, str | None]:
    if not isinstance(value, dict) or set(value) - {"sensor_model", *CONTEXT_ENUMS}:
        raise DatasetError("sensor_context contains an unsupported field")
    result: dict[str, str | None] = {
        "sensor_model": None,
        **{key: "unknown" for key in CONTEXT_ENUMS},
    }
    for key, item in value.items():
        if key == "sensor_model":
            if item is not None:
                model = _safe_text(item, "sensor_model", maximum=80, required=True)
                if not re.fullmatch(r"[A-Za-z0-9._+ -]+", model):
                    raise DatasetError(
                        "sensor_model may contain only non-identifying model characters"
                    )
                result[key] = model
        else:
            if not isinstance(item, str) or item not in CONTEXT_ENUMS[key]:
                raise DatasetError(f"sensor_context.{key} has an unsupported value")
            result[key] = item
    return result


def _sidecar_for(path: Path) -> Path | None:
    return path.with_suffix(path.suffix + ".json") if path.suffix.lower() == ".csv" else None


def _check_no_symlink(path: Path, root: Path) -> None:
    current = root
    for component in path.relative_to(root).parts:
        current = current / component
        try:
            if stat.S_ISLNK(current.lstat().st_mode):
                raise DatasetError("source paths may not contain symbolic links")
        except FileNotFoundError:
            raise DatasetError("source path does not exist") from None


def _source_path(root_arg: str | Path, supplied: str | Path) -> tuple[Path, Path, str]:
    try:
        root = Path(root_arg).resolve(strict=True)
        candidate = Path(supplied)
        if not candidate.is_absolute():
            if ".." in candidate.parts:
                raise DatasetError("recording path may not contain '..'")
            candidate = root / candidate
        lexical = Path(os.path.abspath(candidate))
        lexical.relative_to(root)
        _check_no_symlink(lexical, root)
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(root)
    except DatasetError:
        raise
    except (OSError, ValueError) as exc:
        raise DatasetError("recording must resolve beneath the explicit source root") from exc
    if not resolved.is_file():
        raise DatasetError("recording path must be a regular file")
    if lexical != resolved:
        raise DatasetError("source path must not use symbolic links")
    relative = resolved.relative_to(root).as_posix()
    return root, resolved, relative


def _resolve_stored_source(root_arg: str | Path, relative: str) -> tuple[Path, Path]:
    pure = PurePosixPath(relative) if isinstance(relative, str) else None
    if (
        pure is None
        or pure.is_absolute()
        or ".." in pure.parts
        or "\\" in relative
        or not pure.parts
        or any(part in {"", "."} for part in pure.parts)
    ):
        raise DatasetError("stored source_path must be a normalized relative path")
    try:
        root = Path(root_arg).resolve(strict=True)
        candidate = root.joinpath(*pure.parts)
        _check_no_symlink(candidate, root)
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(root)
    except DatasetError:
        raise
    except (OSError, ValueError) as exc:
        raise DatasetError(f"source_path {relative!r} is missing or escapes source root") from exc
    if not resolved.is_file():
        raise DatasetError("source_path must identify a regular file")
    return root, resolved


def _validate_sample(value: Any) -> dict[str, Any]:
    expected = {
        "sample_id",
        "source_path",
        "source_sha256",
        "sidecar_path",
        "sidecar_sha256",
        "recording_fingerprint",
        "source_kind",
        "source_basis",
        "sensor_context",
        "analysis_window",
        "quiet_baseline_seconds",
    }
    sample = _exact_keys(value, expected, "sample")
    _safe_id(sample["sample_id"], "sample_id")
    relative = sample["source_path"]
    _resolve_stored_source_placeholder(relative)
    for name in ("source_sha256",):
        if not isinstance(sample[name], str) or not re.fullmatch(r"[0-9a-f]{64}", sample[name]):
            raise DatasetError(f"{name} must be a lowercase SHA-256")
    if sample["sidecar_path"] is None:
        if sample["sidecar_sha256"] is not None:
            raise DatasetError("sidecar SHA-256 requires a sidecar path")
    else:
        _resolve_stored_source_placeholder(sample["sidecar_path"])
        if not isinstance(sample["sidecar_sha256"], str) or not re.fullmatch(
            r"[0-9a-f]{64}", sample["sidecar_sha256"]
        ):
            raise DatasetError("sidecar_sha256 must be a lowercase SHA-256")
    fingerprint = _exact_keys(
        sample["recording_fingerprint"], {"method", "sha256"}, "recording_fingerprint"
    )
    if fingerprint["method"] != "sha256_canonical_recording_v2" or not re.fullmatch(
        r"[0-9a-f]{64}", str(fingerprint["sha256"])
    ):
        raise DatasetError("recording_fingerprint is unsupported or malformed")
    if sample["source_kind"] not in {"simulated", "measured", "unspecified"}:
        raise DatasetError("source_kind is unsupported")
    basis = _exact_keys(
        sample["source_basis"],
        {"classification", "declaration_present", "verification_basis_present"},
        "source_basis",
    )
    if basis["classification"] not in {
        "explicit_recording_metadata",
        "legacy_simulator_source",
        "no_source_classification",
    }:
        raise DatasetError("source classification basis is unsupported")
    if (
        type(basis["declaration_present"]) is not bool
        or type(basis["verification_basis_present"]) is not bool
    ):
        raise DatasetError("source basis presence fields must be booleans")
    if sample["source_kind"] == "measured" and not (
        basis["declaration_present"] and basis["verification_basis_present"]
    ):
        raise DatasetError("measured samples require recorded declaration and verification basis")
    _validate_context(sample["sensor_context"])
    window = _exact_keys(sample["analysis_window"], {"start_s", "end_s"}, "analysis_window")
    start = _finite_number(window["start_s"], "analysis_window.start_s", minimum=0)
    end = _finite_number(window["end_s"], "analysis_window.end_s", minimum=0)
    if end <= start:
        raise DatasetError("analysis_window must have positive duration")
    baseline = _finite_number(sample["quiet_baseline_seconds"], "quiet_baseline_seconds", minimum=0)
    if baseline <= 0 or baseline >= end - start:
        raise DatasetError(
            "quiet_baseline_seconds must be positive and shorter than analysis_window"
        )
    return sample


def _resolve_stored_source_placeholder(relative: Any) -> None:
    if not isinstance(relative, str):
        raise DatasetError("stored source path must be text")
    pure = PurePosixPath(relative)
    if (
        pure.is_absolute()
        or ".." in pure.parts
        or "\\" in relative
        or not pure.parts
        or any(p in {"", "."} for p in pure.parts)
    ):
        raise DatasetError("stored source paths must be normalized, relative POSIX paths")


def _validate_annotation(value: Any, sample_ids: set[str]) -> dict[str, Any]:
    expected = {
        "annotation_id",
        "sample_id",
        "start_time_s",
        "end_time_s",
        "label",
        "status",
        "annotator_id",
        "basis",
        "recorded_at_utc",
        "supersedes",
    }
    item = _exact_keys(value, expected, "annotation")
    _safe_id(item["annotation_id"], "annotation_id")
    _safe_id(item["sample_id"], "sample_id")
    if item["sample_id"] not in sample_ids:
        raise DatasetError("annotation references an unknown sample_id")
    start = _finite_number(item["start_time_s"], "start_time_s", minimum=0)
    end = _finite_number(item["end_time_s"], "end_time_s", minimum=0)
    if end < start:
        raise DatasetError("annotation interval start must not exceed end")
    if item["label"] is not None and item["label"] not in ALL_LABELS:
        raise DatasetError("annotation label is unsupported")
    if item["status"] not in ANNOTATION_STATUSES:
        raise DatasetError("annotation status is unsupported")
    if item["status"] == "unlabeled" and item["label"] is not None:
        raise DatasetError("unlabeled annotations must not have a label")
    if item["status"] == "reviewed" and item["label"] is None:
        raise DatasetError("reviewed annotations require a label")
    if item["status"] == "unjudgeable" and item["label"] not in {None, "unknown"}:
        raise DatasetError("unjudgeable annotations may only use unknown")
    if item["annotator_id"] is not None:
        _safe_id(item["annotator_id"], "annotator_id", ANNOTATOR_ID_RE)
    _safe_text(item["basis"], "basis", maximum=500)
    _validate_timestamp(item["recorded_at_utc"], "recorded_at_utc")
    if item["supersedes"] is not None:
        _safe_id(item["supersedes"], "supersedes")
    return item


def _validate_annotation_history(
    rows: list[dict[str, Any]], samples: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    if len(rows) > MAX_ANNOTATION_ROWS:
        raise DatasetError("annotation count exceeds the supported limit")
    ids: dict[str, dict[str, Any]] = {}
    superseded: set[str] = set()
    for row in rows:
        if row["annotation_id"] in ids:
            raise DatasetError("annotation_id must be unique")
        ids[row["annotation_id"]] = row
        target = row["supersedes"]
        if target is not None:
            previous = ids.get(target)
            if previous is None:
                raise DatasetError("supersedes must reference an earlier annotation")
            if previous["sample_id"] != row["sample_id"]:
                raise DatasetError("supersedes may not cross samples")
            if target in superseded:
                raise DatasetError("an annotation may be superseded only once")
            superseded.add(target)
    active = [row for row in rows if row["annotation_id"] not in superseded]
    for row in active:
        sample = samples[row["sample_id"]]
        start = row["start_time_s"]
        end = row["end_time_s"]
        analysis = sample["analysis_window"]
        if start < analysis["start_s"] or end > analysis["end_s"]:
            raise DatasetError("annotation interval must be inside the sample analysis_window")
        baseline_end = analysis["start_s"] + sample["quiet_baseline_seconds"]
        if row["status"] == "reviewed" and row["label"] in EVENT_LABELS and start < baseline_end:
            raise DatasetError("event annotations may not overlap the designated quiet baseline")
    # Unresolved or no_event coverage cannot overlap a scored event. Multiple
    # overlapping reviewed event labels remain valid and are resolved one-to-one.
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in active:
        grouped[row["sample_id"]].append(row)
    for sample_rows in grouped.values():
        sample_rows.sort(
            key=lambda row: (row["start_time_s"], row["end_time_s"], row["annotation_id"])
        )
        active_ends: dict[str, list[float]] = {"event": [], "no_event": [], "unresolved": []}
        active_counts = {"event": 0, "no_event": 0, "unresolved": 0}
        for row in sample_rows:
            start = row["start_time_s"]
            for kind, ends in active_ends.items():
                while ends and ends[0] <= start:
                    heapq.heappop(ends)
                    active_counts[kind] -= 1
            reviewed_event = row["status"] == "reviewed" and row["label"] in EVENT_LABELS
            reviewed_no_event = row["status"] == "reviewed" and row["label"] == "no_event"
            if reviewed_event and (active_counts["no_event"] or active_counts["unresolved"]):
                raise DatasetError(
                    "reviewed event may not overlap no_event or unresolved annotation coverage"
                )
            if reviewed_no_event and any(active_counts.values()):
                raise DatasetError("reviewed no_event may not overlap other annotation coverage")
            if (
                not reviewed_event
                and not reviewed_no_event
                and (active_counts["event"] or active_counts["no_event"])
            ):
                raise DatasetError(
                    "unresolved annotation may not overlap scored annotation coverage"
                )
            kind = "event" if reviewed_event else "no_event" if reviewed_no_event else "unresolved"
            heapq.heappush(active_ends[kind], row["end_time_s"])
            active_counts[kind] += 1
    return active


def _read_archive(
    path: str | Path,
) -> tuple[dict[str, Any], list[dict[str, Any]], bytes, bytes, bytes]:
    archive_path = Path(path)
    try:
        if archive_path.stat().st_size > MAX_ARCHIVE_TOTAL_BYTES + 1024 * 1024:
            raise DatasetError("dataset archive exceeds the maximum compressed size")
        with zipfile.ZipFile(archive_path, "r") as archive:
            infos = archive.infolist()
            names = [item.filename for item in infos]
            if (
                len(infos) != 2
                or set(names) != {"manifest.json", "annotations.jsonl"}
                or len(set(names)) != 2
            ):
                raise DatasetError(
                    "dataset archive must contain exactly manifest.json and annotations.jsonl"
                )
            total = 0
            for info in infos:
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode) or info.is_dir() or info.file_size > MAX_ARCHIVE_MEMBER_BYTES:
                    raise DatasetError(
                        "dataset archive contains an unsupported or oversized member"
                    )
                if (
                    info.compress_size == 0
                    and info.file_size > 0
                    or (info.compress_size > 0 and info.file_size / info.compress_size > 200)
                ):
                    raise DatasetError("dataset archive compression ratio exceeds the safety limit")
                total += info.file_size
            if total > MAX_ARCHIVE_TOTAL_BYTES:
                raise DatasetError("dataset archive exceeds the total size limit")
            manifest_raw = archive.read("manifest.json")
            annotations_raw = archive.read("annotations.jsonl")
    except DatasetError:
        raise
    except (OSError, zipfile.BadZipFile, KeyError, RuntimeError) as exc:
        raise DatasetError(f"cannot read dataset archive: {exc}") from exc
    manifest = _json_loads(manifest_raw, "manifest.json")
    if not isinstance(manifest, dict):
        raise DatasetError("manifest.json root must be an object")
    if _sha256_bytes(annotations_raw) != manifest.get("annotations_sha256"):
        raise DatasetError("annotations.jsonl SHA-256 does not match the manifest")
    rows: list[dict[str, Any]] = []
    if annotations_raw:
        for line_number, line in enumerate(annotations_raw.splitlines(), 1):
            if not line.strip():
                raise DatasetError(f"annotations.jsonl line {line_number} is empty")
            rows.append(_json_loads(line, f"annotations.jsonl line {line_number}"))
    manifest, rows = _validate_manifest(manifest, rows)
    archive_raw = archive_path.read_bytes()
    return manifest, rows, manifest_raw, annotations_raw, archive_raw


def read_dataset_snapshot(path: str | Path) -> dict[str, Any]:
    """Read one validated immutable dataset archive without checking external sources.

    This is the public read path for dataset browsers. Source files are intentionally
    verified separately with :func:`verify_dataset`, because the source root is a
    caller-selected path and is not stored in the archive.
    """
    manifest, rows, manifest_raw, annotations_raw, archive_raw = _read_archive(path)
    sample_map = {sample["sample_id"]: sample for sample in manifest["samples"]}
    active = _validate_annotation_history(rows, sample_map)
    superseded = {row["supersedes"] for row in rows if row["supersedes"] is not None}
    return {
        "path": str(Path(path)),
        "manifest": manifest,
        "annotations": rows,
        "active_annotations": active,
        "superseded_annotation_ids": sorted(superseded),
        "archive_sha256": _sha256_bytes(archive_raw),
        "manifest_sha256": _sha256_bytes(manifest_raw),
        "annotations_sha256": _sha256_bytes(annotations_raw),
    }


def _validate_manifest(
    value: Any, rows: list[dict[str, Any]]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    expected = {
        "schema",
        "schema_version",
        "dataset_id",
        "dataset_version",
        "parent",
        "created_at_utc",
        "change_reason",
        "taxonomy",
        "samples",
        "annotations_sha256",
    }
    manifest = _exact_keys(value, expected, "manifest")
    if (
        manifest["schema"] != DATASET_SCHEMA
        or type(manifest["schema_version"]) is not int
        or manifest["schema_version"] != DATASET_SCHEMA_VERSION
    ):
        raise DatasetError("unsupported dataset schema/version")
    _safe_id(manifest["dataset_id"], "dataset_id")
    if type(manifest["dataset_version"]) is not int or manifest["dataset_version"] < 1:
        raise DatasetError("dataset_version must be a positive integer")
    _validate_timestamp(manifest["created_at_utc"], "created_at_utc")
    _safe_text(manifest["change_reason"], "change_reason", maximum=500, required=True)
    taxonomy = manifest["taxonomy"]
    if (
        not isinstance(taxonomy, dict)
        or type(taxonomy.get("version")) is not int
        or taxonomy != TAXONOMY
    ):
        raise DatasetError(
            "unsupported or modified label taxonomy; create a reviewed new taxonomy version"
        )
    parent = manifest["parent"]
    if manifest["dataset_version"] == 1:
        if parent is not None:
            raise DatasetError("the first dataset version must not have a parent")
    else:
        parent = _exact_keys(parent, {"dataset_version", "archive_sha256"}, "parent")
        if (
            type(parent["dataset_version"]) is not int
            or parent["dataset_version"] != manifest["dataset_version"] - 1
        ):
            raise DatasetError("parent dataset_version must be the immediately preceding version")
        if not isinstance(parent["archive_sha256"], str) or not re.fullmatch(
            r"[0-9a-f]{64}", parent["archive_sha256"]
        ):
            raise DatasetError("parent archive SHA-256 is malformed")
    if not isinstance(manifest["annotations_sha256"], str) or not re.fullmatch(
        r"[0-9a-f]{64}", manifest["annotations_sha256"]
    ):
        raise DatasetError("annotations_sha256 is malformed")
    if not isinstance(manifest["samples"], list):
        raise DatasetError("samples must be a list")
    samples: dict[str, dict[str, Any]] = {}
    for sample_value in manifest["samples"]:
        sample = _validate_sample(sample_value)
        if sample["sample_id"] in samples:
            raise DatasetError("sample_id must be unique within a dataset version")
        samples[sample["sample_id"]] = sample
    checked_rows = [_validate_annotation(row, set(samples)) for row in rows]
    _validate_annotation_history(checked_rows, samples)
    return manifest, checked_rows


def _make_archive_bytes(manifest: dict[str, Any], rows: list[dict[str, Any]]) -> bytes:
    annotations_raw = b"".join(_canonical_json(row) for row in rows)
    manifest = {**manifest, "annotations_sha256": _sha256_bytes(annotations_raw)}
    _validate_manifest(manifest, rows)
    with tempfile.SpooledTemporaryFile(max_size=4 * 1024 * 1024) as output:
        with zipfile.ZipFile(
            output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
        ) as archive:
            archive.writestr("manifest.json", _pretty_json(manifest))
            archive.writestr("annotations.jsonl", annotations_raw)
        output.seek(0)
        return output.read()


def _publish_new_archive(destination: str | Path, raw: bytes) -> str:
    target = Path(destination)
    if target.suffix.lower() != ".zip":
        raise DatasetError("dataset version output must use a .zip extension")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        parent = target.parent.resolve(strict=True)
        target = parent / target.name
        if target.is_symlink():
            raise DatasetError("dataset output may not be a symbolic link")
        fd, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=parent)
        temp = Path(temp_name)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            # Linking a fully fsynced archive publishes it atomically and fails if target exists.
            os.link(temp, target)
            try:
                dir_fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            except OSError:
                dir_fd = None
            if dir_fd is not None:
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
        finally:
            temp.unlink(missing_ok=True)
    except FileExistsError as exc:
        raise DatasetError(f"dataset version already exists: {target}") from exc
    except DatasetError:
        raise
    except OSError as exc:
        if exc.errno in {
            errno.EPERM,
            errno.EOPNOTSUPP,
            getattr(errno, "ENOTSUP", errno.EOPNOTSUPP),
        }:
            raise DatasetError(
                "filesystem does not support atomic no-replace publication; target was not written"
            ) from exc
        raise DatasetError(f"cannot publish dataset version: {exc}") from exc
    return _sha256_bytes(raw)


def _new_manifest(
    dataset_id: str,
    version: int,
    parent: dict[str, Any] | None,
    reason: str,
    samples: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "schema": DATASET_SCHEMA,
        "schema_version": DATASET_SCHEMA_VERSION,
        "dataset_id": _safe_id(dataset_id, "dataset_id"),
        "dataset_version": version,
        "parent": parent,
        "created_at_utc": _utc_now(),
        "change_reason": _safe_text(reason, "change_reason", maximum=500, required=True),
        "taxonomy": TAXONOMY,
        "samples": samples,
        "annotations_sha256": "0" * 64,
    }


def create_dataset(
    destination: str | Path, dataset_id: str, reason: str = "Initial dataset version"
) -> dict[str, Any]:
    manifest = _new_manifest(dataset_id, 1, None, reason, [])
    raw = _make_archive_bytes(manifest, [])
    digest = _publish_new_archive(destination, raw)
    return {
        "path": str(destination),
        "dataset_id": dataset_id,
        "dataset_version": 1,
        "archive_sha256": digest,
    }


def _next_version(
    parent_path: str | Path,
    output_path: str | Path,
    reason: str,
    expected_parent_sha256: str | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], bytes]:
    parent, rows, _, _, parent_raw = _read_archive(parent_path)
    parent_sha256 = _sha256_bytes(parent_raw)
    if expected_parent_sha256 is not None and parent_sha256 != expected_parent_sha256:
        raise DatasetError("parent dataset version changed before revision; reopen the workspace")
    parent_ref = {
        "dataset_version": parent["dataset_version"],
        "archive_sha256": parent_sha256,
    }
    manifest = _new_manifest(
        parent["dataset_id"],
        parent["dataset_version"] + 1,
        parent_ref,
        reason,
        list(parent["samples"]),
    )
    return manifest, list(rows), parent_raw


def add_sample(
    parent_path: str | Path,
    output_path: str | Path,
    *,
    source_root: str | Path,
    recording_path: str | Path,
    sample_id: str,
    analysis_start_s: float | None = None,
    analysis_end_s: float | None = None,
    quiet_baseline_seconds: float = 0.5,
    sensor_context: dict[str, Any] | None = None,
    reason: str,
    expected_parent_sha256: str | None = None,
) -> dict[str, Any]:
    manifest, rows, _parent_raw = _next_version(
        parent_path, output_path, reason, expected_parent_sha256
    )
    sample_id = _safe_id(sample_id, "sample_id")
    if any(sample["sample_id"] == sample_id for sample in manifest["samples"]):
        raise DatasetError("sample_id already exists; create a new ID in a new version")
    root, source, relative = _source_path(source_root, recording_path)
    before_sha = _sha256_file(source)
    try:
        recording = load_recording(source)
    except (OSError, ValueError, TypeError) as exc:
        raise DatasetError(f"recording is invalid or unsupported: {exc}") from exc
    after_sha = _sha256_file(source)
    if before_sha != after_sha:
        raise DatasetError("recording changed while it was being imported")
    start = _finite_number(
        recording.acceleration.timestamps_s[0] if analysis_start_s is None else analysis_start_s,
        "analysis_start_s",
        minimum=0,
    )
    end = _finite_number(
        recording.acceleration.timestamps_s[-1] if analysis_end_s is None else analysis_end_s,
        "analysis_end_s",
        minimum=0,
    )
    if (
        start < recording.acceleration.timestamps_s[0]
        or end > recording.acceleration.timestamps_s[-1]
        or end <= start
    ):
        raise DatasetError(
            "analysis window must be inside the acceleration recording and have positive duration"
        )
    baseline = _finite_number(quiet_baseline_seconds, "quiet_baseline_seconds", minimum=0)
    if baseline <= 0 or baseline >= end - start:
        raise DatasetError("quiet baseline must be positive and shorter than the analysis window")
    sidecar = _sidecar_for(source)
    sidecar_relative: str | None = None
    sidecar_digest: str | None = None
    if sidecar is not None and sidecar.exists():
        _, sidecar_resolved, sidecar_relative = _source_path(root, sidecar)
        sidecar_digest = _sha256_file(sidecar_resolved)
    source_kind = recording.source_kind or "unspecified"
    if recording.source_classification_basis == "legacy simulator: source prefix":
        classification = "legacy_simulator_source"
    elif recording.source_classification_basis == "no explicit source classification":
        classification = "no_source_classification"
    else:
        classification = "explicit_recording_metadata"
    sample = {
        "sample_id": sample_id,
        "source_path": relative,
        "source_sha256": before_sha,
        "sidecar_path": sidecar_relative,
        "sidecar_sha256": sidecar_digest,
        "recording_fingerprint": recording_fingerprint(recording),
        "source_kind": source_kind,
        "source_basis": {
            "classification": classification,
            "declaration_present": bool(recording.source_declaration),
            "verification_basis_present": bool(recording.source_verification_basis),
        },
        "sensor_context": _validate_context(sensor_context or {}),
        "analysis_window": {"start_s": start, "end_s": end},
        "quiet_baseline_seconds": baseline,
    }
    manifest["samples"].append(_validate_sample(sample))
    raw = _make_archive_bytes(manifest, rows)
    if (
        expected_parent_sha256 is not None
        and _sha256_file(Path(parent_path)) != expected_parent_sha256
    ):
        raise DatasetError("parent dataset version changed before publishing the revision")
    digest = _publish_new_archive(output_path, raw)
    return {
        "path": str(output_path),
        "dataset_id": manifest["dataset_id"],
        "dataset_version": manifest["dataset_version"],
        "sample_id": sample_id,
        "recording_sha256": before_sha,
        "recording_fingerprint": sample["recording_fingerprint"],
        "source_kind": source_kind,
        "archive_sha256": digest,
    }


def add_annotation(
    parent_path: str | Path,
    output_path: str | Path,
    *,
    sample_id: str,
    start_time_s: float,
    end_time_s: float,
    label: str | None,
    status: str,
    annotator_id: str | None,
    basis: str,
    reason: str,
    supersedes: str | None = None,
    expected_parent_sha256: str | None = None,
) -> dict[str, Any]:
    manifest, rows, _parent_raw = _next_version(
        parent_path, output_path, reason, expected_parent_sha256
    )
    annotation_id = f"ANN-{hashlib.sha256(os.urandom(32)).hexdigest()[:16]}"
    row = {
        "annotation_id": annotation_id,
        "sample_id": sample_id,
        "start_time_s": _finite_number(start_time_s, "start_time_s", minimum=0),
        "end_time_s": _finite_number(end_time_s, "end_time_s", minimum=0),
        "label": label,
        "status": status,
        "annotator_id": annotator_id,
        "basis": basis,
        "recorded_at_utc": _utc_now(),
        "supersedes": supersedes,
    }
    rows.append(row)
    # Validate the entire successor history before creating any output.
    manifest, rows = _validate_manifest(
        {**manifest, "annotations_sha256": _sha256_bytes(b"")}, rows
    )
    raw = _make_archive_bytes(manifest, rows)
    if (
        expected_parent_sha256 is not None
        and _sha256_file(Path(parent_path)) != expected_parent_sha256
    ):
        raise DatasetError("parent dataset version changed before publishing the revision")
    digest = _publish_new_archive(output_path, raw)
    return {
        "path": str(output_path),
        "dataset_id": manifest["dataset_id"],
        "dataset_version": manifest["dataset_version"],
        "annotation_id": annotation_id,
        "archive_sha256": digest,
    }


def verify_dataset(path: str | Path, source_root: str | Path) -> dict[str, Any]:
    manifest, rows, manifest_raw, annotations_raw, archive_raw = _read_archive(path)
    root = Path(source_root).resolve(strict=True)
    sample_map = {item["sample_id"]: item for item in manifest["samples"]}
    active_rows = _validate_annotation_history(rows, sample_map)
    samples: list[dict[str, Any]] = []
    for sample in manifest["samples"]:
        _, source = _resolve_stored_source(root, sample["source_path"])
        source_sha = _sha256_file(source)
        if source_sha != sample["source_sha256"]:
            raise DatasetError(f"sample {sample['sample_id']} source bytes have changed")
        sidecar_digest = None
        if sample["sidecar_path"] is not None:
            _, sidecar = _resolve_stored_source(root, sample["sidecar_path"])
            sidecar_digest = _sha256_file(sidecar)
            if sidecar_digest != sample["sidecar_sha256"]:
                raise DatasetError(f"sample {sample['sample_id']} sidecar bytes have changed")
        try:
            recording = load_recording(source)
        except (OSError, ValueError, TypeError) as exc:
            raise DatasetError(
                f"sample {sample['sample_id']} recording no longer loads: {exc}"
            ) from exc
        fingerprint = recording_fingerprint(recording)
        if fingerprint != sample["recording_fingerprint"]:
            raise DatasetError(
                f"sample {sample['sample_id']} canonical recording fingerprint has changed"
            )
        if recording.source_kind != sample["source_kind"]:
            raise DatasetError(f"sample {sample['sample_id']} source classification has changed")
        analysis = sample["analysis_window"]
        if (
            analysis["start_s"] < recording.acceleration.timestamps_s[0]
            or analysis["end_s"] > recording.acceleration.timestamps_s[-1]
        ):
            raise DatasetError(
                f"sample {sample['sample_id']} analysis window is outside the current recording"
            )
        baseline_start = analysis["start_s"]
        baseline_end = baseline_start + sample["quiet_baseline_seconds"]
        baseline_covered = _covered_by_no_event(
            active_rows, sample["sample_id"], baseline_start, baseline_end
        )
        samples.append(
            {
                "sample_id": sample["sample_id"],
                "recording_sha256": source_sha,
                "sidecar_sha256": sidecar_digest,
                "recording_fingerprint": fingerprint,
                "source_kind": sample["source_kind"],
                "quiet_baseline_covered_by_reviewed_no_event": baseline_covered,
            }
        )
    return {
        "status": "valid",
        "dataset_id": manifest["dataset_id"],
        "dataset_version": manifest["dataset_version"],
        "archive_sha256": _sha256_bytes(archive_raw),
        "manifest_sha256": _sha256_bytes(manifest_raw),
        "annotations_sha256": _sha256_bytes(annotations_raw),
        "active_annotation_count": len(active_rows),
        "samples": samples,
    }


def _merge_intervals(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    result: list[list[float]] = []
    for start, end in sorted(intervals):
        if end <= start:
            continue
        if result and start <= result[-1][1]:
            result[-1][1] = max(result[-1][1], end)
        else:
            result.append([start, end])
    return [(start, end) for start, end in result]


def _covered_by_no_event(
    rows: list[dict[str, Any]], sample_id: str, start: float, end: float
) -> bool:
    windows = _merge_intervals(
        [
            (row["start_time_s"], row["end_time_s"])
            for row in rows
            if row["sample_id"] == sample_id
            and row["status"] == "reviewed"
            and row["label"] == "no_event"
        ]
    )
    cursor = start
    for left, right in windows:
        if right <= cursor:
            continue
        if left > cursor + 1e-12:
            return False
        cursor = max(cursor, right)
        if cursor >= end - 1e-12:
            return True
    return False


def _intersection_with_windows(
    interval: tuple[float, float], windows: list[tuple[float, float]]
) -> list[tuple[float, float]]:
    start, end = interval
    return [
        (max(start, left), min(end, right))
        for left, right in windows
        if min(end, right) > max(start, left)
    ]


def _expand_and_clip(
    interval: tuple[float, float], windows: list[tuple[float, float]]
) -> list[tuple[float, float]]:
    return _merge_intervals(
        _intersection_with_windows(
            (interval[0] - MATCH_TOLERANCE_S, interval[1] + MATCH_TOLERANCE_S), windows
        )
    )


def _duration(intervals: list[tuple[float, float]]) -> float:
    return sum(end - start for start, end in _merge_intervals(intervals))


def _set_iou(left: list[tuple[float, float]], right: list[tuple[float, float]]) -> float:
    a, b = _merge_intervals(left), _merge_intervals(right)
    intersection = sum(max(0.0, min(x2, y2) - max(x1, y1)) for x1, x2 in a for y1, y2 in b)
    union = _duration(a) + _duration(b) - intersection
    return intersection / union if union > 0 else 0.0


def _maximum_cardinality_quality_match(
    labels: list[dict[str, Any]],
    detections: list[dict[str, Any]],
    coverage: list[tuple[float, float]],
) -> tuple[list[tuple[int, int, float]], list[list[bool]]]:
    n_labels, n_detections = len(labels), len(detections)
    if max(n_labels, n_detections) > MAX_MATCH_ITEMS_PER_SAMPLE:
        raise DatasetError(
            "per-sample event evaluation exceeds 256 labels or detections; split the recording into samples"
        )
    label_order = sorted(
        range(n_labels),
        key=lambda index: (labels[index].get("sample_id", ""), labels[index]["annotation_id"]),
    )
    detection_order = sorted(range(n_detections), key=lambda index: detections[index]["event_id"])
    ordered_labels = [labels[index] for index in label_order]
    ordered_detections = [detections[index] for index in detection_order]
    edges: list[list[float | None]] = [[None] * n_detections for _ in ordered_labels]
    for i, label in enumerate(ordered_labels):
        for j, detection in enumerate(ordered_detections):
            left = _expand_and_clip((label["start_time_s"], label["end_time_s"]), coverage)
            right = _expand_and_clip((detection["start_time_s"], detection["end_time_s"]), coverage)
            score = _set_iou(left, right)
            if score >= MATCH_MINIMUM_IOU:
                edges[i][j] = round(score * _MATCH_SCORE_SCALE)
    # Max-flow first gives maximum cardinality; min-cost among that flow maximizes IoU.
    # Nonnegative forward costs permit Dijkstra with reduced costs for each augmentation.
    source = 0
    label_base = 1
    detection_base = label_base + n_labels
    sink = detection_base + n_detections
    graph: list[list[list[int]]] = [[] for _ in range(sink + 1)]

    def add_edge(start: int, end: int, capacity: int, cost: int) -> None:
        forward = [end, capacity, cost, len(graph[end])]
        reverse = [start, 0, -cost, len(graph[start])]
        graph[start].append(forward)
        graph[end].append(reverse)

    for i in range(n_labels):
        add_edge(source, label_base + i, 1, 0)
    for i in range(n_labels):
        for j in range(n_detections):
            score = edges[i][j]
            if score is not None:
                add_edge(
                    label_base + i,
                    detection_base + j,
                    1,
                    _MATCH_SCORE_SCALE - int(score),
                )
    for j in range(n_detections):
        add_edge(detection_base + j, sink, 1, 0)

    potentials = [0] * len(graph)
    while True:
        distances: list[int | None] = [None] * len(graph)
        previous: list[tuple[int, int] | None] = [None] * len(graph)
        distances[source] = 0
        pending = [(0, source)]
        while pending:
            distance, node = heapq.heappop(pending)
            if distance != distances[node]:
                continue
            for edge_index, edge in enumerate(graph[node]):
                dest, capacity, cost, _ = edge
                reduced_cost = cost + potentials[node] - potentials[dest]
                candidate = distance + reduced_cost
                if capacity and (distances[dest] is None or candidate < distances[dest]):
                    distances[dest] = candidate
                    previous[dest] = (node, edge_index)
                    heapq.heappush(pending, (candidate, dest))
        if previous[sink] is None:
            break
        for node, distance in enumerate(distances):
            if distance is not None:
                potentials[node] += distance
        node = sink
        while node != source:
            prior, edge_index = previous[node]  # type: ignore[misc]
            edge = graph[prior][edge_index]
            edge[1] -= 1
            graph[node][edge[3]][1] += 1
            node = prior

    matches: list[tuple[int, int, float]] = []
    for i in range(n_labels):
        node = label_base + i
        for edge in graph[node]:
            dest, capacity, cost, _ = edge
            if detection_base <= dest < sink and capacity == 0:
                j = dest - detection_base
                matches.append(
                    (label_order[i], detection_order[j], float(edges[i][j]) / _MATCH_SCORE_SCALE)
                )
    matches.sort(
        key=lambda item: (
            labels[item[0]].get("sample_id", ""),
            labels[item[0]]["annotation_id"],
            detections[item[1]]["event_id"],
        )
    )
    original_edges = [[False] * n_detections for _ in labels]
    for i, label_index in enumerate(label_order):
        for j, detection_index in enumerate(detection_order):
            original_edges[label_index][detection_index] = edges[i][j] is not None
    return matches, original_edges


def _percentiles(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"median": None, "p95": None}
    return {"median": float(np.median(values)), "p95": float(np.percentile(values, 95))}


def _sample_evaluation(
    sample: dict[str, Any],
    rows: list[dict[str, Any]],
    source_root: str | Path,
) -> dict[str, Any]:
    _, source = _resolve_stored_source(source_root, sample["source_path"])
    if _sha256_file(source) != sample["source_sha256"]:
        raise DatasetError(
            f"sample {sample['sample_id']} recording bytes changed; refusing evaluation"
        )
    if sample["sidecar_path"] is not None:
        _, sidecar = _resolve_stored_source(source_root, sample["sidecar_path"])
        if _sha256_file(sidecar) != sample["sidecar_sha256"]:
            raise DatasetError(f"sample {sample['sample_id']} sidecar changed; refusing evaluation")
    recording = load_recording(source)
    if recording_fingerprint(recording) != sample["recording_fingerprint"]:
        raise DatasetError(f"sample {sample['sample_id']} fingerprint changed; refusing evaluation")
    analysis = sample["analysis_window"]
    config = EventDetectionConfig(baseline_duration_s=sample["quiet_baseline_seconds"])
    detection_result = detect_vibration_events(
        recording.acceleration, config, start_s=analysis["start_s"], end_s=analysis["end_s"]
    )
    sample_rows = [row for row in rows if row["sample_id"] == sample["sample_id"]]
    baseline_end = analysis["start_s"] + sample["quiet_baseline_seconds"]
    if not _covered_by_no_event(
        sample_rows, sample["sample_id"], analysis["start_s"], baseline_end
    ):
        raise DatasetError(
            f"sample {sample['sample_id']} detector quiet baseline lacks reviewed no_event coverage"
        )
    raw_coverage = [
        (row["start_time_s"], row["end_time_s"])
        for row in sample_rows
        if row["status"] == "reviewed" and row["label"] not in {None, "unknown"}
    ]
    baseline = (analysis["start_s"], baseline_end)
    coverage = _merge_intervals(
        [
            interval
            for raw in raw_coverage
            for interval in _intersection_with_windows(
                raw, [analysis and (analysis["start_s"], analysis["end_s"])]
            )
            if interval[1] > baseline_end
        ]
    )
    # The algorithm intentionally treats its initial quiet baseline as unscored.
    coverage = _merge_intervals(
        _intersection_with_windows((baseline_end, analysis["end_s"]), coverage)
    )
    excluded: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for row in sample_rows:
        if row["status"] != "reviewed":
            excluded[row["status"]].append((row["start_time_s"], row["end_time_s"]))
        elif row["label"] in {None, "unknown"}:
            excluded["unknown_label"].append((row["start_time_s"], row["end_time_s"]))
    excluded["detector_quiet_baseline"].append(baseline)
    labels = [
        row
        for row in sample_rows
        if row["status"] == "reviewed"
        and row["label"] in EVENT_LABELS
        and row["end_time_s"] > baseline_end
    ]
    labels.sort(key=lambda row: row["annotation_id"])
    eligible_detections = []
    for event in detection_result.events:
        clipped = _intersection_with_windows((event.start_time_s, event.end_time_s), coverage)
        if clipped:
            eligible_detections.append(
                {
                    "event_id": event.event_id,
                    "start_time_s": event.start_time_s,
                    "end_time_s": event.end_time_s,
                    "clipped_intervals": clipped,
                }
            )
    eligible_detections.sort(key=lambda item: item["event_id"])
    matches, candidate_edges = _maximum_cardinality_quality_match(
        labels, eligible_detections, coverage
    )
    matched_labels = {i for i, _, _ in matches}
    matched_detections = {j for _, j, _ in matches}
    duplicate_indices = {
        j
        for j in range(len(eligible_detections))
        if j not in matched_detections
        and any(candidate_edges[i][j] and i in matched_labels for i in range(len(labels)))
    }
    match_by_detection = {j: (i, score) for i, j, score in matches}
    detection_outcomes: dict[str, dict[str, Any]] = {}
    for index, detection in enumerate(eligible_detections):
        matched = match_by_detection.get(index)
        if matched is not None:
            label_index, score = matched
            detection_outcomes[detection["event_id"]] = {
                "status": "matched_tp",
                "annotation_id": labels[label_index]["annotation_id"],
                "candidate_annotation_ids": [
                    labels[i]["annotation_id"]
                    for i, edge in enumerate(candidate_edges)
                    if edge[index]
                ],
                "tolerant_iou": score,
            }
        elif index in duplicate_indices:
            detection_outcomes[detection["event_id"]] = {
                "status": "duplicate_trigger_fp",
                "annotation_id": None,
                "candidate_annotation_ids": [
                    labels[i]["annotation_id"]
                    for i, edge in enumerate(candidate_edges)
                    if edge[index]
                ],
                "tolerant_iou": None,
            }
        else:
            detection_outcomes[detection["event_id"]] = {
                "status": "false_positive",
                "annotation_id": None,
                "candidate_annotation_ids": [],
                "tolerant_iou": None,
            }
    all_detections = [
        {
            "event_id": event.event_id,
            "start_time_s": event.start_time_s,
            "end_time_s": event.end_time_s,
            "duration_s": event.end_time_s - event.start_time_s,
            **detection_outcomes.get(
                event.event_id,
                {
                    "status": "out_of_scored_scope",
                    "annotation_id": None,
                    "candidate_annotation_ids": [],
                    "tolerant_iou": None,
                },
            ),
        }
        for event in sorted(detection_result.events, key=lambda item: item.event_id)
    ]
    false_positive_count = len(eligible_detections) - len(matched_detections)
    offset_starts = [
        eligible_detections[j]["start_time_s"] - labels[i]["start_time_s"] for i, j, _ in matches
    ]
    offset_ends = [
        eligible_detections[j]["end_time_s"] - labels[i]["end_time_s"] for i, j, _ in matches
    ]
    by_label: dict[str, dict[str, int | float | None]] = {}
    for label_name in EVENT_LABELS:
        indexes = [i for i, row in enumerate(labels) if row["label"] == label_name]
        true_count = sum(i in matched_labels for i in indexes)
        by_label[label_name] = {
            "ground_truth_events": len(indexes),
            "detected_events": true_count,
            "missed_events": len(indexes) - true_count,
            "recall": true_count / len(indexes) if indexes else None,
        }
    valid_seconds = _duration(coverage)
    tp = len(matches)
    fp = false_positive_count
    fn = len(labels) - tp
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall
        else None
    )
    return {
        "sample_id": sample["sample_id"],
        "source_kind": sample["source_kind"],
        "source_basis": sample["source_basis"],
        "recording_sha256": sample["source_sha256"],
        "sidecar_sha256": sample["sidecar_sha256"],
        "recording_fingerprint": sample["recording_fingerprint"],
        "algorithm_id": "robust_noise_gate",
        "algorithm_version": detection_result.algorithm_version,
        "detector_sensor": "acceleration",
        "detector_configuration": asdict(config),
        "analysis_window": analysis,
        "detector_search_start_s": detection_result.detection_start_s,
        "quiet_baseline_window": {"start_s": baseline[0], "end_s": baseline[1]},
        "effective_reviewed_intervals": [
            {"start_s": start, "end_s": end} for start, end in coverage
        ],
        "effective_reviewed_seconds": valid_seconds,
        "excluded_intervals": {
            reason: [{"start_s": start, "end_s": end} for start, end in _merge_intervals(intervals)]
            for reason, intervals in sorted(excluded.items())
            if intervals
        },
        "excluded_seconds_by_reason": {
            reason: _duration(intervals)
            for reason, intervals in sorted(excluded.items())
            if intervals
        },
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "duplicate_trigger_fp": len(duplicate_indices),
        "false_positives_per_hour": fp / (valid_seconds / 3600) if valid_seconds > 0 else None,
        "false_positive_rate_status": "available"
        if valid_seconds > 0
        else "not_applicable_zero_reviewed_duration",
        "unmatched_ambiguous_detections": sum(
            j not in matched_detections and any(candidate_edges[i][j] for i in range(len(labels)))
            for j in range(len(eligible_detections))
        ),
        "out_of_scored_scope_detections": len(detection_result.events) - len(eligible_detections),
        "per_label_detection_recall": by_label,
        "matched_event_count": tp,
        "start_offset_s": {
            "signed": _percentiles(offset_starts),
            "absolute": _percentiles([abs(v) for v in offset_starts]),
        },
        "end_offset_s": {
            "signed": _percentiles(offset_ends),
            "absolute": _percentiles([abs(v) for v in offset_ends]),
        },
        "matches": [
            {
                "annotation_id": labels[i]["annotation_id"],
                "label": labels[i]["label"],
                "event_id": eligible_detections[j]["event_id"],
                "tolerant_iou": score,
                "start_offset_s": eligible_detections[j]["start_time_s"]
                - labels[i]["start_time_s"],
                "end_offset_s": eligible_detections[j]["end_time_s"] - labels[i]["end_time_s"],
            }
            for i, j, score in matches
        ],
        "detected_events": all_detections,
        "claim_boundary": "event detection only; no behavior classification or real-world accuracy claim",
    }


def evaluate_dataset(path: str | Path, source_root: str | Path) -> dict[str, Any]:
    manifest, rows, manifest_raw, annotations_raw, archive_raw = _read_archive(path)
    verified = verify_dataset(path, source_root)
    active_rows = _validate_annotation_history(
        rows, {item["sample_id"]: item for item in manifest["samples"]}
    )
    samples = [
        _sample_evaluation(sample, active_rows, source_root) for sample in manifest["samples"]
    ]
    by_source: dict[str, dict[str, Any]] = {}
    for kind in ("simulated", "measured", "unspecified"):
        group = [item for item in samples if item["source_kind"] == kind]
        tp = sum(item["tp"] for item in group)
        fp = sum(item["fp"] for item in group)
        fn = sum(item["fn"] for item in group)
        duration = sum(item["effective_reviewed_seconds"] for item in group)
        precision = tp / (tp + fp) if tp + fp else None
        recall = tp / (tp + fn) if tp + fn else None
        by_source[kind] = {
            "sample_count": len(group),
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": precision,
            "recall": recall,
            "f1": 2 * precision * recall / (precision + recall)
            if precision is not None and recall is not None and precision + recall
            else None,
            "duplicate_trigger_fp": sum(item["duplicate_trigger_fp"] for item in group),
            "effective_reviewed_seconds": duration,
            "false_positives_per_hour": fp / (duration / 3600) if duration > 0 else None,
        }
    return {
        "schema": "imu_analyzer_event_evaluation",
        "schema_version": 1,
        "evaluation_program_version": DATASET_TOOL_VERSION,
        "dataset_id": manifest["dataset_id"],
        "dataset_version": manifest["dataset_version"],
        "dataset_archive_sha256": _sha256_bytes(archive_raw),
        "manifest_sha256": _sha256_bytes(manifest_raw),
        "annotations_sha256": _sha256_bytes(annotations_raw),
        "taxonomy": manifest["taxonomy"],
        "matching_rule": {
            "id": MATCH_RULE_ID,
            "version": 1,
            "tolerance_seconds_each_side": MATCH_TOLERANCE_S,
            "minimum_tolerant_iou": MATCH_MINIMUM_IOU,
            "objective": ["maximum_cardinality", "maximum_total_iou", "stable_lexical_tiebreak"],
            "duplicate_rule": "unmatched detection with a candidate edge to an already matched annotation is duplicate-trigger FP, included once in total FP",
        },
        "sources_are_reported_separately": True,
        "source_strata": by_source,
        "samples": samples,
        "generated_at_utc": _utc_now(),
        "verification": verified,
        "performance_claim": "not a behavior-classification result; simulated/measured/unspecified are never combined as real-world accuracy",
        "status": "evaluated"
        if samples and any(item["effective_reviewed_seconds"] > 0 for item in samples)
        else "not_assessed_no_scored_samples",
    }


def write_evaluation_report(path: str | Path, report: dict[str, Any]) -> Path:
    """Write JSON to a new path only; used by CLI and desktop workflow alike."""
    import json

    target = Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8", newline="") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError as exc:
        raise DatasetError(f"report output already exists: {target}") from exc
    except (OSError, TypeError, ValueError) as exc:
        raise DatasetError(f"cannot write evaluation report: {exc}") from exc
    return target
