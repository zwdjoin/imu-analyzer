"""Offline dataset and annotation side panel for the existing desktop viewer."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .dataset import (
    ANNOTATION_STATUSES,
    EVENT_LABELS,
    DatasetError,
    evaluate_dataset,
    verify_dataset,
    write_evaluation_report,
)
from .dataset_workspace import (
    append_annotation_to_workspace,
    append_sample_to_workspace,
    create_dataset_workspace,
    scan_dataset_workspace,
)
from .events import recording_fingerprint
from .recording_io import load_recording


class _DatasetTaskThread(QThread):
    succeeded = Signal(int, str, object, object)
    failed = Signal(int, str, str, object)

    def __init__(
        self,
        task_id: int,
        action: str,
        context: object,
        operation: Callable[[], Any],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.task_id = task_id
        self.action = action
        self.context = context
        self.operation = operation

    def run(self) -> None:
        try:
            result = self.operation()
        except Exception as exc:  # noqa: BLE001 - errors are shown in the panel
            self.failed.emit(self.task_id, self.action, str(exc), self.context)
        else:
            self.succeeded.emit(self.task_id, self.action, result, self.context)


class DatasetWorkflowPanel(QWidget):
    """Directory-backed dataset browser and append-only annotation editor."""

    mode_changed = Signal(str)
    recording_requested = Signal(object, str, float, float)
    selection_requested = Signal(float, float)
    overlay_changed = Signal(object)
    close_safe = Signal()
    recording_cleared = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.workspace: Path | None = None
        self.source_root: Path | None = None
        self.scan: dict[str, Any] | None = None
        self.selected_version: dict[str, Any] | None = None
        self.selected_sample: dict[str, Any] | None = None
        self._context_generation = 0
        self._task_number = 0
        self._workers: dict[int, _DatasetTaskThread] = {}
        self._write_task_id: int | None = None
        self._active = False
        self._closing_after_tasks = False
        self._is_acceleration_view = True
        self._last_selection: tuple[float, float] | None = None
        self._suppress_selection_signal = False
        self._verified_source_context: tuple[str, str, str, str] | None = None
        self._loaded_sample_context: tuple[str, str, str, str] | None = None
        self._pending_sample_id: str | None = None
        self._evaluation_report: dict[str, Any] | None = None
        self._evaluation_context: tuple[str, str, str] | None = None

        root_layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        root_layout.addWidget(self.tabs)

        annotation_tab = QWidget()
        annotation_layout = QVBoxLayout(annotation_tab)
        workspace_actions = QHBoxLayout()
        self.create_workspace_button = QPushButton("新建数据集目录")
        self.open_workspace_button = QPushButton("打开数据集目录")
        workspace_actions.addWidget(self.create_workspace_button)
        workspace_actions.addWidget(self.open_workspace_button)
        annotation_layout.addLayout(workspace_actions)
        self.workspace_label = QLabel("尚未打开数据集目录")
        self.workspace_label.setWordWrap(True)
        annotation_layout.addWidget(self.workspace_label)

        source_actions = QHBoxLayout()
        self.choose_source_root_button = QPushButton("选择来源目录")
        source_actions.addWidget(self.choose_source_root_button)
        self.source_root_label = QLabel("未选择来源目录")
        self.source_root_label.setWordWrap(True)
        source_actions.addWidget(self.source_root_label, stretch=1)
        annotation_layout.addLayout(source_actions)

        self.chain_label = QLabel("版本链尚未检查")
        self.chain_label.setWordWrap(True)
        annotation_layout.addWidget(self.chain_label)
        version_row = QHBoxLayout()
        version_row.addWidget(QLabel("数据集版本"))
        self.version_selector = QComboBox()
        version_row.addWidget(self.version_selector, stretch=1)
        annotation_layout.addLayout(version_row)

        self.samples_table = QTableWidget(0, 3)
        self.samples_table.setHorizontalHeaderLabels(["样本", "来源", "SHA-256"])
        self.samples_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.samples_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.samples_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.samples_table.setMaximumHeight(120)
        annotation_layout.addWidget(self.samples_table)
        sample_actions = QHBoxLayout()
        self.load_sample_button = QPushButton("加载选中样本")
        self.add_recording_button = QPushButton("导入录制文件")
        sample_actions.addWidget(self.load_sample_button)
        sample_actions.addWidget(self.add_recording_button)
        annotation_layout.addLayout(sample_actions)

        integrity_row = QHBoxLayout()
        self.verify_button = QPushButton("验证来源完整性")
        self.integrity_label = QLabel("来源尚未验证")
        self.integrity_label.setWordWrap(True)
        integrity_row.addWidget(self.verify_button)
        integrity_row.addWidget(self.integrity_label, stretch=1)
        annotation_layout.addLayout(integrity_row)

        annotation_layout.addWidget(QLabel("当前版本的标注记录（可选择记录作为修订起点）"))
        self.annotations_table = QTableWidget(0, 7)
        self.annotations_table.setHorizontalHeaderLabels(
            ["开始", "结束", "标签", "状态", "标注者", "记录 ID", "当前"]
        )
        self.annotations_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.annotations_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.annotations_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.annotations_table.setMaximumHeight(170)
        annotation_layout.addWidget(self.annotations_table)

        self.selection_notice = QLabel(
            "人工标注使用 ACC 时间轴；GYRO 仅供上下文。覆盖色：绿色 reviewed、蓝色 no_event、紫色 unknown、"
            "橙色 disputed、红色 unjudgeable、灰色空白为未审核、灰蓝为 unlabeled；空白不自动成为 no_event。"
        )
        self.selection_notice.setWordWrap(True)
        annotation_layout.addWidget(self.selection_notice)
        form = QFormLayout()
        self.start_input = QDoubleSpinBox()
        self.end_input = QDoubleSpinBox()
        for field in (self.start_input, self.end_input):
            field.setDecimals(6)
            field.setRange(0.0, 1_000_000_000.0)
            field.setKeyboardTracking(False)
        form.addRow("开始时间 (s)", self.start_input)
        form.addRow("结束时间 (s)", self.end_input)
        self.label_selector = QComboBox()
        self.label_selector.addItem("（无标签）", None)
        for value in (*EVENT_LABELS, "no_event", "unknown"):
            self.label_selector.addItem(value, value)
        form.addRow("人工标签", self.label_selector)
        self.status_selector = QComboBox()
        for value in ANNOTATION_STATUSES:
            self.status_selector.addItem(value, value)
        form.addRow("审核状态", self.status_selector)
        self.annotator_input = QLineEdit()
        self.annotator_input.setPlaceholderText("可选的本地 pseudonym")
        form.addRow("标注者", self.annotator_input)
        self.basis_input = QLineEdit()
        self.basis_input.setPlaceholderText("依据应来自独立观察或记录，不以算法输出作真值")
        form.addRow("标注依据", self.basis_input)
        self.supersedes_selector = QComboBox()
        self.supersedes_selector.addItem("新标注", None)
        form.addRow("修订记录", self.supersedes_selector)
        self.revision_reason_input = QLineEdit()
        self.revision_reason_input.setPlaceholderText("必填：本次版本修订原因")
        form.addRow("修订原因", self.revision_reason_input)
        annotation_layout.addLayout(form)
        self.save_annotation_button = QPushButton("保存为不可变新版本")
        annotation_layout.addWidget(self.save_annotation_button)
        self.message_label = QLabel("算法检测结果在标注模式下隐藏。空白时间不会自动标成 no_event。")
        self.message_label.setWordWrap(True)
        annotation_layout.addWidget(self.message_label)
        annotation_layout.addStretch(1)
        annotation_scroll = QScrollArea()
        annotation_scroll.setWidgetResizable(True)
        annotation_scroll.setWidget(annotation_tab)
        self.tabs.addTab(annotation_scroll, "数据与标注")

        self.evaluation_tab = QWidget()
        evaluation_layout = QVBoxLayout(self.evaluation_tab)
        self.evaluation_notice = QLabel(
            "运行前请确认每个样本的初始静止基线已由人工审核并覆盖为 reviewed no_event。"
            " 来源完整性或基线不满足契约时将拒绝评估。"
        )
        self.evaluation_notice.setWordWrap(True)
        evaluation_layout.addWidget(self.evaluation_notice)
        evaluation_actions = QHBoxLayout()
        self.evaluate_button = QPushButton("验证并评估当前版本")
        self.export_evaluation_button = QPushButton("导出评估 JSON")
        self.export_evaluation_button.setEnabled(False)
        evaluation_actions.addWidget(self.evaluate_button)
        evaluation_actions.addWidget(self.export_evaluation_button)
        evaluation_layout.addLayout(evaluation_actions)
        self.evaluation_summary = QLabel("尚无当前版本评估结果")
        self.evaluation_summary.setWordWrap(True)
        evaluation_layout.addWidget(self.evaluation_summary)
        self.evaluation_events = QTableWidget(0, 5)
        self.evaluation_events.setHorizontalHeaderLabels(
            ["匹配状态", "时间 (s)", "事件/标注 ID", "标签", "匹配信息"]
        )
        self.evaluation_events.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.evaluation_events.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.evaluation_events.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        evaluation_layout.addWidget(self.evaluation_events, stretch=1)
        self.tabs.addTab(self.evaluation_tab, "评估结果")

        self.create_workspace_button.clicked.connect(self._create_workspace_dialog)
        self.open_workspace_button.clicked.connect(self._open_workspace_dialog)
        self.choose_source_root_button.clicked.connect(self._choose_source_root)
        self.version_selector.currentIndexChanged.connect(self._select_version_from_combo)
        self.samples_table.cellClicked.connect(self._select_sample_row)
        self.load_sample_button.clicked.connect(self._load_selected_sample)
        self.add_recording_button.clicked.connect(self._add_recording_dialog)
        self.verify_button.clicked.connect(self.verify_selected_sample)
        self.evaluate_button.clicked.connect(self._confirm_and_evaluate)
        self.export_evaluation_button.clicked.connect(self._export_evaluation_report)
        self.evaluation_events.cellClicked.connect(self._select_evaluation_row)
        self.annotations_table.cellClicked.connect(self._select_annotation_row)
        self.start_input.valueChanged.connect(self._selection_inputs_changed)
        self.end_input.valueChanged.connect(self._selection_inputs_changed)
        self.status_selector.currentIndexChanged.connect(self._update_controls)
        self.label_selector.currentIndexChanged.connect(self._update_controls)
        self.status_selector.currentIndexChanged.connect(self._update_label_status_contract)
        self._update_label_status_contract()
        self.save_annotation_button.clicked.connect(self.save_annotation)
        self.tabs.currentChanged.connect(self._emit_mode)
        self._update_controls()

    @property
    def has_running_tasks(self) -> bool:
        return bool(self._workers)

    @property
    def annotation_mode(self) -> bool:
        return self._active and self.tabs.currentIndex() == 0

    def request_close(self) -> bool:
        if not self._workers:
            return True
        self._closing_after_tasks = True
        self.setEnabled(False)
        self.message_label.setText("后台数据操作完成后将关闭窗口；当前任务不会被强制终止。")
        return False

    def set_active(self, active: bool) -> None:
        self._active = active
        self._emit_mode()
        if active and self._last_selection is not None:
            self.selection_requested.emit(*self._last_selection)

    def set_acceleration_view(self, is_acceleration: bool) -> None:
        self._is_acceleration_view = is_acceleration
        self.selection_notice.setText(
            (
                "ACC 时间轴是标注和正式评估基准。"
                if is_acceleration
                else "GYRO 仅用于上下文浏览；切回 ACC 后才能选择并保存标注窗口。"
            )
            + " 覆盖色：绿色 reviewed、蓝色 no_event、紫色 unknown、橙色 disputed、红色 unjudgeable、灰蓝 unlabeled、灰色空白未审核。"
        )
        self._update_controls()
        self._emit_overlay()

    def set_time_selection(self, start_s: float, end_s: float) -> None:
        if self.selected_sample is not None:
            window = self.selected_sample["analysis_window"]
            start_s = min(max(start_s, window["start_s"]), window["end_s"])
            end_s = min(max(end_s, window["start_s"]), window["end_s"])
        if end_s < start_s:
            start_s, end_s = end_s, start_s
        self._last_selection = (float(start_s), float(end_s))
        self._suppress_selection_signal = True
        try:
            self.start_input.setValue(start_s)
            self.end_input.setValue(end_s)
        finally:
            self._suppress_selection_signal = False
        self._update_controls()

    def _selection_inputs_changed(self, _value: float) -> None:
        if self._suppress_selection_signal:
            return
        start, end = self.start_input.value(), self.end_input.value()
        if self.selected_sample is not None:
            window = self.selected_sample["analysis_window"]
            start = min(max(start, float(window["start_s"])), float(window["end_s"]))
            end = min(max(end, float(window["start_s"])), float(window["end_s"]))
            if self.start_input.value() != start or self.end_input.value() != end:
                self._suppress_selection_signal = True
                try:
                    self.start_input.setValue(start)
                    self.end_input.setValue(end)
                finally:
                    self._suppress_selection_signal = False
        if end < start:
            self.end_input.setValue(start)
            end = start
        self._last_selection = (start, end)
        self._update_label_status_contract()
        self.selection_requested.emit(start, end)

    def _update_label_status_contract(self, *_args: object) -> None:
        status = self.status_selector.currentData()
        label = self.label_selector.currentData()
        if status == "unlabeled":
            if label is not None:
                self.label_selector.setCurrentIndex(0)
            self.label_selector.setEnabled(False)
        elif status == "unjudgeable":
            if label not in {None, "unknown"}:
                self.label_selector.setCurrentIndex(self.label_selector.findData("unknown"))
            self.label_selector.setEnabled(False)
        else:
            self.label_selector.setEnabled(True)
        self.label_selector.setToolTip(
            "unlabeled 状态不保存标签"
            if status == "unlabeled"
            else "unjudgeable 仅允许 unknown"
            if status == "unjudgeable"
            else "no_event 仅可用于已完整审核的闭区间"
        )

    def _emit_mode(self, *_args: object) -> None:
        if not self._active:
            mode = "inactive"
        elif self.tabs.currentIndex() == 0:
            mode = "annotation"
        else:
            mode = "evaluation"
        self.mode_changed.emit(mode)
        self._emit_overlay()

    def _emit_overlay(self) -> None:
        if not self._active or self.selected_sample is None or not self._is_acceleration_view:
            self.overlay_changed.emit(None)
            return
        if self.selected_version is None:
            self.overlay_changed.emit(None)
            return
        if self.annotation_mode and not self._sample_is_loaded():
            self.overlay_changed.emit(None)
            return
        if self.tabs.currentIndex() == 1 and not self._sample_is_loaded():
            self.overlay_changed.emit(None)
            return
        if not self.annotation_mode and self.tabs.currentIndex() != 1:
            self.overlay_changed.emit(None)
            return
        sample_id = self.selected_sample["sample_id"]
        start = float(self.selected_sample["analysis_window"]["start_s"])
        end = float(self.selected_sample["analysis_window"]["end_s"])
        annotations = [
            row
            for row in self.selected_version["active_annotations"]
            if row["sample_id"] == sample_id
        ]
        covered = sorted(
            (
                max(start, float(row["start_time_s"])),
                min(end, float(row["end_time_s"])),
            )
            for row in annotations
            if min(end, float(row["end_time_s"])) > max(start, float(row["start_time_s"]))
        )
        merged: list[list[float]] = []
        for left, right in covered:
            if merged and left <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], right)
            else:
                merged.append([left, right])
        gaps: list[tuple[float, float]] = []
        cursor = start
        for left, right in merged:
            if left > cursor:
                gaps.append((cursor, left))
            cursor = max(cursor, right)
        if cursor < end:
            gaps.append((cursor, end))
        evaluation_events = []
        if self.tabs.currentIndex() == 1 and self._current_evaluation() is not None:
            sample_report = self._current_evaluation()
            evaluation_events = sample_report["detected_events"]
        self.overlay_changed.emit(
            {
                "sample_id": sample_id,
                "analysis_window": {"start_s": start, "end_s": end},
                "annotations": annotations,
                "unreviewed_gaps": gaps,
                "evaluation_events": evaluation_events,
            }
        )

    def _current_evaluation(self) -> dict[str, Any] | None:
        if (
            self._evaluation_report is None
            or self.selected_version is None
            or self.selected_sample is None
            or self._evaluation_context
            != (
                self.selected_version["path"],
                self.selected_version["archive_sha256"],
                str(self.source_root) if self.source_root is not None else "",
            )
        ):
            return None
        return next(
            (
                item
                for item in self._evaluation_report["samples"]
                if item["sample_id"] == self.selected_sample["sample_id"]
            ),
            None,
        )

    def _sample_is_loaded(self) -> bool:
        return bool(
            self.selected_version is not None
            and self.selected_sample is not None
            and self._loaded_sample_context
            == (
                str(self.selected_version["path"]),
                self.selected_version["archive_sha256"],
                self.selected_sample["sample_id"],
                self.selected_sample["source_sha256"],
            )
        )

    def _create_workspace_dialog(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择新的空数据集目录")
        if not path:
            return
        dataset_id, accepted = QInputDialog.getText(self, "新建数据集", "Dataset ID")
        if not accepted:
            return
        reason, accepted = QInputDialog.getText(self, "新建数据集", "初始版本原因")
        if not accepted or not reason.strip():
            return
        root = Path(path).expanduser().resolve()
        self.workspace = root
        self.scan = None
        self.selected_version = None
        self.selected_sample = None
        self._clear_sample_view()
        self.workspace_label.setText(str(root))
        self._context_generation += 1
        self._start_task(
            "create_workspace",
            (str(root), self._context_generation),
            lambda: create_dataset_workspace(root, dataset_id.strip(), reason=reason.strip()),
            write=True,
        )

    def _open_workspace_dialog(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "打开数据集目录")
        if path:
            self.open_workspace(path)

    def open_workspace(self, path: str | Path) -> None:
        self.workspace = Path(path).expanduser().resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.scan = None
        self.selected_version = None
        self.selected_sample = None
        self._context_generation += 1
        generation = self._context_generation
        self.workspace_label.setText(str(self.workspace))
        self.chain_label.setText("正在读取数据集版本和父哈希链…")
        self._clear_sample_view()
        root = self.workspace
        self._start_task(
            "scan_workspace",
            (str(root), generation),
            lambda: scan_dataset_workspace(root),
        )

    def _choose_source_root(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择来源录制目录")
        if not path:
            return
        self.set_source_root(path)

    def set_source_root(self, path: str | Path) -> None:
        root = Path(path).expanduser().resolve(strict=True)
        if not root.is_dir():
            raise DatasetError("source root must be a directory")
        self.source_root = root
        self._verified_source_context = None
        self._loaded_sample_context = None
        self._evaluation_report = None
        self._evaluation_context = None
        self.recording_cleared.emit()
        self._context_generation += 1
        self.source_root_label.setText(str(root))
        self.integrity_label.setText("来源尚未验证")
        self._render_evaluation()
        self._update_controls()

    def _select_version_from_combo(self, index: int) -> None:
        if index < 0 or self.scan is None or self.scan["status"] == "multiple_datasets":
            return
        archive_path = self.version_selector.itemData(index)
        self._pending_sample_id = None
        self._context_generation += 1
        generation = self._context_generation
        self.selected_sample = None
        self.integrity_label.setText("来源尚未验证")
        self._clear_sample_view()
        scan = self.scan
        self._start_task(
            "read_version",
            (generation, str(archive_path)),
            lambda: _snapshot_from_scan(scan, archive_path),
        )

    def _populate_scan(self, scan: dict[str, Any], preferred_path: str | None = None) -> None:
        self.scan = scan
        self.version_selector.blockSignals(True)
        self.version_selector.clear()
        entries = scan["versions"]
        if scan["status"] == "multiple_datasets":
            self.chain_label.setText("目录中包含多个 dataset ID；请为每个数据集单独选择工作目录。")
        elif scan["status"] == "empty":
            self.chain_label.setText("空目录；可以新建数据集。")
        elif scan["status"] == "valid":
            latest = scan["latest"]
            self.chain_label.setText(
                f"版本链完整：{scan['dataset_id']} · 最新 v{latest['dataset_version']} · "
                f"{latest['archive_sha256'][:12]}"
            )
        else:
            detail = scan["issues"][0]["error"] if scan["issues"] else scan["status"]
            self.chain_label.setText(f"版本链状态：{scan['status']}；{detail}。不可追加新版本。")
        for entry in entries:
            self.version_selector.addItem(
                f"v{entry['dataset_version']} · {Path(entry['path']).name} · "
                f"{entry['archive_sha256'][:10]}",
                entry["path"],
            )
        wanted = preferred_path
        if wanted is None and scan["latest"] is not None:
            wanted = scan["latest"]["path"]
        index = self.version_selector.findData(wanted) if wanted else -1
        if index < 0 and entries and scan["status"] not in {"conflict", "multiple_datasets"}:
            index = self.version_selector.count() - 1
        self.version_selector.blockSignals(False)
        if index >= 0:
            self.version_selector.setCurrentIndex(index)
        elif not entries:
            self._update_controls()

    def _select_sample_row(self, row: int, _column: int) -> None:
        if self.selected_version is None:
            return
        item = self.samples_table.item(row, 0)
        if item is None:
            return
        sample_id = str(item.data(Qt.ItemDataRole.UserRole))
        self._context_generation += 1
        self.selected_sample = next(
            sample
            for sample in self.selected_version["manifest"]["samples"]
            if sample["sample_id"] == sample_id
        )
        self._verified_source_context = None
        self._loaded_sample_context = None
        self.recording_cleared.emit()
        self.integrity_label.setText("来源尚未验证")
        self._populate_annotations()
        window = self.selected_sample["analysis_window"]
        self.set_time_selection(window["start_s"], window["end_s"])
        self._emit_overlay()
        self._render_evaluation()
        self._update_controls()

    def _load_selected_sample(self) -> None:
        if (
            self.selected_sample is None
            or self.selected_version is None
            or self.source_root is None
        ):
            return
        sample = self.selected_sample
        archive = self.selected_version["path"]
        archive_sha256 = self.selected_version["archive_sha256"]
        workspace = self.workspace
        source_root = self.source_root
        context = (
            self._context_generation,
            str(workspace),
            str(archive),
            archive_sha256,
            sample["sample_id"],
            str(source_root),
        )

        def load_verified_sample() -> dict[str, Any]:
            verification = verify_dataset(archive, source_root)
            if verification["archive_sha256"] != archive_sha256:
                raise DatasetError("selected dataset archive changed; reopen the workspace")
            verified_sample = next(
                item for item in verification["samples"] if item["sample_id"] == sample["sample_id"]
            )
            if (
                verified_sample["recording_sha256"] != sample["source_sha256"]
                or verified_sample["recording_fingerprint"] != sample["recording_fingerprint"]
            ):
                raise DatasetError("selected source changed; reopen the workspace")
            source_path = (source_root / sample["source_path"]).resolve(strict=True)
            try:
                source_path.relative_to(source_root.resolve(strict=True))
            except ValueError as exc:
                raise DatasetError("sample recording escapes the selected source root") from exc
            recording = load_recording(source_path)
            with source_path.open("rb") as stream:
                loaded_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
            if (
                loaded_sha256 != sample["source_sha256"]
                or recording_fingerprint(recording) != sample["recording_fingerprint"]
            ):
                raise DatasetError("sample source changed while loading; retry after it is stable")
            return {
                "recording": recording,
                "path": str(source_path),
                "verification": verification,
                "sample": sample,
                "recording_sha256": sample["source_sha256"],
            }

        self._start_task("load_sample", context, load_verified_sample)

    def _add_recording_dialog(self) -> None:
        if self.source_root is None:
            QMessageBox.information(self, "选择来源目录", "请先选择独立来源目录。")
            return
        if self.selected_version is None:
            QMessageBox.information(self, "选择数据集", "请先打开或新建数据集目录。")
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "添加录制文件引用",
            str(self.source_root),
            "Recordings (*.csv *.json);;All files (*)",
        )
        if not path:
            return
        sample_id, accepted = QInputDialog.getText(self, "导入录制", "Sample ID")
        if not accepted:
            return
        reason, accepted = QInputDialog.getText(self, "导入录制", "版本修订原因")
        if not accepted or not reason.strip():
            return
        self.add_recording(path, sample_id.strip(), reason.strip())

    def add_recording(self, path: str | Path, sample_id: str, reason: str) -> None:
        if self.workspace is None or self.selected_version is None or self.source_root is None:
            raise DatasetError("open a dataset workspace and source root first")
        source_path = Path(path).expanduser().resolve(strict=True)
        root = self.source_root.resolve(strict=True)
        try:
            relative = source_path.relative_to(root)
        except ValueError as exc:
            raise DatasetError("recording must be beneath the selected source root") from exc
        parent = self.selected_version
        workspace = self.workspace
        context = self._write_context(parent)
        self._start_task(
            "add_sample",
            context,
            lambda: append_sample_to_workspace(
                workspace,
                parent["path"],
                expected_parent_sha256=parent["archive_sha256"],
                source_root=root,
                recording_path=relative,
                sample_id=sample_id,
                quiet_baseline_seconds=0.5,
                reason=reason,
            ),
            write=True,
        )

    def _populate_annotations(self) -> None:
        self.annotations_table.setRowCount(0)
        self.supersedes_selector.blockSignals(True)
        self.supersedes_selector.clear()
        self.supersedes_selector.addItem("新标注", None)
        if self.selected_version is None or self.selected_sample is None:
            self.supersedes_selector.blockSignals(False)
            return
        active = self.selected_version["active_annotations"]
        active_ids = {row["annotation_id"] for row in active}
        sample_id = self.selected_sample["sample_id"]
        annotations = [
            row for row in self.selected_version["annotations"] if row["sample_id"] == sample_id
        ]
        for row_index, row in enumerate(annotations):
            values = (
                f"{row['start_time_s']:.6f}",
                f"{row['end_time_s']:.6f}",
                row["label"] or "（无标签）",
                row["status"],
                row["annotator_id"] or "—",
                row["annotation_id"],
                "是" if row["annotation_id"] in active_ids else "否",
            )
            self.annotations_table.insertRow(row_index)
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setData(Qt.ItemDataRole.UserRole, row)
                self.annotations_table.setItem(row_index, column, cell)
            if row["annotation_id"] in active_ids:
                self.supersedes_selector.addItem(row["annotation_id"], row["annotation_id"])
        self.supersedes_selector.blockSignals(False)
        self._emit_overlay()

    def _select_annotation_row(self, row_index: int, _column: int) -> None:
        item = self.annotations_table.item(row_index, 0)
        if item is None:
            return
        annotation = item.data(Qt.ItemDataRole.UserRole)
        self.set_time_selection(annotation["start_time_s"], annotation["end_time_s"])
        self.label_selector.setCurrentIndex(
            max(0, self.label_selector.findData(annotation["label"]))
        )
        self.status_selector.setCurrentIndex(
            max(0, self.status_selector.findData(annotation["status"]))
        )
        self.annotator_input.setText(annotation["annotator_id"] or "")
        self.basis_input.setText(annotation["basis"])
        index = self.supersedes_selector.findData(annotation["annotation_id"])
        self.supersedes_selector.setCurrentIndex(max(0, index))

    def _write_context(self, parent: dict[str, Any]) -> tuple[Any, ...]:
        return (
            self._context_generation,
            str(self.workspace),
            str(parent["path"]),
            parent["archive_sha256"],
            self.selected_sample["sample_id"] if self.selected_sample else None,
            str(self.source_root) if self.source_root is not None else "",
        )

    def save_annotation(self) -> None:
        if self.workspace is None or self.source_root is None:
            return
        if self.selected_version is None or self.selected_sample is None:
            return
        if not self._is_acceleration_view:
            self.message_label.setText("请切回 ACC 时间轴后再保存人工标注。")
            return
        status = self.status_selector.currentData()
        label = self.label_selector.currentData()
        if status == "reviewed" and label is None:
            self.message_label.setText("reviewed 标注必须选择一个标签。")
            return
        if not self.basis_input.text().strip() or not self.revision_reason_input.text().strip():
            self.message_label.setText("标注依据和版本修订原因均须填写。")
            return
        parent = self.selected_version
        expected_context = (
            str(parent["path"]),
            parent["archive_sha256"],
            self.selected_sample["sample_id"],
            self.selected_sample["source_sha256"],
        )
        if self._verified_source_context != expected_context:
            self.message_label.setText("请先完成当前数据集版本与来源完整性验证。")
            return
        if self._loaded_sample_context != expected_context:
            self.message_label.setText("请先加载当前样本的已验证 ACC 波形，再保存人工标注。")
            return
        sample_id = self.selected_sample["sample_id"]
        start, end = self.start_input.value(), self.end_input.value()
        annotator = self.annotator_input.text().strip() or None
        basis = self.basis_input.text().strip()
        reason = self.revision_reason_input.text().strip()
        supersedes = self.supersedes_selector.currentData()
        context = self._write_context(parent)
        workspace = self.workspace
        source_root = self.source_root
        self._start_task(
            "append_annotation",
            context,
            lambda: append_annotation_to_workspace(
                workspace,
                parent["path"],
                expected_parent_sha256=parent["archive_sha256"],
                source_root=source_root,
                sample_id=sample_id,
                start_time_s=start,
                end_time_s=end,
                label=label,
                status=status,
                annotator_id=annotator,
                basis=basis,
                reason=reason,
                supersedes=supersedes,
            ),
            write=True,
        )

    def verify_selected_sample(self) -> None:
        if self.selected_version is None or self.source_root is None:
            return
        parent = self.selected_version
        source_root = self.source_root
        archive_sha256 = parent["archive_sha256"]
        self._start_task(
            "verify_sources",
            self._write_context(parent),
            lambda: _verify_archive(parent["path"], source_root, archive_sha256),
        )

    def _clear_sample_view(self) -> None:
        self.recording_cleared.emit()
        self._loaded_sample_context = None
        self._verified_source_context = None
        self.samples_table.setRowCount(0)
        self.annotations_table.setRowCount(0)
        self.selected_version = None
        self.selected_sample = None
        self._evaluation_report = None
        self._evaluation_context = None
        self.integrity_label.setText("来源尚未验证")
        self._render_evaluation()
        self._emit_overlay()
        self._update_controls()

    def _populate_samples(self) -> None:
        self.samples_table.setRowCount(0)
        if self.selected_version is None:
            return
        for row_index, sample in enumerate(self.selected_version["manifest"]["samples"]):
            self.samples_table.insertRow(row_index)
            values = (
                sample["sample_id"],
                sample["source_kind"],
                sample["source_sha256"][:12],
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setData(Qt.ItemDataRole.UserRole, sample["sample_id"])
                self.samples_table.setItem(row_index, column, cell)

    def _update_controls(self, *_args: object) -> None:
        scan = self.scan
        valid_tip = bool(
            scan
            and scan["status"] == "valid"
            and scan["latest"]
            and self.selected_version
            and scan["latest"]["path"] == self.selected_version["path"]
        )
        has_sample = self.selected_sample is not None
        no_write = self._write_task_id is None
        self.add_recording_button.setEnabled(
            valid_tip and self.source_root is not None and no_write
        )
        self.load_sample_button.setEnabled(has_sample and self.source_root is not None)
        self.verify_button.setEnabled(
            self.selected_version is not None and self.source_root is not None
        )
        self.evaluate_button.setEnabled(
            self.selected_version is not None
            and self.selected_sample is not None
            and self.source_root is not None
            and not self.has_running_tasks
        )
        self.export_evaluation_button.setEnabled(self._current_evaluation() is not None)
        self.save_annotation_button.setEnabled(
            self.annotation_mode
            and valid_tip
            and has_sample
            and self.source_root is not None
            and self._is_acceleration_view
            and self._sample_is_loaded()
            and self._verified_source_context == self._loaded_sample_context
            and no_write
        )
        self.create_workspace_button.setEnabled(no_write)
        self.open_workspace_button.setEnabled(no_write)
        self.choose_source_root_button.setEnabled(no_write)
        self.version_selector.setEnabled(no_write)
        self.samples_table.setEnabled(no_write)

    def _start_task(
        self,
        action: str,
        context: object,
        operation: Callable[[], Any],
        *,
        write: bool = False,
    ) -> None:
        if write and self._write_task_id is not None:
            self.message_label.setText("已有版本写入任务运行中；请等待完成。")
            return
        self._task_number += 1
        task_id = self._task_number
        worker = _DatasetTaskThread(task_id, action, context, operation, self)
        worker.succeeded.connect(self._task_succeeded)
        worker.failed.connect(self._task_failed)
        worker.finished.connect(lambda task_id=task_id: self._task_finished(task_id))
        self._workers[task_id] = worker
        if write:
            self._write_task_id = task_id
        self.message_label.setText(f"后台任务运行中：{action}…")
        self._update_controls()
        worker.start()

    def _confirm_and_evaluate(self) -> None:
        answer = QMessageBox.question(
            self,
            "运行离线评估",
            "评估会重新验证版本、来源文件、sidecar 和 fingerprint。\n\n"
            "请确认每个样本的初始静止基线均已人工审核为 reviewed no_event。"
            "未满足基线契约时评估会失败。继续运行？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.run_evaluation()

    def run_evaluation(self) -> None:
        if (
            self.selected_version is None
            or self.source_root is None
            or self.selected_sample is None
        ):
            return
        parent = self.selected_version
        archive_path = parent["path"]
        source_root = self.source_root
        self._evaluation_report = None
        self._evaluation_context = None
        self._render_evaluation()
        context = self._write_context(parent)
        self.evaluation_summary.setText("后台重新验证来源并运行确定性评估…")
        self._start_task(
            "evaluate_dataset",
            context,
            lambda: evaluate_dataset(archive_path, source_root),
        )

    def _render_evaluation(self) -> None:
        sample = self._current_evaluation()
        self.evaluation_events.setRowCount(0)
        self.export_evaluation_button.setEnabled(sample is not None)
        if sample is None or self._evaluation_report is None:
            self.evaluation_summary.setText("尚无当前版本评估结果")
            self._emit_overlay()
            return
        offsets = sample["start_offset_s"]
        strata_summary = " | ".join(
            f"{kind}: {item['sample_count']} samples TP/FP/FN "
            f"{item['tp']}/{item['fp']}/{item['fn']} P/R/F1 "
            f"{_fmt_metric(item['precision'])}/{_fmt_metric(item['recall'])}/"
            f"{_fmt_metric(item['f1'])} FP/h {_fmt_metric(item['false_positives_per_hour'])}"
            for kind, item in self._evaluation_report["source_strata"].items()
        )
        self.evaluation_summary.setText(
            f"{self._evaluation_report['dataset_id']} v{self._evaluation_report['dataset_version']} · "
            f"样本 {sample['sample_id']} ({sample['source_kind']}) · "
            f"版本 SHA-256 {self._evaluation_report['dataset_archive_sha256']}\n"
            f"录制 SHA-256 {sample['recording_sha256']} · "
            f"sidecar SHA-256 {sample['sidecar_sha256'] or '无'} · "
            f"fingerprint SHA-256 {sample['recording_fingerprint']['sha256']}\n"
            f"验证：{self._evaluation_report['verification']['status']} · "
            f"检测器 {sample['algorithm_id']} {sample['algorithm_version']} · "
            f"ACC 配置 {sample['detector_configuration']}\n"
            f"样本 TP/FP/FN {sample['tp']}/{sample['fp']}/{sample['fn']}，"
            f"重复触发 {sample['duplicate_trigger_fp']}，Precision/Recall/F1 "
            f"{_fmt_metric(sample['precision'])}/{_fmt_metric(sample['recall'])}/"
            f"{_fmt_metric(sample['f1'])}，FP/hour "
            f"{_fmt_metric(sample['false_positives_per_hour'])}；"
            f"候选歧义检测 {sample['unmatched_ambiguous_detections']}，"
            f"评分范围外检测 {sample['out_of_scored_scope_detections']}；"
            f"有效审核 {sample['effective_reviewed_seconds']:.3f}s，"
            f"排除时长 {sum(sample['excluded_seconds_by_reason'].values()):.3f}s；"
            f"起点偏差 median/P95 signed, absolute "
            f"{_fmt_metric(offsets['signed']['median'])}/{_fmt_metric(offsets['signed']['p95'])}, "
            f"{_fmt_metric(offsets['absolute']['median'])}/{_fmt_metric(offsets['absolute']['p95'])}s；"
            f"终点偏差 median/P95 signed, absolute "
            f"{_fmt_metric(sample['end_offset_s']['signed']['median'])}/"
            f"{_fmt_metric(sample['end_offset_s']['signed']['p95'])}, "
            f"{_fmt_metric(sample['end_offset_s']['absolute']['median'])}/"
            f"{_fmt_metric(sample['end_offset_s']['absolute']['p95'])}s\n"
            f"来源分层：{strata_summary}\n"
            "simulated/measured/unspecified 分层独立，不构成真实性能结论。"
        )
        matched_annotation_ids = {item["annotation_id"] for item in sample["matches"]}
        baseline_end = sample["quiet_baseline_window"]["end_s"]
        false_negative_ids: set[str] = set()
        if self.selected_version is not None:
            for annotation in self.selected_version["active_annotations"]:
                if (
                    annotation["sample_id"] == sample["sample_id"]
                    and annotation["status"] == "reviewed"
                    and annotation["label"] in EVENT_LABELS
                    and annotation["end_time_s"] > baseline_end
                    and annotation["annotation_id"] not in matched_annotation_ids
                ):
                    false_negative_ids.add(annotation["annotation_id"])
                    self._add_evaluation_row(
                        "FN 漏检",
                        annotation["start_time_s"],
                        annotation["end_time_s"],
                        annotation["annotation_id"],
                        annotation["label"],
                        "已审核事件无匹配检测",
                    )
            for annotation in self.selected_version["active_annotations"]:
                if (
                    annotation["sample_id"] == sample["sample_id"]
                    and annotation["annotation_id"] not in matched_annotation_ids
                    and annotation["annotation_id"] not in false_negative_ids
                ):
                    if annotation["status"] == "reviewed" and annotation["label"] == "no_event":
                        row_status = "已审核负例覆盖"
                        detail = "纳入审核覆盖时长；区间内没有标注目标事件"
                    else:
                        row_status = f"未评分 · {annotation['status']}"
                        detail = "不进入 TP/FP/FN；人工审核状态保留"
                    self._add_evaluation_row(
                        row_status,
                        annotation["start_time_s"],
                        annotation["end_time_s"],
                        annotation["annotation_id"],
                        annotation["label"] or "（无标签）",
                        detail,
                    )
        for event in sample["detected_events"]:
            detail = event["status"]
            if event["annotation_id"]:
                detail += f" → {event['annotation_id']}"
            elif event["candidate_annotation_ids"]:
                detail += "; 候选 " + ", ".join(event["candidate_annotation_ids"])
            self._add_evaluation_row(
                event["status"],
                event["start_time_s"],
                event["end_time_s"],
                event["event_id"],
                "检测事件",
                detail,
            )
        self._emit_overlay()

    def _add_evaluation_row(
        self, status: str, start: float, end: float, identifier: str, label: str, detail: str
    ) -> None:
        row = self.evaluation_events.rowCount()
        self.evaluation_events.insertRow(row)
        values = (status, f"{start:.6f}–{end:.6f}", identifier, label, detail)
        for column, value in enumerate(values):
            cell = QTableWidgetItem(value)
            cell.setData(Qt.ItemDataRole.UserRole, (start, end))
            self.evaluation_events.setItem(row, column, cell)

    def _select_evaluation_row(self, row: int, _column: int) -> None:
        if self.selected_sample is None or not self._sample_is_loaded():
            self.message_label.setText("请先加载此样本的已验证 ACC 波形，再定位评估事件。")
            return
        item = self.evaluation_events.item(row, 0)
        if item is None:
            return
        start, end = item.data(Qt.ItemDataRole.UserRole)
        self.set_time_selection(start, end)
        self.selection_requested.emit(start, end)

    def _export_evaluation_report(self) -> None:
        if self._current_evaluation() is None or self._evaluation_report is None:
            return
        default_name = (
            f"{self._evaluation_report['dataset_id']}-v"
            f"{self._evaluation_report['dataset_version']}-evaluation.json"
        )
        path, _ = QFileDialog.getSaveFileName(
            self,
            "导出当前版本评估报告",
            str((self.workspace or Path.cwd()) / default_name),
            "JSON (*.json)",
        )
        if not path:
            return
        try:
            written = write_evaluation_report(path, self._evaluation_report)
        except DatasetError as exc:
            QMessageBox.warning(self, "导出失败", str(exc))
            return
        self.message_label.setText(f"已导出当前不可变版本的评估报告：{written}")

    def _task_succeeded(self, task_id: int, action: str, result: object, context: object) -> None:
        if action == "scan_workspace":
            path, generation = context
            if str(self.workspace) != path or self._context_generation != generation:
                return
            self._populate_scan(result)
            return
        if action == "scan_after_write":
            workspace, generation, preferred, sample_id = context
            if str(self.workspace) != workspace or self._context_generation != generation:
                self.message_label.setText("版本写入完成；界面上下文已变化，请刷新版本目录。")
                return
            self._populate_scan(result, preferred)
            self._pending_sample_id = sample_id
            self.message_label.setText("不可变新版本已保存；历史版本未修改。")
            return
        if action == "create_workspace":
            path, generation = context
            if str(self.workspace) != path or self._context_generation != generation:
                self.message_label.setText(
                    f"数据集版本已创建于 {result['path']}；当前目录已切换，请重新打开该工作目录。"
                )
                return
            self._start_task(
                "scan_workspace",
                (path, generation),
                lambda: scan_dataset_workspace(path),
            )
            return
        if action == "read_version":
            generation, path = context
            if self._context_generation != generation:
                return
            self.selected_version = result
            self._evaluation_report = None
            self._evaluation_context = None
            self._populate_samples()
            self._clear_selected_sample()
            if self._pending_sample_id is not None:
                sample_id = self._pending_sample_id
                self._pending_sample_id = None
                self._select_sample_by_id(sample_id)
            self.message_label.setText(f"已打开 {Path(path).name}；来源文件尚未验证。")
            return
        if action == "evaluate_dataset":
            generation, workspace, archive, archive_sha, sample_id, source_root = context
            if not self._context_matches(
                generation, workspace, archive, archive_sha, sample_id, source_root
            ):
                return
            report = result
            if (
                report["dataset_archive_sha256"] != archive_sha
                or report["verification"]["archive_sha256"] != archive_sha
                or report["dataset_version"] != self.selected_version["dataset_version"]
            ):
                self.evaluation_summary.setText("评估结果归档哈希与当前版本不一致，已丢弃结果。")
                return
            self._evaluation_report = report
            self._evaluation_context = (archive, archive_sha, source_root)
            self._render_evaluation()
            self.message_label.setText(
                "完整性验证和确定性事件评估完成；报告绑定当前 ZIP 哈希及各样本检测配置。"
            )
            return
        if action == "load_sample":
            generation, workspace, archive, archive_sha, sample_id, source_root = context
            if not self._context_matches(
                generation, workspace, archive, archive_sha, sample_id, source_root
            ):
                return
            payload = result
            self.integrity_label.setText("来源、sidecar 与 fingerprint 验证通过")
            loaded_context = (
                archive,
                archive_sha,
                sample_id,
                payload["recording_sha256"],
            )
            self._verified_source_context = loaded_context
            self._loaded_sample_context = loaded_context
            sample = payload["sample"]
            window = sample["analysis_window"]
            self.recording_requested.emit(
                payload["recording"], payload["path"], window["start_s"], window["end_s"]
            )
            self._emit_overlay()
            self._update_controls()
            self.message_label.setText(f"已加载 {sample_id}；标签时间以 ACC 时间轴为准。")
            return
        if action == "verify_sources":
            generation, workspace, archive, archive_sha, _sample_id, source_root = context
            if not self._context_matches(
                generation, workspace, archive, archive_sha, _sample_id, source_root
            ):
                return
            self.integrity_label.setText("来源、sidecar 与 fingerprint 验证通过")
            if self.selected_sample is not None:
                self._verified_source_context = (
                    archive,
                    archive_sha,
                    self.selected_sample["sample_id"],
                    self.selected_sample["source_sha256"],
                )
            self.message_label.setText("当前数据集版本及来源完整性验证通过。")
            return
        if action in {"add_sample", "append_annotation"}:
            generation, workspace, _parent, _sha, sample_id, _source_root = context
            if str(self.workspace) != workspace or self._context_generation != generation:
                self.message_label.setText(
                    f"新版本已写入 {result['path']}；工作目录已切换，没有更改当前界面选择。"
                )
                return
            self.integrity_label.setText("来源验证通过；新版本已创建")
            self.revision_reason_input.clear()
            self.basis_input.clear()
            if self._context_generation == generation and sample_id:
                preferred = result["path"]
            else:
                preferred = None
            self._start_task(
                "scan_after_write",
                (workspace, self._context_generation, preferred, sample_id),
                lambda: scan_dataset_workspace(workspace),
            )
            return

    def _task_failed(self, _task_id: int, action: str, message: str, context: object) -> None:
        if action in {
            "load_sample",
            "verify_sources",
            "evaluate_dataset",
        } and not self._context_matches(*context):
            return
        if action in {"add_sample", "append_annotation"}:
            generation, workspace = context[0], context[1]
            if str(self.workspace) != workspace or self._context_generation != generation:
                return
        if action in {"scan_workspace", "read_version", "scan_after_write", "create_workspace"}:
            if action == "scan_workspace":
                path, generation = context
            elif action == "read_version":
                generation, _path = context
                path = str(self.workspace)
            elif action == "scan_after_write":
                path, generation, *_rest = context
            else:
                path, generation = context
            if str(self.workspace) != path or self._context_generation != generation:
                return
        if action == "verify_sources" or action == "load_sample":
            self.integrity_label.setText(f"完整性验证失败：{message}")
            self._evaluation_report = None
            self._evaluation_context = None
            self._render_evaluation()
        if action == "evaluate_dataset":
            self._evaluation_report = None
            self._evaluation_context = None
            self.evaluation_summary.setText(f"验证/评估失败：{message}")
        self.message_label.setText(f"{action} 失败：{message}")
        self._update_controls()

    def _task_finished(self, task_id: int) -> None:
        if task_id == self._write_task_id:
            self._write_task_id = None
        worker = self._workers.pop(task_id, None)
        if worker is not None:
            worker.deleteLater()
        self._update_controls()
        if self._closing_after_tasks and not self._workers:
            self.close_safe.emit()

    def _context_matches(
        self,
        generation: int,
        workspace: str,
        archive: str,
        archive_sha256: str,
        sample_id: str | None,
        source_root: str,
    ) -> bool:
        return bool(
            self._context_generation == generation
            and str(self.workspace) == workspace
            and self.selected_version is not None
            and str(self.selected_version["path"]) == archive
            and self.selected_version["archive_sha256"] == archive_sha256
            and (self.selected_sample["sample_id"] if self.selected_sample else None) == sample_id
            and (str(self.source_root) if self.source_root is not None else "") == source_root
        )

    def _clear_selected_sample(self) -> None:
        self.selected_sample = None
        self.annotations_table.setRowCount(0)
        self.integrity_label.setText("来源尚未验证")
        self._emit_overlay()
        self._update_controls()

    def _select_sample_by_id(self, sample_id: str) -> None:
        for row in range(self.samples_table.rowCount()):
            item = self.samples_table.item(row, 0)
            if item is not None and item.text() == sample_id:
                self.samples_table.selectRow(row)
                self._select_sample_row(row, 0)
                return


def _snapshot_from_scan(scan: dict[str, Any], path: str | Path) -> dict[str, Any]:
    for entry in scan["versions"]:
        if str(entry["path"]) == str(path):
            return entry
    raise DatasetError("selected dataset version is no longer present in this workspace")


def _verify_archive(
    path: str | Path,
    source_root: str | Path,
    expected_archive_sha256: str,
) -> dict[str, Any]:
    result = verify_dataset(path, source_root)
    if result["archive_sha256"] != expected_archive_sha256:
        raise DatasetError("selected dataset archive changed; reopen the workspace")
    return result


def _fmt_metric(value: float | None) -> str:
    return "N/A" if value is None else f"{value:.4g}"
