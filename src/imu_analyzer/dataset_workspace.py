"""Small directory-backed coordinator for immutable annotation dataset versions."""

from __future__ import annotations

import re
import stat
from pathlib import Path
from typing import Any

from .dataset import (
    DatasetError,
    add_annotation,
    add_sample,
    create_dataset,
    read_dataset_snapshot,
    verify_dataset,
)

_VERSION_FILENAME = re.compile(r"^dataset-v([0-9]{4,})\.zip$")


def _workspace_root(path: str | Path, *, create: bool = False) -> Path:
    root = Path(path).expanduser()
    if create:
        root.mkdir(parents=True, exist_ok=True)
    try:
        resolved = root.resolve(strict=True)
    except OSError as exc:
        raise DatasetError(f"dataset workspace is unavailable: {exc}") from exc
    if not resolved.is_dir():
        raise DatasetError("dataset workspace must be a directory")
    return resolved


def scan_dataset_workspace(path: str | Path) -> dict[str, Any]:
    """Inspect every version archive and verify one unambiguous parent-hash chain.

    Invalid entries, missing ancestors, duplicate versions, forks, and unrelated
    dataset IDs are returned as explicit workspace states. No version is selected
    as the tip when the chain is ambiguous or incomplete.
    """
    root = _workspace_root(path)
    entries: list[dict[str, Any]] = []
    issues: list[dict[str, str]] = []
    for archive_path in sorted(root.iterdir(), key=lambda item: item.name):
        if archive_path.suffix.lower() != ".zip":
            continue
        try:
            mode = archive_path.lstat().st_mode
            if stat.S_ISLNK(mode) or not stat.S_ISREG(mode):
                raise DatasetError("version archives must be regular, non-symlink files")
            snapshot = read_dataset_snapshot(archive_path)
            manifest = snapshot["manifest"]
            match = _VERSION_FILENAME.fullmatch(archive_path.name)
            if match and int(match.group(1)) != manifest["dataset_version"]:
                raise DatasetError("version filename does not match the archive dataset_version")
            entries.append(
                {
                    **snapshot,
                    "dataset_id": manifest["dataset_id"],
                    "dataset_version": manifest["dataset_version"],
                    "parent": manifest["parent"],
                }
            )
        except (DatasetError, OSError, ValueError) as exc:
            issues.append({"path": archive_path.name, "error": str(exc)})

    dataset_ids = sorted({entry["dataset_id"] for entry in entries})
    status = "empty"
    latest: dict[str, Any] | None = None
    ordered: list[dict[str, Any]] = []
    if issues:
        status = "invalid_archive"
    elif len(dataset_ids) > 1:
        status = "multiple_datasets"
        issues.append(
            {
                "path": str(root),
                "error": "workspace contains multiple dataset IDs; choose a separate workspace per dataset",
            }
        )
    elif entries:
        by_version: dict[int, list[dict[str, Any]]] = {}
        for entry in entries:
            by_version.setdefault(entry["dataset_version"], []).append(entry)
        duplicates = sorted(version for version, values in by_version.items() if len(values) != 1)
        if duplicates:
            status = "conflict"
            issues.append(
                {
                    "path": str(root),
                    "error": f"multiple archives claim dataset version(s): {duplicates}",
                }
            )
        else:
            ordered = [by_version[version][0] for version in sorted(by_version)]
            if ordered[0]["dataset_version"] != 1:
                status = "incomplete_chain"
                issues.append(
                    {"path": str(root), "error": "dataset version 1 is missing from the workspace"}
                )
            else:
                status = "valid"
                for index, entry in enumerate(ordered):
                    expected_version = index + 1
                    if entry["dataset_version"] != expected_version:
                        status = "incomplete_chain"
                        issues.append(
                            {
                                "path": entry["path"],
                                "error": f"dataset version {expected_version} is missing",
                            }
                        )
                        break
                    if expected_version == 1:
                        if entry["parent"] is not None:
                            status = "broken_chain"
                            issues.append(
                                {
                                    "path": entry["path"],
                                    "error": "version 1 unexpectedly has a parent",
                                }
                            )
                            break
                    else:
                        parent = ordered[index - 1]
                        expected_parent = {
                            "dataset_version": parent["dataset_version"],
                            "archive_sha256": parent["archive_sha256"],
                        }
                        if entry["parent"] != expected_parent:
                            status = "broken_chain"
                            issues.append(
                                {
                                    "path": entry["path"],
                                    "error": "parent version or archive SHA-256 does not match the previous version",
                                }
                            )
                            break
                if status == "valid":
                    latest = ordered[-1]
    return {
        "workspace": str(root),
        "status": status,
        "dataset_id": dataset_ids[0] if len(dataset_ids) == 1 else None,
        "versions": ordered if status not in {"conflict", "multiple_datasets"} else entries,
        "latest": latest,
        "issues": issues,
    }


def _assert_tip(
    workspace: str | Path,
    parent_path: str | Path,
    expected_parent_sha256: str,
) -> tuple[Path, dict[str, Any], Path]:
    root = _workspace_root(workspace)
    scan = scan_dataset_workspace(root)
    if scan["status"] != "valid" or scan["latest"] is None:
        raise DatasetError(f"cannot append a version: workspace chain status is {scan['status']}")
    parent_input = Path(parent_path).expanduser()
    if parent_input.is_symlink():
        raise DatasetError("parent archive may not be a symbolic link")
    selected = Path(parent_path).expanduser().resolve(strict=True)
    try:
        selected.relative_to(root)
    except ValueError as exc:
        raise DatasetError("parent archive must be inside the selected workspace") from exc
    latest = Path(scan["latest"]["path"]).resolve(strict=True)
    if selected != latest:
        raise DatasetError("new versions can only be appended to the verified workspace tip")
    if scan["latest"]["archive_sha256"] != expected_parent_sha256:
        raise DatasetError("workspace parent changed since it was selected; reopen the workspace")
    next_version = scan["latest"]["dataset_version"] + 1
    destination = root / f"dataset-v{next_version:04d}.zip"
    if destination.is_symlink() or destination.exists():
        raise DatasetError(f"dataset version output already exists: {destination.name}")
    return root, scan["latest"], destination


def create_dataset_workspace(
    workspace: str | Path,
    dataset_id: str,
    *,
    reason: str = "Initial dataset version",
) -> dict[str, Any]:
    root = _workspace_root(workspace, create=True)
    scan = scan_dataset_workspace(root)
    if scan["status"] != "empty":
        raise DatasetError("create a new dataset in an empty workspace directory")
    if any(root.iterdir()):
        raise DatasetError("create a new dataset only in an empty directory")
    destination = root / "dataset-v0001.zip"
    result = create_dataset(destination, dataset_id, reason)
    return {**result, "workspace": str(root)}


def append_sample_to_workspace(
    workspace: str | Path,
    parent_path: str | Path,
    *,
    expected_parent_sha256: str,
    source_root: str | Path,
    recording_path: str | Path,
    sample_id: str,
    analysis_start_s: float | None = None,
    analysis_end_s: float | None = None,
    quiet_baseline_seconds: float = 0.5,
    sensor_context: dict[str, Any] | None = None,
    reason: str,
) -> dict[str, Any]:
    root, _, destination = _assert_tip(workspace, parent_path, expected_parent_sha256)
    result = add_sample(
        parent_path,
        destination,
        source_root=source_root,
        recording_path=recording_path,
        sample_id=sample_id,
        analysis_start_s=analysis_start_s,
        analysis_end_s=analysis_end_s,
        quiet_baseline_seconds=quiet_baseline_seconds,
        sensor_context=sensor_context,
        reason=reason,
        expected_parent_sha256=expected_parent_sha256,
    )
    return {**result, "workspace": str(root)}


def append_annotation_to_workspace(
    workspace: str | Path,
    parent_path: str | Path,
    *,
    expected_parent_sha256: str,
    source_root: str | Path,
    sample_id: str,
    start_time_s: float,
    end_time_s: float,
    label: str | None,
    status: str,
    annotator_id: str | None,
    basis: str,
    reason: str,
    supersedes: str | None = None,
) -> dict[str, Any]:
    root, _, destination = _assert_tip(workspace, parent_path, expected_parent_sha256)
    # Bind labeling to the exact, still-readable source state before creating a revision.
    verify_dataset(parent_path, source_root)
    result = add_annotation(
        parent_path,
        destination,
        sample_id=sample_id,
        start_time_s=start_time_s,
        end_time_s=end_time_s,
        label=label,
        status=status,
        annotator_id=annotator_id,
        basis=basis,
        reason=reason,
        supersedes=supersedes,
        expected_parent_sha256=expected_parent_sha256,
    )
    return {**result, "workspace": str(root)}


def verify_workspace_parent(
    workspace: str | Path,
    parent_path: str | Path,
    expected_parent_sha256: str,
) -> dict[str, Any]:
    """Check optimistic concurrency and source integrity before GUI operations."""
    _, latest, _ = _assert_tip(workspace, parent_path, expected_parent_sha256)
    return latest
