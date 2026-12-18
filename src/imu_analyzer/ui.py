"""Desktop waveform viewer for importing or simulating M1 recordings."""
from __future__ import annotations

import sys
import threading
import time
from functools import partial
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .analysis import calculate_sensor_time_domain_features, calculate_statistics
from .calibration import calibrate_sensor, load_calibration_bundle, separate_dynamic_component
from .csv_io import CsvFormatError
from .dataset_ui import DatasetWorkflowPanel
from .events import (
    EventDetectionConfig,
    detect_vibration_events,
    parse_intensity_bins,
    recording_fingerprint,
)
from .filtering import FilterConfig, apply_filter
from .models import ImuRecording, SensorAxis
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
from .spectral import AxisSTFT, calculate_spectral_analysis, parse_frequency_bands
from .temperature import TemperatureSeries, load_temperature_csv
from .ui_theme import AXIS_COLORS, apply_industrial_theme, style_plot


class _LiveCaptureThread(QThread):
    batch_received = Signal(object)
    capture_finished = Signal(str, object)
    capture_failed = Signal(str)

    def __init__(
        self,
        host: str,
        port: int,
        destination: Path,
        duration_s: float,
        event_capture: tuple[str, float, float, float] | None = None,
        collector_listener: bool = False,
    ) -> None:
        super().__init__()
        self.host = host
        self.port = port
        self.destination = destination
        self.duration_s = duration_s
        self.event_capture = event_capture
        self.collector_listener = collector_listener
        self.stop_event = threading.Event()

    def run(self) -> None:
        from .providers import CollectorFramedProvider, TcpJsonProvider
        from .streaming import capture_stream

        provider = (
            CollectorFramedProvider(self.host, self.port, stop_event=self.stop_event)
            if self.collector_listener
            else TcpJsonProvider(self.host, self.port)
        )
        event_recorder = None
        if self.event_capture is not None:
            from .event_capture import (
                EventCaptureBuffer,
                EventTriggeredRecorder,
                PeakThresholdTrigger,
            )

            sensor, threshold, pre_seconds, post_seconds = self.event_capture
            event_recorder = EventTriggeredRecorder(
                EventCaptureBuffer(pre_seconds=pre_seconds, post_seconds=post_seconds),
                PeakThresholdTrigger(sensor=sensor, threshold=threshold),
                lambda event_id: self.destination.with_name(
                    f"{self.destination.stem}.{event_id}{self.destination.suffix}"
                ),
            )
        try:
            result = capture_stream(
                provider, self.destination, duration_s=self.duration_s,
                stop_event=self.stop_event, on_batch=self.batch_received.emit,
                event_recorder=event_recorder,
            )
        except Exception as exc:  # noqa: BLE001 - surface provider failures to the GUI
            self.capture_failed.emit(str(exc))
        else:
            event_paths = tuple(str(path) for path in event_recorder.saved) if event_recorder else None
            self.capture_finished.emit(str(result.output), event_paths)


class _DiagnosticExportThread(QThread):
    completed = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        recording,
        source_path,
        destination,
        output_format,
        workflow_parameters,
        event_configuration,
        parent=None,
    ):
        super().__init__(parent)
        self.recording = recording
        self.source_path = source_path
        self.destination = destination
        self.output_format = output_format
        self.workflow_parameters = workflow_parameters
        self.event_configuration = event_configuration

    def run(self) -> None:
        from .diagnostics import build_diagnostic_report, write_diagnostic_report

        try:
            report = build_diagnostic_report(
                self.recording,
                input_path=self.source_path,
                workflow_parameters=self.workflow_parameters,
                event_configuration=self.event_configuration,
            )
            write_diagnostic_report(
                self.destination,
                report,
                output_format=self.output_format,
                input_path=self.source_path,
            )
        except Exception as exc:  # noqa: BLE001 - surface diagnostic failures to the GUI
            self.failed.emit(str(exc))
        else:
            self.completed.emit(str(self.destination))


class MainWindow(QMainWindow):
    """Keep plotted data and interaction ranges tied to the source timestamps."""

    _MAX_SLIDER_VALUE = 2_147_483_647

    def __init__(self, recording: ImuRecording | None = None) -> None:
        super().__init__()
        self.setWindowTitle("IMU Analyzer")
        self.resize(1540, 920)
        self.setMinimumSize(960, 640)
        self.recording: ImuRecording | None = None
        self.recording_path: Path | None = None
        self._playhead_start_s = 0.0
        self._playhead_end_s = 0.0

        central = QWidget(self)
        central.setObjectName("applicationRoot")
        self.sensor_selector = QComboBox()
        self.sensor_selector.addItem("Acceleration", "acceleration")
        self.sensor_selector.addItem("Angular velocity", "angular_velocity")
        self.scenario_selector = QComboBox()
        for scenario in Scenario:
            self.scenario_selector.addItem(scenario.value.replace("_", " ").title(), scenario.value)
        self.seed_label = QLabel("Seed")
        self.seed_selector = QComboBox()
        self.seed_selector.addItems(["0", "1", "42", "1234"])
        self.duration_input = QDoubleSpinBox()
        self.duration_input.setRange(0.1, 3600)
        self.duration_input.setValue(10.0)
        self.duration_input.setSuffix(" s")
        self.duration_input.setToolTip("Simulated recording duration")
        self.acc_rate_input = QDoubleSpinBox()
        self.acc_rate_input.setRange(1, 100_000)
        self.acc_rate_input.setValue(100)
        self.acc_rate_input.setSuffix(" Hz ACC")
        self.gyro_rate_input = QDoubleSpinBox()
        self.gyro_rate_input.setRange(1, 100_000)
        self.gyro_rate_input.setValue(80)
        self.gyro_rate_input.setSuffix(" Hz GYRO")
        self.acc_noise_input = QDoubleSpinBox()
        self.acc_noise_input.setRange(0, 1000)
        self.acc_noise_input.setDecimals(5)
        self.acc_noise_input.setValue(0.003)
        self.acc_noise_input.setSuffix(" ACC σ")
        self.gyro_noise_input = QDoubleSpinBox()
        self.gyro_noise_input.setRange(0, 1000)
        self.gyro_noise_input.setDecimals(4)
        self.gyro_noise_input.setValue(0.2)
        self.gyro_noise_input.setSuffix(" GYRO σ")
        self.event_amplitude_input = QDoubleSpinBox()
        self.event_amplitude_input.setRange(0, 100_000)
        self.event_amplitude_input.setValue(0.35)
        self.event_amplitude_input.setSuffix(" event amp")
        self.event_count_input = QSpinBox()
        self.event_count_input.setRange(1, 1000)
        self.event_count_input.setValue(3)
        self.frequency_input = QDoubleSpinBox()
        self.frequency_input.setRange(0.001, 100_000)
        self.frequency_input.setValue(8)
        self.frequency_input.setSuffix(" Hz tone")
        self.load_button = QPushButton("Load CSV/JSON")
        self.dataset_workflow_button = QPushButton("Offline dataset / annotation")
        self.simulate_button = QPushButton("Generate sample")
        self.live_capture_button = QPushButton("Start TCP capture")
        self.collector_capture_button = QPushButton("Listen for Collector")
        self.stop_capture_button = QPushButton("Stop capture")
        self.stop_capture_button.setEnabled(False)
        self.live_event_checkbox = QCheckBox("Save threshold event windows")
        self.live_event_sensor_selector = QComboBox()
        self.live_event_sensor_selector.addItem("Acceleration", "acceleration")
        self.live_event_sensor_selector.addItem("Angular velocity", "angular_velocity")
        self.live_event_threshold_input = QDoubleSpinBox()
        self.live_event_threshold_input.setRange(0.000001, 1_000_000)
        self.live_event_threshold_input.setDecimals(6)
        self.live_event_threshold_input.setValue(1.0)
        self.live_event_threshold_input.setToolTip(
            "Raw absolute peak threshold in the selected sensor's declared unit; tune for the source."
        )
        self.live_event_pre_input = QDoubleSpinBox()
        self.live_event_pre_input.setRange(0, 3600)
        self.live_event_pre_input.setDecimals(2)
        self.live_event_pre_input.setValue(0)
        self.live_event_pre_input.setSuffix(" s pre")
        self.live_event_post_input = QDoubleSpinBox()
        self.live_event_post_input.setRange(0, 3600)
        self.live_event_post_input.setDecimals(2)
        self.live_event_post_input.setValue(0)
        self.live_event_post_input.setSuffix(" s post")
        self.live_event_controls = (
            self.live_event_sensor_selector,
            self.live_event_threshold_input,
            self.live_event_pre_input,
            self.live_event_post_input,
        )
        for widget in self.live_event_controls:
            widget.setEnabled(False)
        self.live_event_checkbox.toggled.connect(self._set_live_event_controls_enabled)
        self.save_button = QPushButton("Save CSV/JSON")
        self.save_button.setEnabled(False)
        self.analyze_button = QPushButton("Analyze selection")
        self.analyze_button.setEnabled(False)
        self.export_report_button = QPushButton("Export report")
        self.export_report_button.setEnabled(False)
        self.export_diagnostic_button = QPushButton("Export diagnostics")
        self.export_diagnostic_button.setEnabled(False)
        self.detect_events_checkbox = QCheckBox("Detect events")
        self.detect_events_checkbox.setChecked(False)
        self.event_baseline_input = QDoubleSpinBox()
        self.event_baseline_input.setRange(0.01, 3600)
        self.event_baseline_input.setDecimals(3)
        self.event_baseline_input.setValue(0.5)
        self.event_baseline_input.setSuffix(" s baseline")
        self.event_threshold_input = QDoubleSpinBox()
        self.event_threshold_input.setRange(0.000001, 1_000_000)
        self.event_threshold_input.setDecimals(6)
        self.event_threshold_input.setValue(0.01)
        self.event_threshold_input.setSuffix(" min threshold")
        self.event_sigma_input = QDoubleSpinBox()
        self.event_sigma_input.setRange(0.001, 1000)
        self.event_sigma_input.setDecimals(3)
        self.event_sigma_input.setValue(6)
        self.event_sigma_input.setSuffix(" × MAD")
        self.event_rms_window_input = QDoubleSpinBox()
        self.event_rms_window_input.setRange(0.001, 10)
        self.event_rms_window_input.setDecimals(3)
        self.event_rms_window_input.setValue(0.03)
        self.event_rms_window_input.setSuffix(" s RMS")
        self.event_release_ratio_input = QDoubleSpinBox()
        self.event_release_ratio_input.setRange(0.001, 0.999)
        self.event_release_ratio_input.setDecimals(3)
        self.event_release_ratio_input.setValue(0.5)
        self.event_release_ratio_input.setSuffix(" release ratio")
        self.event_release_duration_input = QDoubleSpinBox()
        self.event_release_duration_input.setRange(0, 3600)
        self.event_release_duration_input.setDecimals(3)
        self.event_release_duration_input.setValue(0.04)
        self.event_release_duration_input.setSuffix(" s release")
        self.event_minimum_duration_input = QDoubleSpinBox()
        self.event_minimum_duration_input.setRange(0, 3600)
        self.event_minimum_duration_input.setDecimals(3)
        self.event_minimum_duration_input.setValue(0)
        self.event_minimum_duration_input.setSuffix(" s minimum event")
        self.event_baseline_update_input = QDoubleSpinBox()
        self.event_baseline_update_input.setRange(0, 1)
        self.event_baseline_update_input.setDecimals(3)
        self.event_baseline_update_input.setValue(0.01)
        self.event_baseline_update_input.setSuffix(" baseline update")
        self.event_intensity_bins_input = QLineEdit()
        self.event_intensity_bins_input.setMaximumWidth(220)
        self.event_intensity_bins_input.setPlaceholderText("optional grades: low=0,0.1;high=0.1,*")
        self.filter_selector = QComboBox()
        self.filter_selector.addItem("No filter", None)
        self.filter_selector.addItem("Low-pass", "lowpass")
        self.filter_selector.addItem("High-pass", "highpass")
        self.filter_selector.addItem("Band-pass", "bandpass")
        self.cutoff_input = QLineEdit("20")
        self.cutoff_input.setMaximumWidth(90)
        self.cutoff_input.setPlaceholderText("Hz or LOW,HIGH")
        self.resample_rate_input = QLineEdit()
        self.resample_rate_input.setMaximumWidth(90)
        self.resample_rate_input.setPlaceholderText("optional Hz")
        self.temperature_input = QLineEdit()
        self.temperature_input.setMaximumWidth(80)
        self.temperature_input.setPlaceholderText("optional °C")
        self.window_selector = QComboBox()
        self.window_selector.addItems(["hann", "hamming", "blackman", "boxcar"])
        self.segment_length = QSpinBox()
        self.segment_length.setRange(4, 1_000_000)
        self.segment_length.setValue(256)
        self.bands_input = QLineEdit()
        self.bands_input.setPlaceholderText("name=low,high;name=low,high (optional Hz)")
        band_controls = QHBoxLayout()
        band_controls.addWidget(QLabel("Bands Hz"))
        band_controls.addWidget(self.bands_input)
        self.calibration_button = QPushButton("Load calibration JSON")
        self.calibration_label = QLabel("No calibration")
        self.calibration_bundle = None
        self.temperature_button = QPushButton("Load temperature CSV")
        self.temperature_label = QLabel("No temperature series")
        self.temperature_series: TemperatureSeries | None = None
        self.play_button = QPushButton("Play")
        self.play_button.setEnabled(False)
        self.pause_button = QPushButton("Pause")
        self.pause_button.setEnabled(False)
        self.playhead = QSlider(Qt.Orientation.Horizontal)
        self.playhead.setRange(0, 0)
        self.playhead.setEnabled(False)
        simulation_controls = QHBoxLayout()
        for widget in (QLabel("Simulation parameters"), self.acc_rate_input, self.gyro_rate_input,
                       self.acc_noise_input, self.gyro_noise_input, self.event_amplitude_input,
                       self.event_count_input, self.frequency_input):
            simulation_controls.addWidget(widget)
        live_event_controls = QHBoxLayout()
        live_event_controls.addWidget(self.live_event_checkbox)
        live_event_controls.addWidget(QLabel("Sensor"))
        for widget in self.live_event_controls:
            live_event_controls.addWidget(widget)
        live_event_controls.addWidget(QLabel(
            "Threshold uses source units; buffer bounded to 4096 batches / 1M samples / 64 MiB."
        ))
        analysis_controls = QHBoxLayout()
        analysis_controls.addWidget(QLabel("Filter"))
        analysis_controls.addWidget(self.filter_selector)
        analysis_controls.addWidget(QLabel("Cutoff Hz"))
        analysis_controls.addWidget(self.cutoff_input)
        analysis_controls.addWidget(QLabel("Resample Hz"))
        analysis_controls.addWidget(self.resample_rate_input)
        analysis_controls.addWidget(QLabel("Sensor °C"))
        analysis_controls.addWidget(self.temperature_input)
        analysis_controls.addWidget(QLabel("Window"))
        analysis_controls.addWidget(self.window_selector)
        analysis_controls.addWidget(QLabel("Segment"))
        analysis_controls.addWidget(self.segment_length)
        analysis_controls.addWidget(self.calibration_button)
        analysis_controls.addWidget(self.calibration_label)
        analysis_controls.addWidget(self.temperature_button)
        analysis_controls.addWidget(self.temperature_label)
        analysis_controls.addWidget(self.analyze_button)
        analysis_controls.addWidget(self.export_report_button)
        analysis_controls.addWidget(self.export_diagnostic_button)
        event_controls = QHBoxLayout()
        for widget in (
            self.detect_events_checkbox,
            self.event_baseline_input,
            self.event_sigma_input,
            self.event_threshold_input,
            self.event_rms_window_input,
            self.event_release_ratio_input,
            self.event_release_duration_input,
            self.event_minimum_duration_input,
            self.event_baseline_update_input,
            self.event_intensity_bins_input,
        ):
            event_controls.addWidget(widget)
        self._simulation_controls_layout = simulation_controls
        self._live_event_controls_layout = live_event_controls
        self._analysis_controls_layout = analysis_controls
        self._event_controls_layout = event_controls
        self._band_controls_layout = band_controls

        splitter = QSplitter(Qt.Orientation.Vertical)
        self.plots: list[pg.PlotWidget] = []
        self.curves = []
        self.filtered_curves = []
        self.range_regions = []
        self._syncing_selection_regions = False
        self.playhead_lines = []
        for axis in "xyz":
            plot = pg.PlotWidget()
            style_plot(plot)
            plot.setLabel("left", axis.upper())
            plot.showGrid(x=True, y=True, alpha=0.25)
            plot.setMouseEnabled(x=True, y=True)
            plot.setDownsampling(auto=True, mode="peak")
            plot.setClipToView(True)
            curve = plot.plot(pen=pg.mkPen(AXIS_COLORS[axis], width=1.5))
            filtered_curve = plot.plot(
                pen=pg.mkPen(AXIS_COLORS[axis], width=1.2, style=Qt.PenStyle.DashLine)
            )
            region = pg.LinearRegionItem(values=(0, 1), movable=True, brush=pg.mkBrush(55, 161, 174, 40))
            region.setZValue(10)
            plot.addItem(region)
            region.sigRegionChanged.connect(partial(self._selection_region_changed, region))
            playhead_line = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen("#dc6b35", width=1.5))
            playhead_line.setVisible(False)
            plot.addItem(playhead_line)
            self.plots.append(plot)
            self.curves.append(curve)
            self.filtered_curves.append(filtered_curve)
            self.range_regions.append(region)
            self.playhead_lines.append(playhead_line)
            splitter.addWidget(plot)
        self.waveform_splitter = splitter

        # The legacy three-pane plots remain available to analysis workflows and
        # compatibility tests. The operator workspace uses a true ACC/GYRO view,
        # each with its own source timestamps (the clocks are not assumed synced).
        self.display_waveforms = QWidget()
        display_layout = QVBoxLayout(self.display_waveforms)
        display_layout.setContentsMargins(0, 0, 0, 0)
        display_layout.setSpacing(4)
        self.sensor_display_plots: dict[str, pg.PlotWidget] = {}
        self.sensor_display_curves: dict[str, list] = {}
        self.sensor_value_labels: dict[str, list[QLabel]] = {}
        self.sensor_display_regions: dict[str, pg.LinearRegionItem] = {}
        self.sensor_display_playheads: dict[str, pg.InfiniteLine] = {}
        self._layout_compact: bool | None = None
        for sensor_key, sensor_title in (("acceleration", "加速度 ACC"), ("angular_velocity", "角速度 GYRO")):
            section = QFrame()
            section.setObjectName("waveformSection")
            section_layout = QVBoxLayout(section)
            section_layout.setContentsMargins(8, 4, 8, 4)
            heading = QHBoxLayout()
            heading.addWidget(QLabel(sensor_title))
            heading.addStretch(1)
            value_labels = []
            for axis in "xyz":
                label = QLabel(f"{axis.upper()}: —")
                label.setObjectName(f"axisValue_{axis}")
                label.setMinimumWidth(90)
                heading.addWidget(label)
                value_labels.append(label)
            section_layout.addLayout(heading)
            plot = pg.PlotWidget()
            style_plot(plot)
            plot.setLabel(
                "left",
                "Acceleration" if sensor_key == "acceleration" else "Angular velocity",
                units="g" if sensor_key == "acceleration" else "°/s",
            )
            plot.setLabel("bottom", "Sensor time", units="s")
            plot.showGrid(x=True, y=True, alpha=0.22)
            plot.setDownsampling(auto=True, mode="peak")
            plot.setClipToView(True)
            plot.addLegend(offset=(8, 8))
            curves = [
                plot.plot(pen=pg.mkPen(AXIS_COLORS[axis], width=1.6), name=axis.upper())
                for axis in "xyz"
            ]
            region = pg.LinearRegionItem(values=(0, 1), movable=sensor_key == "acceleration",
                                         brush=pg.mkBrush(55, 161, 174, 32))
            region.setZValue(10)
            if sensor_key == "acceleration":
                region.sigRegionChanged.connect(partial(self._selection_region_changed, region))
            else:
                region.setVisible(False)
            plot.addItem(region)
            line = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen("#3d9cff", width=1.3))
            line.setVisible(False)
            plot.addItem(line)
            section_layout.addWidget(plot, 1)
            display_layout.addWidget(section, 1)
            self.sensor_display_plots[sensor_key] = plot
            self.sensor_display_curves[sensor_key] = curves
            self.sensor_value_labels[sensor_key] = value_labels
            self.sensor_display_regions[sensor_key] = region
            self.sensor_display_playheads[sensor_key] = line
        self.display_waveforms.setObjectName("waveformPanel")

        self.spectral_tabs = QTabWidget()
        self.spectrum_plot = pg.PlotWidget()
        style_plot(self.spectrum_plot)
        self.spectrum_plot.setLabel("bottom", "Frequency", units="Hz")
        self.spectrum_plot.setLabel("left", "PSD", units="sensor unit²/Hz")
        self.spectrum_plot.addLegend()
        self.spectrum_curves = [
            self.spectrum_plot.plot(pen=pg.mkPen(color, width=1.4), name=f"{name} raw")
            for color, name in zip(("#147d92", "#7b5ca5", "#d08c24"), "XYZ", strict=True)
        ]
        self.filtered_spectrum_curves = [
            self.spectrum_plot.plot(
                pen=pg.mkPen(color, width=1.4, style=Qt.PenStyle.DashLine),
                name=f"{name} filtered",
            )
            for color, name in zip(("#147d92", "#7b5ca5", "#d08c24"), "XYZ", strict=True)
        ]
        self.spectral_tabs.addTab(self.spectrum_plot, "Welch PSD")
        self.spectrogram_plot = pg.PlotWidget()
        style_plot(self.spectrogram_plot)
        self.spectrogram_plot.setLabel("bottom", "Time", units="s")
        self.spectrogram_plot.setLabel("left", "Frequency", units="Hz")
        self.spectrogram_item = pg.ImageItem(axisOrder="row-major")
        self.spectrogram_plot.addItem(self.spectrogram_item)
        self.spectral_tabs.addTab(self.spectrogram_plot, "X-axis STFT")
        self.filtered_spectrogram_plot = pg.PlotWidget()
        style_plot(self.filtered_spectrogram_plot)
        self.filtered_spectrogram_plot.setLabel("bottom", "Time", units="s")
        self.filtered_spectrogram_plot.setLabel("left", "Frequency", units="Hz")
        self.filtered_spectrogram_item = pg.ImageItem(axisOrder="row-major")
        self.filtered_spectrogram_plot.addItem(self.filtered_spectrogram_item)
        self._filtered_stft_tab_index = self.spectral_tabs.addTab(
            self.filtered_spectrogram_plot, "Filtered X-axis STFT"
        )
        self.spectral_tabs.setTabVisible(self._filtered_stft_tab_index, False)
        self.spectral_tabs.setMinimumHeight(180)

        self.source_label = QLabel("Load a CSV file or generate a simulated recording.")
        self.status_label = QLabel("")
        statistics = QFormLayout()
        self.x_statistic = QLabel("—")
        self.y_statistic = QLabel("—")
        self.z_statistic = QLabel("—")
        for value_label in (self.x_statistic, self.y_statistic, self.z_statistic):
            value_label.setWordWrap(True)
            value_label.setMinimumWidth(0)
        statistics.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        statistics.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        statistics.addRow("X · Peak / RMS", self.x_statistic)
        statistics.addRow("Y · Peak / RMS", self.y_statistic)
        statistics.addRow("Z · Peak / RMS", self.z_statistic)
        self._statistics_layout = statistics
        self.events_table = QTableWidget(0, 9)
        self.events_table.setHorizontalHeaderLabels(
            ["Event", "Start (s)", "End (s)", "Duration (s)", "Peak / unit", "RMS / unit", "Crest", "Main frequency (Hz)", "Peak axis / rule type"]
        )
        self.events_table.setMinimumHeight(130)
        self.events_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.events_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.event_timeline = pg.PlotWidget()
        style_plot(self.event_timeline)
        self.event_timeline.setLabel("bottom", "ACC time", units="s")
        self.event_timeline.hideAxis("left")
        self.event_timeline.setMouseEnabled(x=True, y=False)
        self.event_timeline.setMinimumHeight(100)
        self.event_timeline.showGrid(x=True, y=False, alpha=0.2)
        self.event_timeline_scatter = pg.ScatterPlotItem(size=12, symbol="t", pxMode=True)
        self.event_timeline.addItem(self.event_timeline_scatter)
        self.event_timeline_scatter.sigClicked.connect(self._select_timeline_event)
        self.event_timeline_playhead = pg.InfiniteLine(
            angle=90, movable=False, pen=pg.mkPen("#3d9cff", width=1.2)
        )
        self.event_timeline_playhead.setVisible(False)
        self.event_timeline.addItem(self.event_timeline_playhead)
        self.event_timeline_points: list[tuple[float, int]] = []
        self._event_marker_lines: list[tuple[pg.PlotWidget, pg.InfiniteLine]] = []
        self._visible_event_marker_lines: list[tuple[pg.PlotWidget, pg.InfiniteLine]] = []
        self.analysis_results = QPlainTextEdit()
        self.analysis_results.setReadOnly(True)
        self.analysis_results.setMaximumHeight(130)
        self.analysis_results.setPlaceholderText("Selected-window features and spectrum will appear here.")
        self.analysis_results.setMaximumHeight(180)
        self._last_analysis_report: dict[str, object] | None = None
        self._dataset_annotation_mode = False
        self._dataset_workflow_active = False
        self._dataset_overlay_items: list[tuple[pg.PlotWidget, pg.LinearRegionItem]] = []
        self._capture_thread: _LiveCaptureThread | None = None
        self._diagnostic_thread: _DiagnosticExportThread | None = None
        self._live_series = {
            "acceleration": [([], []), ([], []), ([], [])],
            "angular_velocity": [([], []), ([], []), ([], [])],
        }
        self.dataset_panel = DatasetWorkflowPanel(self)
        self.dataset_dock = QDockWidget("离线数据集与人工标注", self)
        self.dataset_dock.setObjectName("datasetWorkflowDock")
        self.dataset_dock.setMinimumWidth(360)
        self.dataset_dock.setWidget(self.dataset_panel)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dataset_dock)
        self.dataset_dock.hide()
        self.dataset_panel.mode_changed.connect(self._set_dataset_mode)
        self.dataset_panel.recording_requested.connect(self._load_dataset_recording)
        self.dataset_panel.recording_cleared.connect(self._clear_dataset_recording)
        self.dataset_panel.selection_requested.connect(self._set_dataset_selection)
        self.dataset_panel.overlay_changed.connect(self._draw_dataset_overlay)
        self.dataset_panel.close_safe.connect(self.close)
        self.dataset_dock.visibilityChanged.connect(self.dataset_panel.set_active)

        self.sensor_selector.currentIndexChanged.connect(self._sensor_view_changed)
        self.dataset_workflow_button.clicked.connect(self._toggle_dataset_workflow)
        self.play_button.clicked.connect(self._start_playback)
        self.pause_button.clicked.connect(self._pause_playback)
        self.playhead.valueChanged.connect(self._seek_playhead)
        self.playback_timer = QTimer(self)
        self.playback_timer.setInterval(20)
        self.playback_timer.timeout.connect(self._advance_playback)
        self._playback_started_at = 0.0
        self._playback_start_time_s = 0.0
        self.load_button.clicked.connect(self._load_dialog)
        self.simulate_button.clicked.connect(self._generate)
        self.live_capture_button.clicked.connect(self._start_live_capture)
        self.collector_capture_button.clicked.connect(self._start_collector_capture)
        self.stop_capture_button.clicked.connect(self._stop_live_capture)
        self.save_button.clicked.connect(self._save_dialog)
        self.analyze_button.clicked.connect(self._analyze_selection)
        self.export_report_button.clicked.connect(self._export_report_dialog)
        self.export_diagnostic_button.clicked.connect(self._export_diagnostic_dialog)
        self.events_table.cellClicked.connect(self._select_event_row)
        self.calibration_button.clicked.connect(self._load_calibration_dialog)
        self.temperature_button.clicked.connect(self._load_temperature_dialog)
        self.filter_selector.currentIndexChanged.connect(self._invalidate_analysis)
        self.window_selector.currentIndexChanged.connect(self._invalidate_analysis)
        self.segment_length.valueChanged.connect(self._invalidate_analysis)
        self.cutoff_input.editingFinished.connect(self._invalidate_analysis)
        self.resample_rate_input.editingFinished.connect(self._invalidate_analysis)
        self.temperature_input.editingFinished.connect(self._invalidate_analysis)
        self.bands_input.editingFinished.connect(self._invalidate_analysis)
        self.detect_events_checkbox.toggled.connect(self._invalidate_analysis)
        for parameter in (
            self.event_baseline_input,
            self.event_sigma_input,
            self.event_threshold_input,
            self.event_rms_window_input,
            self.event_release_ratio_input,
            self.event_release_duration_input,
            self.event_minimum_duration_input,
            self.event_baseline_update_input,
        ):
            parameter.valueChanged.connect(self._invalidate_analysis)
        self.event_intensity_bins_input.editingFinished.connect(self._invalidate_analysis)
        self._build_industrial_shell(central)
        if recording is not None:
            self.set_recording(recording)

    def _build_industrial_shell(self, central: QWidget) -> None:
        app = QApplication.instance()
        if app is not None:
            apply_industrial_theme(app)

        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal, central)

        self.navigation_panel = QFrame()
        self.navigation_panel.setObjectName("navigationPanel")
        self.navigation_panel.setMinimumWidth(154)
        navigation = QVBoxLayout(self.navigation_panel)
        navigation.setContentsMargins(8, 12, 8, 10)
        navigation.setSpacing(6)
        self.navigation_heading = QLabel("WORKSPACE")
        self.navigation_heading.setObjectName("mutedLabel")
        navigation.addWidget(self.navigation_heading)
        self._navigation_buttons: dict[str, tuple[QPushButton, str, str]] = {}
        self._navigation_group = QButtonGroup(self)
        self._navigation_group.setExclusive(True)
        nav_items = (
            ("realtime", "◉", "实时采集"),
            ("history", "▤", "历史记录"),
            ("analysis", "⌁", "信号分析"),
            ("dataset", "▦", "数据集与标注"),
            ("events", "◇", "事件分析"),
        )
        for key, icon, label in nav_items:
            button = QPushButton(f"{icon}   {label}")
            button.setObjectName(f"navigation_{key}")
            button.setCheckable(True)
            button.setMinimumHeight(42)
            button.setToolTip(label)
            self._navigation_group.addButton(button)
            button.toggled.connect(
                lambda checked, workspace=key: self._select_workspace(workspace)
                if checked else None
            )
            navigation.addWidget(button)
            self._navigation_buttons[key] = (button, icon, label)
        navigation.addStretch(1)
        self.main_splitter.addWidget(self.navigation_panel)

        center = QWidget()
        center_layout = QVBoxLayout(center)
        center_layout.setContentsMargins(8, 6, 8, 6)
        center_layout.setSpacing(6)
        title_row = QHBoxLayout()
        title = QLabel("IMU Analyzer")
        title.setObjectName("applicationTitle")
        title_row.addWidget(title)
        subtitle = QLabel("惯性传感器分析工具")
        subtitle.setObjectName("mutedLabel")
        title_row.addWidget(subtitle)
        title_row.addStretch(1)
        center_layout.addLayout(title_row)

        self.workspace_stack = QStackedWidget()
        self.workspace_stack.setObjectName("workspaceStack")
        self._workspace_indices: dict[str, int] = {}
        self._add_workspace_page("realtime", "实时采集", self._realtime_page())
        self._add_workspace_page("history", "历史记录", self._history_page())
        self._add_workspace_page("analysis", "信号分析", self._analysis_page())
        self._add_workspace_page("dataset", "数据集与标注", self._dataset_page())
        self._add_workspace_page("events", "事件分析", self._events_page())

        center_splitter = QSplitter(Qt.Orientation.Vertical)
        center_splitter.addWidget(self.display_waveforms)
        center_splitter.addWidget(self.workspace_stack)
        center_splitter.setStretchFactor(0, 5)
        center_splitter.setStretchFactor(1, 2)
        center_splitter.setSizes([620, 250])
        center_layout.addWidget(center_splitter, 1)
        self.playback_bar = QFrame()
        self.playback_bar.setObjectName("playbackBar")
        playback_layout = QHBoxLayout(self.playback_bar)
        playback_layout.setContentsMargins(6, 3, 6, 3)
        playback_layout.addWidget(self.play_button)
        playback_layout.addWidget(self.pause_button)
        self.playback_time_label = QLabel("— / —")
        playback_layout.addWidget(self.playback_time_label)
        playback_layout.addWidget(self.playhead, 1)
        self.playback_bar.setVisible(False)
        center_layout.addWidget(self.playback_bar)
        self.main_splitter.addWidget(center)

        self.inspector_panel = QFrame()
        self.inspector_panel.setObjectName("inspectorPanel")
        self.inspector_panel.setMinimumWidth(210)
        inspector = QVBoxLayout(self.inspector_panel)
        inspector.setContentsMargins(12, 12, 12, 12)
        inspector.setSpacing(8)
        inspector_title = QLabel("采集状态与指标")
        inspector_title.setObjectName("sectionTitle")
        inspector.addWidget(inspector_title)
        source_title = QLabel("数据来源")
        source_title.setObjectName("mutedLabel")
        inspector.addWidget(source_title)
        self.source_label.setWordWrap(True)
        inspector.addWidget(self.source_label)
        status_title = QLabel("当前状态")
        status_title.setObjectName("mutedLabel")
        inspector.addWidget(status_title)
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumHeight(36)
        inspector.addWidget(self.status_label)
        metric_group = QGroupBox("当前选择 · Peak / RMS")
        metric_group.setLayout(self._statistics_layout)
        inspector.addWidget(metric_group)
        inspector.addStretch(1)
        self.main_splitter.addWidget(self.inspector_panel)
        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setStretchFactor(2, 0)
        self.main_splitter.setSizes([204, 1080, 256])
        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setStretchFactor(2, 0)
        root.addWidget(self.main_splitter)
        self.setCentralWidget(central)

        toolbar = QToolBar("全局操作", self)
        toolbar.setObjectName("globalToolbar")
        toolbar.setMovable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        for widget in (
            self.load_button,
            self.simulate_button,
            self.live_capture_button,
            self.collector_capture_button,
            self.stop_capture_button,
            self.save_button,
            self.dataset_workflow_button,
        ):
            toolbar.addWidget(widget)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar)

        self.statusBar().showMessage("Ready · data source not loaded")
        self._select_workspace("realtime")

    def _add_workspace_page(self, key: str, title: str, page: QWidget) -> None:
        page.setObjectName(f"workspacePage_{key}")
        page.setProperty("workspaceTitle", title)
        self._workspace_indices[key] = self.workspace_stack.addWidget(page)

    def _scroll_page(self, content: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(content)
        return scroll

    def _collapsible_section(self, title: str, content_layout, *, expanded: bool = False) -> QWidget:
        section = QWidget()
        layout = QVBoxLayout(section)
        layout.setContentsMargins(0, 0, 0, 0)
        toggle = QToolButton()
        toggle.setText(title)
        toggle.setCheckable(True)
        toggle.setChecked(expanded)
        toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        toggle.setStyleSheet("text-align: left; font-weight: 600;")
        body = QWidget()
        body.setLayout(content_layout)
        body.setVisible(expanded)
        toggle.toggled.connect(body.setVisible)
        toggle.toggled.connect(
            lambda checked: toggle.setArrowType(
                Qt.ArrowType.DownArrow if checked else Qt.ArrowType.RightArrow
            )
        )
        layout.addWidget(toggle)
        layout.addWidget(body)
        return section

    def _realtime_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(self._collapsible_section("模拟数据参数", self._simulation_controls_layout))
        layout.addWidget(self._collapsible_section("事件窗口采集选项", self._live_event_controls_layout))
        layout.addStretch(1)
        return self._scroll_page(page)

    def _history_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        source_row = QHBoxLayout()
        source_row.addWidget(QLabel("波形查看传感器"))
        source_row.addWidget(self.sensor_selector)
        source_row.addStretch(1)
        source_row.addWidget(QLabel("历史录制通过顶部工具栏加载"))
        layout.addLayout(source_row)
        note = QLabel("底部时间控制可定位或回放当前录制；ACC 与 GYRO 保持各自时间轴。")
        note.setObjectName("mutedLabel")
        layout.addWidget(note)
        layout.addStretch(1)
        return self._scroll_page(page)

    def _analysis_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        parameters = QWidget()
        parameters.setLayout(self._analysis_controls_layout)
        bands = QWidget()
        bands.setLayout(self._band_controls_layout)
        layout.addWidget(parameters)
        layout.addWidget(bands)
        layout.addWidget(self.spectral_tabs, 1)
        layout.addWidget(self.analysis_results)
        return self._scroll_page(page)

    def _dataset_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        title = QLabel("离线数据集、人工标注与评估")
        title.setObjectName("sectionTitle")
        note = QLabel("使用右侧数据集面板打开工作目录、检查版本、创建人工标注或运行确定性评估。")
        note.setWordWrap(True)
        open_button = QPushButton("打开数据集面板")
        open_button.clicked.connect(lambda: self.dataset_dock.show())
        layout.addWidget(title)
        layout.addWidget(note)
        layout.addWidget(open_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)
        return self._scroll_page(page)

    def _events_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(self._collapsible_section("事件检测参数", self._event_controls_layout))
        timeline_title = QLabel("检测事件时间轴 · ACC 时间基准")
        timeline_title.setObjectName("sectionTitle")
        layout.addWidget(timeline_title)
        layout.addWidget(self.event_timeline)
        layout.addWidget(self.events_table, 1)
        return self._scroll_page(page)

    def _select_workspace(self, key: str, *_args: object) -> None:
        index = self._workspace_indices.get(key)
        if index is None:
            return
        self.workspace_stack.setCurrentIndex(index)
        for name, (button, _icon, _label) in self._navigation_buttons.items():
            button.setChecked(name == key)
        if key == "dataset":
            self.dataset_dock.show()
            self.dataset_dock.raise_()
        else:
            self.dataset_dock.hide()
        self.statusBar().showMessage(
            f"{self.workspace_stack.currentWidget().property('workspaceTitle')} · "
            f"{self.source_label.text()}"
        )

    def _apply_responsive_layout(self) -> None:
        if not hasattr(self, "main_splitter"):
            return
        width = self.width()
        compact = width < 1280
        self.navigation_heading.setVisible(not compact)
        self.inspector_panel.setVisible(not compact)
        self.navigation_panel.setMinimumWidth(58 if compact else 154)
        self.navigation_panel.setMaximumWidth(70 if compact else 210)
        for button, icon, label in self._navigation_buttons.values():
            button.setText(icon if compact else f"{icon}   {label}")
        if compact != self._layout_compact:
            if compact:
                self.main_splitter.setSizes([64, max(360, width - 64), 0])
            else:
                self.main_splitter.setSizes([204, max(480, width - 204 - 256), 256])
            self._layout_compact = compact

    def _sensor(self) -> SensorAxis:
        if self.recording is None:
            raise ValueError("no recording is loaded")
        if self.sensor_selector.currentData() == "acceleration":
            return self.recording.acceleration
        return self.recording.angular_velocity

    def set_recording(self, recording: ImuRecording) -> None:
        self.playback_timer.stop()
        self.pause_button.setEnabled(False)
        self.play_button.setEnabled(True)
        self.recording = recording
        self.recording_path = None
        self.save_button.setEnabled(True)
        self.analyze_button.setEnabled(True)
        self.export_diagnostic_button.setEnabled(True)
        start, end = self._recording_bounds()
        self._playhead_start_s = start
        self._playhead_end_s = end
        duration_ms = round((end - start) * 1000)
        slider_max = min(max(duration_ms, 1) if end > start else 0, self._MAX_SLIDER_VALUE)
        self.playhead.setRange(0, slider_max)
        self.playhead.setEnabled(True)
        self._set_playhead_time(start)
        for line in self.playhead_lines:
            line.setVisible(True)
        for line in self.sensor_display_playheads.values():
            line.setVisible(True)
        self.source_label.setText(f"Source: {recording.source}")
        self.statusBar().showMessage(f"Recording loaded · {recording.source}")
        self.playback_bar.setVisible(True)
        acc_times = recording.acceleration.timestamps_s
        self.event_timeline.setXRange(float(acc_times[0]), float(acc_times[-1]), padding=0.01)
        self.event_timeline_playhead.setVisible(True)
        self._refresh_view()

    def _toggle_dataset_workflow(self) -> None:
        if self.dataset_dock.isVisible():
            self._select_workspace("history")
        else:
            self._select_workspace("dataset")

    def _set_dataset_mode(self, mode: str) -> None:
        self._dataset_annotation_mode = mode == "annotation"
        self._dataset_workflow_active = mode != "inactive"
        self.events_table.setVisible(mode == "inactive")
        self.detect_events_checkbox.setEnabled(mode == "inactive")
        if self._dataset_annotation_mode:
            self.detect_events_checkbox.setChecked(False)
            self._invalidate_analysis()
        self.dataset_panel._update_controls()

    def _load_dataset_recording(self, recording: ImuRecording, path: str, start_s: float, end_s: float) -> None:
        self.set_recording(recording)
        self.recording_path = Path(path)
        self.sensor_selector.setCurrentIndex(self.sensor_selector.findData("acceleration"))
        self._syncing_selection_regions = True
        try:
            for region in self.range_regions:
                region.setRegion((start_s, end_s))
            self.sensor_display_regions["acceleration"].setRegion((start_s, end_s))
        finally:
            self._syncing_selection_regions = False
        self.dataset_panel.set_time_selection(start_s, end_s)
        self._set_playhead_time(start_s)
        self._update_statistics()

    def _clear_dataset_recording(self) -> None:
        self.playback_timer.stop()
        self.recording = None
        self.recording_path = None
        self.play_button.setEnabled(False)
        self.pause_button.setEnabled(False)
        self.playhead.setRange(0, 0)
        self.playhead.setEnabled(False)
        self.playback_bar.setVisible(False)
        self.event_timeline_scatter.setData([])
        self.event_timeline_points.clear()
        self.event_timeline_playhead.setVisible(False)
        for curve in (*self.curves, *self.filtered_curves):
            curve.setData([], [])
        for curves in self.sensor_display_curves.values():
            for curve in curves:
                curve.setData([], [])
        for labels in self.sensor_value_labels.values():
            for label in labels:
                label.setText("—")
        self._syncing_selection_regions = True
        try:
            for region in self.range_regions:
                region.setBounds((0.0, 1.0))
                region.setRegion((0.0, 1.0))
        finally:
            self._syncing_selection_regions = False
        for label in (self.x_statistic, self.y_statistic, self.z_statistic):
            label.setText("—")
        self.source_label.setText("Select and load a verified dataset sample.")
        self.statusBar().showMessage("No recording loaded")
        self._invalidate_analysis()
        self._draw_dataset_overlay(None)

    def _set_dataset_selection(self, start_s: float, end_s: float) -> None:
        if self.recording is None:
            return
        self._syncing_selection_regions = True
        try:
            for region in self.range_regions:
                region.setRegion((start_s, end_s))
            self.sensor_display_regions["acceleration"].setRegion((start_s, end_s))
        finally:
            self._syncing_selection_regions = False
        self._update_statistics()

    def _draw_dataset_overlay(self, overlay: object) -> None:
        for plot, item in self._dataset_overlay_items:
            plot.removeItem(item)
        self._dataset_overlay_items.clear()
        if not overlay or not self._dataset_workflow_active:
            return
        if self._dataset_annotation_mode:
            for start, end in overlay["unreviewed_gaps"]:
                self._add_dataset_regions(start, end, brush=pg.mkBrush(120, 120, 120, 35), dotted=True)
        colors = {
            "reviewed": (36, 155, 90, 45),
            "disputed": (221, 150, 30, 55),
            "unjudgeable": (190, 70, 70, 50),
            "unlabeled": (100, 120, 160, 40),
        }
        for annotation in overlay["annotations"] if self._dataset_annotation_mode or self.dataset_panel.tabs.currentIndex() == 1 else ():
            brush_color = (
                (107, 90, 170, 55)
                if annotation["label"] == "unknown"
                else (58, 140, 170, 45)
                if annotation["label"] == "no_event"
                else colors[annotation["status"]]
            )
            self._add_dataset_regions(
                annotation["start_time_s"],
                annotation["end_time_s"],
                brush=pg.mkBrush(*brush_color),
            )
        event_colors = {
            "matched_tp": (40, 190, 100, 75),
            "duplicate_trigger_fp": (230, 140, 20, 85),
            "false_positive": (210, 55, 55, 80),
            "out_of_scored_scope": (105, 105, 105, 65),
        }
        for event in overlay.get("evaluation_events", []):
            self._add_dataset_regions(
                event["start_time_s"], event["end_time_s"],
                brush=pg.mkBrush(*event_colors[event["status"]]),
                dotted=event["status"] == "out_of_scored_scope",
            )

    def _add_dataset_regions(self, start: float, end: float, *, brush, dotted: bool = False) -> None:
        # Annotation and evaluation timestamps follow the ACC contract. Do not
        # project these regions onto the independent GYRO clock.
        for plot in (*self.plots, self.sensor_display_plots["acceleration"]):
            region = pg.LinearRegionItem(
                values=(start, end), movable=False, brush=brush,
                pen=pg.mkPen("#777777", style=Qt.PenStyle.DotLine) if dotted else None,
            )
            region.setZValue(3 if dotted else 4)
            plot.addItem(region)
            self._dataset_overlay_items.append((plot, region))

    def _sensor_view_changed(self, *_args: object) -> None:
        self._refresh_view()
        is_acceleration = self.sensor_selector.currentData() == "acceleration"
        self.dataset_panel.set_acceleration_view(is_acceleration)
        if is_acceleration and self.dataset_panel.selected_sample is not None:
            self._set_dataset_selection(
                self.dataset_panel.start_input.value(), self.dataset_panel.end_input.value()
            )
        self.dataset_panel._emit_overlay()

    def _recording_bounds(self) -> tuple[float, float]:
        assert self.recording is not None
        start = min(float(self.recording.acceleration.timestamps_s[0]),
                    float(self.recording.angular_velocity.timestamps_s[0]))
        end = max(float(self.recording.acceleration.timestamps_s[-1]),
                  float(self.recording.angular_velocity.timestamps_s[-1]))
        return start, end

    def _set_playhead_time(self, time_s: float) -> None:
        value = self._playhead_value_for_time(time_s)
        self.playhead.blockSignals(True)
        self.playhead.setValue(value)
        self.playhead.blockSignals(False)
        for line in self.playhead_lines:
            line.setValue(time_s)
        for sensor_key, line in self.sensor_display_playheads.items():
            line.setValue(time_s)
            if self.recording is None:
                line.setVisible(False)
                continue
            sensor = (self.recording.acceleration if sensor_key == "acceleration"
                      else self.recording.angular_velocity)
            line.setVisible(float(sensor.timestamps_s[0]) <= time_s <= float(sensor.timestamps_s[-1]))
        self.event_timeline_playhead.setValue(time_s)
        if self.recording is not None:
            self.playback_time_label.setText(
                f"{time_s:.3f} / {self._playhead_end_s:.3f} s"
            )

    def _playhead_value_for_time(self, time_s: float) -> int:
        duration = self._playhead_end_s - self._playhead_start_s
        slider_max = self.playhead.maximum()
        if duration <= 0 or slider_max <= 0:
            return 0
        relative_time = min(max(time_s - self._playhead_start_s, 0.0), duration)
        return round(relative_time / duration * slider_max)

    def _playhead_time_for_value(self, value: int) -> float:
        duration = self._playhead_end_s - self._playhead_start_s
        slider_max = self.playhead.maximum()
        if duration <= 0 or slider_max <= 0:
            return self._playhead_start_s
        bounded_value = min(max(value, 0), slider_max)
        return self._playhead_start_s + duration * bounded_value / slider_max

    def _seek_playhead(self, slider_value: int) -> None:
        time_s = self._playhead_time_for_value(slider_value)
        if self.playback_timer.isActive():
            self._playback_start_time_s = time_s
            self._playback_started_at = time.monotonic()
        for line in self.playhead_lines:
            line.setValue(time_s)
        for line in self.sensor_display_playheads.values():
            line.setValue(time_s)
        self.event_timeline_playhead.setValue(time_s)
        if self.recording is not None:
            self.playback_time_label.setText(
                f"{time_s:.3f} / {self._playhead_end_s:.3f} s"
            )

    def _start_playback(self) -> None:
        if self.recording is None:
            return
        if self.playhead.value() >= self.playhead.maximum():
            self._set_playhead_time(self._playhead_start_s)
        self._playback_start_time_s = self._playhead_time_for_value(self.playhead.value())
        self._playback_started_at = time.monotonic()
        self.playback_timer.start()
        self.play_button.setEnabled(False)
        self.pause_button.setEnabled(True)

    def _pause_playback(self) -> None:
        self.playback_timer.stop()
        self.play_button.setEnabled(self.recording is not None)
        self.pause_button.setEnabled(False)

    def _advance_playback(self) -> None:
        if self.recording is None:
            self._pause_playback()
            return
        _, end = self._recording_bounds()
        next_time = min(end, self._playback_start_time_s + time.monotonic() - self._playback_started_at)
        self._set_playhead_time(next_time)
        if next_time >= end:
            self._pause_playback()

    def _selection_region_changed(self, source_region: pg.LinearRegionItem, *_args: object) -> None:
        if self._syncing_selection_regions:
            return
        self._syncing_selection_regions = True
        try:
            selection = source_region.getRegion()
            for region in self.range_regions:
                if region is not source_region:
                    region.setRegion(selection)
        finally:
            self._syncing_selection_regions = False
        self._invalidate_analysis()
        self._update_statistics()
        if (
            hasattr(self, "dataset_panel")
            and self.sensor_selector.currentData() == "acceleration"
        ):
            start, end = sorted(source_region.getRegion())
            self.dataset_panel.set_time_selection(start, end)
            corrected = (
                self.dataset_panel.start_input.value(),
                self.dataset_panel.end_input.value(),
            )
            if abs(start - corrected[0]) > 1e-9 or abs(end - corrected[1]) > 1e-9:
                self._syncing_selection_regions = True
                try:
                    for region in self.range_regions:
                        region.setRegion(corrected)
                finally:
                    self._syncing_selection_regions = False

    def _refresh_view(self) -> None:
        if self.recording is None:
            return
        self._invalidate_analysis()
        sensor = self._sensor()
        self.setUpdatesEnabled(False)
        try:
            for plot, curve, channel in zip(
                self.plots, self.curves, (sensor.x, sensor.y, sensor.z), strict=True
            ):
                curve.setData(sensor.timestamps_s, channel, connect="finite")
                plot.setLabel("left", units=sensor.unit)
                plot.setLabel("bottom", "Time", units="s")
                plot.setXRange(float(sensor.timestamps_s[0]), float(sensor.timestamps_s[-1]), padding=0.01)
            self._syncing_selection_regions = True
            try:
                bounds = (float(sensor.timestamps_s[0]), float(sensor.timestamps_s[-1]))
                for region in self.range_regions:
                    region.setBounds(bounds)
                    region.setRegion(bounds)
            finally:
                self._syncing_selection_regions = False
            for curve in self.filtered_curves:
                curve.setData([], [])
            for sensor_key, display_sensor in (
                ("acceleration", self.recording.acceleration),
                ("angular_velocity", self.recording.angular_velocity),
            ):
                display_plot = self.sensor_display_plots[sensor_key]
                for curve, channel in zip(
                    self.sensor_display_curves[sensor_key],
                    (display_sensor.x, display_sensor.y, display_sensor.z), strict=True,
                ):
                    curve.setData(display_sensor.timestamps_s, channel, connect="finite")
                display_plot.setLabel("left", "Acceleration" if sensor_key == "acceleration"
                                      else "Angular velocity", units=display_sensor.unit)
                display_plot.setLabel("bottom", "Sensor time", units="s")
                display_plot.setXRange(float(display_sensor.timestamps_s[0]),
                                       float(display_sensor.timestamps_s[-1]), padding=0.01)
                region = self.sensor_display_regions[sensor_key]
                region.setBounds((float(display_sensor.timestamps_s[0]),
                                  float(display_sensor.timestamps_s[-1])))
                region.setRegion((float(display_sensor.timestamps_s[0]),
                                  float(display_sensor.timestamps_s[-1])))
                for axis, label, values in zip("xyz", self.sensor_value_labels[sensor_key],
                                               (display_sensor.x, display_sensor.y, display_sensor.z), strict=True):
                    label.setText(f"{axis.upper()}: {values[-1]:.4g} {display_sensor.unit}")
            self.status_label.setText(
                self._sampling_status(sensor)
            )
        finally:
            self.setUpdatesEnabled(True)
        self._update_statistics()

    def _update_statistics(self, *_args: object) -> None:
        if self.recording is None:
            return
        sensor = self._sensor()
        start, end = sorted(self.range_regions[0].getRegion())
        start = max(float(sensor.timestamps_s[0]), float(start))
        end = min(float(sensor.timestamps_s[-1]), float(end))
        try:
            values = calculate_statistics(sensor, start, end)
        except ValueError:
            for label in (self.x_statistic, self.y_statistic, self.z_statistic):
                label.setText("No samples in selection")
            return
        for label, axis in zip((self.x_statistic, self.y_statistic, self.z_statistic), "xyz", strict=True):
            result = values[axis]
            label.setText(
                f"Peak {result.peak:.6g} {result.unit} · RMS {result.rms:.6g} {result.unit} · "
                f"{result.sample_count} samples · {result.duration_s:.6g} s"
            )

    @staticmethod
    def _sampling_status(sensor: SensorAxis) -> str:
        if sensor.sample_count < 2:
            quality = "sampling quality unavailable (<2 samples)"
        else:
            summary = diagnose_sampling(sensor)
            quality = (
                f"{summary.nominal_rate_hz:.6g} Hz · jitter {summary.relative_jitter:.4g} · "
                f"{'uniform' if summary.is_uniform else 'irregular'}"
            )
        return f"{sensor.sample_count} samples · {sensor.duration_s:.6g} s · {sensor.unit} · {quality} · Raw values"

    def _invalidate_analysis(self, *_args: object) -> None:
        self._last_analysis_report = None
        self.export_report_button.setEnabled(False)
        self.analysis_results.clear()
        for curve in self.filtered_curves:
            curve.setData([], [])
        for curve in self.spectrum_curves:
            curve.setData([], [])
        for curve in self.filtered_spectrum_curves:
            curve.setData([], [])
        self.spectrogram_item.clear()
        self.filtered_spectrogram_item.clear()
        self.spectral_tabs.setTabVisible(self._filtered_stft_tab_index, False)
        self.events_table.setRowCount(0)
        self.event_timeline_scatter.setData([])
        self.event_timeline_points.clear()
        for plot, marker in self._event_marker_lines:
            plot.removeItem(marker)
        self._event_marker_lines.clear()
        for plot, marker in self._visible_event_marker_lines:
            plot.removeItem(marker)
        self._visible_event_marker_lines.clear()

    def _select_event_row(self, row: int, _column: int) -> None:
        start_item = self.events_table.item(row, 1)
        end_item = self.events_table.item(row, 2)
        if start_item is None or end_item is None:
            return
        start, end = float(start_item.data(Qt.ItemDataRole.UserRole)), float(
            end_item.data(Qt.ItemDataRole.UserRole)
        )
        if end <= start:
            end = start + max(1e-6, self._sensor().duration_s / max(1, self._sensor().sample_count))
        self._syncing_selection_regions = True
        try:
            for region in self.range_regions:
                region.setRegion((start, end))
            self.sensor_display_regions["acceleration"].setRegion((start, end))
        finally:
            self._syncing_selection_regions = False
        self._set_playhead_time(start)
        self._update_statistics()

    def _select_timeline_event(self, _scatter, points) -> None:
        if not points:
            return
        row = points[0].data()
        if isinstance(row, int) and 0 <= row < self.events_table.rowCount():
            self._select_event_row(row, 0)

    def _populate_events(self, events: list[dict[str, object]]) -> None:
        self.events_table.setRowCount(len(events))
        self.event_timeline_points = []
        timeline_spots = []
        for index, event in enumerate(events):
            start, end = float(event["start_time_s"]), float(event["end_time_s"])
            self.event_timeline_points.append((start, index))
            timeline_spots.append({
                "pos": (start, 0), "data": index, "brush": pg.mkBrush("#f06a63"),
                "pen": pg.mkPen("#ffaca5", width=1),
            })
            waveform = event["waveform_type"]
            values = (
                str(event["event_id"]), f"{start:.6g}", f"{end:.6g}",
                f"{float(event['duration_s']):.6g}",
                f"{float(event['peak_dynamic_magnitude']):.6g}",
                f"{float(event['rms_dynamic_magnitude']):.6g}",
                "unknown" if event["crest_factor"] is None else f"{float(event['crest_factor']):.6g}",
                "unknown" if event["dominant_frequency_hz"] is None else f"{float(event['dominant_frequency_hz']):.6g}",
                f"{event['peak_axis']} / {waveform['label']}"
                if waveform["status"] != "experimental_rule"
                else f"{event['peak_axis']} / experimental: {waveform['label']}",
            )
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                if column == 1:
                    item.setData(Qt.ItemDataRole.UserRole, start)
                elif column == 2:
                    item.setData(Qt.ItemDataRole.UserRole, end)
                self.events_table.setItem(index, column, item)
            for marker_time, color in ((start, "#b93c55"), (end, "#d08c24")):
                for plot in self.plots:
                    marker = pg.InfiniteLine(
                        angle=90, movable=False, pen=pg.mkPen(color, width=1.5)
                    )
                    marker.setPos(marker_time)
                    marker.setZValue(20)
                    plot.addItem(marker)
                    self._event_marker_lines.append((plot, marker))
                display_plot = self.sensor_display_plots["acceleration"]
                marker = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen(color, width=1.5))
                marker.setPos(marker_time)
                marker.setZValue(20)
                display_plot.addItem(marker)
                self._visible_event_marker_lines.append((display_plot, marker))
        self.event_timeline_scatter.setData(timeline_spots)

    @staticmethod
    def _set_spectrogram(
        item: pg.ImageItem,
        spectrum: AxisSTFT,
        sample_rate_hz: float,
        nperseg: int,
    ) -> None:
        item.setImage(spectrum.power_per_hz, autoLevels=True)
        frame_width = (
            float(np.median(np.diff(spectrum.times_s)))
            if len(spectrum.times_s) > 1
            else nperseg / sample_rate_hz
        )
        frequency_width = sample_rate_hz / nperseg
        item.setRect(
            QRectF(
                float(spectrum.times_s[0]),
                float(spectrum.frequencies_hz[0]),
                frame_width * len(spectrum.times_s),
                frequency_width * len(spectrum.frequencies_hz),
            )
        )

    def _analyze_selection(self) -> None:
        if self.recording is None:
            return
        self._invalidate_analysis()
        sensor_name = str(self.sensor_selector.currentData())
        raw_sensor = self._sensor()
        requested_start, requested_end = sorted(self.range_regions[0].getRegion())
        analysis_sensor = raw_sensor
        analysis_component = "raw"
        calibration_reference = None
        resampling_info: dict[str, float | bool | None] | None = None
        try:
            temperature_text = self.temperature_input.text().strip()
            temperature_c = float(temperature_text) if temperature_text else None
            bundle = self.calibration_bundle
            temperature_series = self.temperature_series
            if temperature_c is not None and temperature_series is not None:
                raise ValueError("use either Sensor °C or the loaded temperature series, not both")
            if bundle is not None:
                sensor_calibration = (
                    bundle.acceleration if sensor_name == "acceleration" else bundle.angular_velocity
                )
                if temperature_series is not None and (
                    sensor_calibration is None or sensor_calibration.temperature_coefficient is None
                ):
                    raise ValueError(
                        "the selected sensor calibration has no temperature compensation model"
                    )
                if sensor_calibration is not None:
                    analysis_sensor = calibrate_sensor(
                        analysis_sensor,
                        sensor_calibration,
                        temperature_c=temperature_c if temperature_series is None else None,
                        temperatures_c=(
                            temperature_series.interpolate(raw_sensor)
                            if temperature_series is not None
                            and sensor_calibration.temperature_coefficient is not None
                            else None
                        ),
                    )
                    analysis_component = "calibrated"
                    calibration_reference = sensor_calibration.reference
                elif temperature_c is not None or temperature_series is not None:
                    raise ValueError("selected sensor has no calibration entry for temperature compensation")
            elif temperature_c is not None:
                raise ValueError("provide a calibration bundle before entering Sensor °C")
            elif temperature_series is not None:
                raise ValueError("provide a calibration bundle before loading a temperature series")
            if (
                bundle is not None
                and sensor_name == "acceleration"
                and bundle.static_acceleration_reference is not None
            ):
                components = separate_dynamic_component(
                    analysis_sensor,
                    static_reference=bundle.static_acceleration_reference,
                )
                analysis_sensor = components.dynamic
                analysis_component = "explicit_dynamic"
            rate_text = self.resample_rate_input.text().strip()
            if rate_text:
                # Preserve the requested processing order: explicit calibration and
                # component separation happen before any timestamp conversion.
                source_rate = diagnose_sampling(analysis_sensor).nominal_rate_hz
                resampled = resample_uniform(analysis_sensor, float(rate_text))
                analysis_sensor = resampled.sensor
                resampling_info = {
                    "source_rate_hz": source_rate,
                    "source_nyquist_hz": source_rate / 2.0,
                    "requested_rate_hz": resampled.requested_rate_hz,
                    "effective_rate_hz": resampled.effective_rate_hz,
                    "analysis_nyquist_hz": resampled.effective_rate_hz / 2.0,
                    "maximum_supported_frequency_hz": min(
                        source_rate, resampled.effective_rate_hz
                    ) / 2.0,
                    "anti_alias_applied": resampled.anti_alias_applied,
                    "cutoff_hz": resampled.cutoff_hz,
                }

            start = max(float(requested_start), float(analysis_sensor.timestamps_s[0]))
            end = min(float(requested_end), float(analysis_sensor.timestamps_s[-1]))
            if start > end:
                raise ValueError("selected range does not overlap the analysis time axis")

            nperseg = min(self.segment_length.value(), analysis_sensor.sample_count)
            window = str(self.window_selector.currentText())
            custom_bands = parse_frequency_bands(self.bands_input.text())
            selected_count = int(np.count_nonzero(
                (analysis_sensor.timestamps_s >= start) & (analysis_sensor.timestamps_s <= end)
            ))
            effective_nperseg = min(nperseg, selected_count)
            raw_features = calculate_sensor_time_domain_features(analysis_sensor, start, end)
            maximum_supported_frequency = min(
                diagnose_sampling(raw_sensor).nominal_rate_hz,
                diagnose_sampling(analysis_sensor).nominal_rate_hz,
            ) / 2.0
            raw_spectral = calculate_spectral_analysis(
                analysis_sensor,
                start,
                end,
                window=window,
                nperseg=effective_nperseg,
                noverlap=None,
                bands_hz=custom_bands,
                maximum_frequency_hz=maximum_supported_frequency,
            )
            for curve, name in zip(self.spectrum_curves, "xyz", strict=True):
                curve.setData(
                    raw_spectral.welch[name].frequencies_hz,
                    raw_spectral.welch[name].power_per_hz,
                )
            self._set_spectrogram(
                self.spectrogram_item,
                raw_spectral.stft["x"],
                raw_spectral.sample_rate_hz,
                raw_spectral.nperseg,
            )

            filter_kind = self.filter_selector.currentData()
            filter_parameters: dict[str, object] | None = None
            filtered_features = None
            filtered_spectral = None
            filtered = None
            if filter_kind:
                cutoff_values = [
                    float(value)
                    for value in self.cutoff_input.text().replace(",", " ").split()
                ]
                expected = 2 if filter_kind == "bandpass" else 1
                if len(cutoff_values) != expected:
                    raise ValueError(
                        f"{filter_kind} requires {expected} cutoff value(s); separate band limits with a comma"
                    )
                cutoff = tuple(cutoff_values) if filter_kind == "bandpass" else cutoff_values[0]
                sample_rate = diagnose_sampling(analysis_sensor).nominal_rate_hz
                filtered = apply_filter(
                    analysis_sensor,
                    FilterConfig(filter_kind, sample_rate, cutoff),
                ).sensor
                filtered_features = calculate_sensor_time_domain_features(filtered, start, end)
                filtered_spectral = calculate_spectral_analysis(
                    filtered,
                    start,
                    end,
                    window=window,
                    nperseg=effective_nperseg,
                    bands_hz=custom_bands,
                    maximum_frequency_hz=maximum_supported_frequency,
                )
                for curve, name in zip(self.filtered_spectrum_curves, "xyz", strict=True):
                    curve.setData(
                        filtered_spectral.welch[name].frequencies_hz,
                        filtered_spectral.welch[name].power_per_hz,
                    )
                self._set_spectrogram(
                    self.filtered_spectrogram_item,
                    filtered_spectral.stft["x"],
                    filtered_spectral.sample_rate_hz,
                    filtered_spectral.nperseg,
                )
                self.spectral_tabs.setTabVisible(self._filtered_stft_tab_index, True)
                filter_parameters = {
                    "kind": filter_kind,
                    "cutoff_hz": cutoff,
                    "order": 4,
                    "phase": "causal; single-pass; phase-distorting",
                }
                for curve, name in zip(self.filtered_curves, "xyz", strict=True):
                    curve.setData(filtered.timestamps_s, getattr(filtered, name), connect="finite")

            event_payload: dict[str, object] | None = None
            event_rows: list[dict[str, object]] = []
            if self.detect_events_checkbox.isChecked():
                event_sensor = filtered if filtered is not None else analysis_sensor
                detection = detect_vibration_events(
                    event_sensor,
                    EventDetectionConfig(
                        baseline_duration_s=self.event_baseline_input.value(),
                        threshold_sigma=self.event_sigma_input.value(),
                        minimum_trigger_threshold=self.event_threshold_input.value(),
                        release_ratio=self.event_release_ratio_input.value(),
                        release_duration_s=self.event_release_duration_input.value(),
                        minimum_event_duration_s=self.event_minimum_duration_input.value(),
                        baseline_update_rate=self.event_baseline_update_input.value(),
                        rms_window_s=self.event_rms_window_input.value(),
                    ),
                    start_s=start,
                    end_s=end,
                    intensity_bins=parse_intensity_bins(self.event_intensity_bins_input.text()),
                )
                event_rows = to_json_data(detection.events)
                for item in event_rows:
                    item["detection"] = {"detected": True, "method": detection.algorithm_version}
                    item["dynamic_intensity"] = {
                        "peak_value": item["peak_dynamic_magnitude"],
                        "unit": event_sensor.unit,
                        "grade": item["grade"],
                        "grade_range": item["grade_range"],
                        "grade_uncertainty": item["grade_uncertainty"],
                    }
                    item["waveform_type"] = {
                        "label": item["waveform_type"],
                        "confidence": None,
                        "status": item["waveform_type_status"],
                        "rule": item["waveform_type_rule"],
                    }
                    item["behavior_inference"] = {
                        "label": item["behavior_inference"],
                        "confidence": None,
                        "status": "not_inferred",
                    }
                    item["raw_waveform"] = to_json_data(
                        sensor_waveform(
                            raw_sensor, item["start_time_s"], item["end_time_s"], component="raw"
                        )
                    )
                event_payload = {
                    **to_json_data(detection),
                    "events": event_rows,
                    "source": self.recording.source,
                    "source_fingerprint": recording_fingerprint(self.recording),
                    "recording_kind": self.recording.source_kind,
                    "source_provenance": recording_provenance_data(self.recording),
                    "sensor": sensor_name,
                    "analysis_component": (
                        f"filtered_{analysis_component}" if filtered is not None else analysis_component
                    ),
                    "thresholds_calibrated_for_hardware": False,
                    "intensity_bins": [
                        {"label": label, "lower": lower, "upper": upper, "unit": event_sensor.unit}
                        for label, lower, upper in parse_intensity_bins(
                            self.event_intensity_bins_input.text()
                        )
                    ],
                }

            report: dict[str, object] = {
                "source": self.recording.source,
                "source_provenance": recording_provenance_data(self.recording),
                "sensor": sensor_name,
                "parameters": {
                    "requested_start_s": float(requested_start),
                    "requested_end_s": float(requested_end),
                    "effective_start_s": start,
                    "effective_end_s": end,
                    "component": analysis_component,
                    "calibration": calibration_bundle_data(bundle),
                    "calibration_source": bundle.source if bundle is not None else None,
                    "calibration_reference": calibration_reference,
                    "temperature_c": temperature_c,
                    "temperature_series": (
                        {
                            "source": temperature_series.source,
                            "sha256": temperature_series.sha256,
                            "sample_count": int(temperature_series.timestamps_s.size),
                            "time_range_s": [
                                float(temperature_series.timestamps_s[0]),
                                float(temperature_series.timestamps_s[-1]),
                            ],
                            "alignment": "linear interpolation at selected sensor timestamps; no extrapolation",
                            "applied_to": [sensor_name],
                        }
                        if temperature_series is not None
                        else None
                    ),
                    "static_acceleration_reference": (
                        bundle.static_acceleration_reference.tolist()
                        if bundle is not None and bundle.static_acceleration_reference is not None
                        else None
                    ),
                    "source_sampling": {
                        "rate_hz": diagnose_sampling(raw_sensor).nominal_rate_hz,
                        "nyquist_hz": diagnose_sampling(raw_sensor).nominal_rate_hz / 2.0,
                    },
                    "window": window,
                    "bands_hz": custom_bands,
                    "maximum_supported_frequency_hz": maximum_supported_frequency,
                    "nperseg": int(effective_nperseg),
                    "noverlap": int(effective_nperseg // 2),
                    "resampling": resampling_info,
                    "filter": filter_parameters,
                },
                "analysis": {
                    "time_domain": raw_features,
                    "spectral": raw_spectral,
                },
                "events": event_payload,
                "filtered": (
                    {"time_domain": filtered_features, "spectral": filtered_spectral}
                    if filter_kind
                    else None
                ),
                "waveforms": {
                    "raw": sensor_waveform(
                        raw_sensor,
                        requested_start,
                        requested_end,
                        component="raw",
                    ),
                    "analysis": sensor_waveform(
                        analysis_sensor,
                        start,
                        end,
                        component=analysis_component,
                    ),
                    "filtered": (
                        sensor_waveform(
                            filtered,
                            start,
                            end,
                            component=f"filtered_{analysis_component}",
                        )
                        if filtered is not None
                        else None
                    ),
                },
                "raw_statistics": to_json_data(
                    calculate_statistics(raw_sensor, requested_start, requested_end)
                ),
                "report_metadata": report_metadata(),
            }
            self._last_analysis_report = report
            self._populate_events(event_rows)
            self.export_report_button.setEnabled(True)
            self.status_label.setText(
                f"Analysis complete: {analysis_sensor.sample_count} samples at "
                f"{diagnose_sampling(analysis_sensor).nominal_rate_hz:.6g} Hz"
            )
            lines = [
                f"{name.upper()} · Peak {raw_features.channels[name].peak:.6g} "
                f"{analysis_sensor.unit} · RMS {raw_features.channels[name].rms:.6g} "
                f"{analysis_sensor.unit} · Jerk RMS {raw_features.channels[name].jerk_rms:.6g} "
                f"{raw_features.channels[name].jerk_unit} · Crest {raw_features.channels[name].crest_factor} · "
                f"Dominant {raw_spectral.fft[name].dominant_frequency_hz} Hz"
                for name in "xyz"
            ]
            if filtered_features is not None and filtered_spectral is not None:
                lines.extend(
                    f"{name.upper()} filtered · Peak {filtered_features.channels[name].peak:.6g} "
                    f"{analysis_sensor.unit} · Dominant {filtered_spectral.fft[name].dominant_frequency_hz} Hz"
                    for name in "xyz"
                )
            if event_rows:
                lines.append(
                    f"{len(event_rows)} event(s) · waveform labels are experimental rules · "
                    "intensity grades require calibrated bins · behavior inference remains unknown"
                )
            elif self.detect_events_checkbox.isChecked():
                lines.append("No events detected in the selected interval")
            self.analysis_results.setPlainText("\n".join(lines))
        except (ValueError, OSError) as exc:
            self._invalidate_analysis()
            self.status_label.setText(f"Analysis failed: {exc}")

    def _load_calibration_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Load calibration JSON", "", "JSON files (*.json);;All files (*)"
        )
        if not path:
            return
        try:
            self.calibration_bundle = load_calibration_bundle(path)
            self.calibration_label.setText(Path(path).name)
            self._invalidate_analysis()
            self.status_label.setText(f"Loaded explicit calibration from {path}")
        except (OSError, TypeError, ValueError) as exc:
            QMessageBox.critical(self, "Unable to load calibration", str(exc))

    def _load_temperature_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Load temperature series CSV", "", "CSV files (*.csv);;All files (*)"
        )
        if not path:
            return
        try:
            series = load_temperature_csv(path)
            self.temperature_series = series
            self.temperature_label.setText(Path(path).name)
            self.temperature_input.clear()
            self._invalidate_analysis()
            self.status_label.setText(f"Loaded explicit temperature series from {path}")
        except (OSError, TypeError, ValueError) as exc:
            QMessageBox.critical(self, "Unable to load temperature series", str(exc))

    def _export_report_dialog(self) -> None:
        if self._last_analysis_report is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export analysis report", "analysis.json", "JSON files (*.json)"
        )
        if not path:
            return
        destination = Path(path)
        if destination.suffix.lower() != ".json":
            destination = destination.with_suffix(".json")
        if (
            self.calibration_bundle is not None
            and paths_refer_to_same_file(destination, self.calibration_bundle.source)
        ):
            QMessageBox.critical(
                self,
                "Unable to export analysis report",
                "The report path must not overwrite the loaded calibration file.",
            )
            return
        if (
            self.temperature_series is not None
            and paths_refer_to_same_file(destination, self.temperature_series.source)
        ):
            QMessageBox.critical(
                self,
                "Unable to export analysis report",
                "The report path must not overwrite the loaded temperature series.",
            )
            return
        try:
            write_json_report(destination, self._last_analysis_report)
            self.status_label.setText(f"Saved analysis report to {destination}")
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Unable to export analysis report", str(exc))

    def _export_diagnostic_dialog(self) -> None:
        if self.recording is None:
            return
        path, selected_filter = QFileDialog.getSaveFileName(
            self, "Export diagnostics", "diagnostic.txt",
            "Text (*.txt);;Markdown (*.md);;JSON (*.json)",
        )
        if not path:
            return
        destination = Path(path)
        output_format = "json" if selected_filter.startswith("JSON") else (
            "markdown" if selected_filter.startswith("Markdown") else "text"
        )
        suffix = {"json": ".json", "markdown": ".md", "text": ".txt"}[output_format]
        if destination.suffix.lower() != suffix:
            destination = destination.with_suffix(suffix)
        try:
            analysis_sensor = self._sensor()
            selection = sorted(self.range_regions[0].getRegion())
            workflow_parameters = {
                "gui_sensor": self.sensor_selector.currentData(),
                "selection_start_s": max(float(analysis_sensor.timestamps_s[0]), selection[0]),
                "selection_end_s": min(float(analysis_sensor.timestamps_s[-1]), selection[1]),
                "filter": self.filter_selector.currentText(),
                "filter_cutoff_hz": self.cutoff_input.text(),
                "resample_rate_hz": self.resample_rate_input.text(),
                "spectral_window": self.window_selector.currentText(),
                "spectral_segment_length": self.segment_length.value(),
                "event_detection_enabled_in_gui": self.detect_events_checkbox.isChecked(),
                "event_results_scope": "full_recording_diagnostic",
                "event_configuration_source": (
                    "visible GUI controls; diagnostic summary runs independently of the GUI event toggle"
                ),
            }
            event_configuration = EventDetectionConfig(
                baseline_duration_s=self.event_baseline_input.value(),
                threshold_sigma=self.event_sigma_input.value(),
                minimum_trigger_threshold=self.event_threshold_input.value(),
                release_ratio=self.event_release_ratio_input.value(),
                release_duration_s=self.event_release_duration_input.value(),
                minimum_event_duration_s=self.event_minimum_duration_input.value(),
                baseline_update_rate=self.event_baseline_update_input.value(),
                rms_window_s=self.event_rms_window_input.value(),
            )
            self.export_diagnostic_button.setEnabled(False)
            self._diagnostic_thread = _DiagnosticExportThread(
                self.recording,
                self.recording_path,
                destination,
                output_format,
                workflow_parameters,
                event_configuration,
                self,
            )
            self._diagnostic_thread.completed.connect(self._diagnostic_exported)
            self._diagnostic_thread.failed.connect(self._diagnostic_export_failed)
            self._diagnostic_thread.finished.connect(self._diagnostic_thread_finished)
            self._diagnostic_thread.start()
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Unable to export diagnostics", str(exc))

    def _diagnostic_exported(self, path: str) -> None:
        self.export_diagnostic_button.setEnabled(self.recording is not None)
        self.status_label.setText(f"Saved diagnostics to {path}")

    def _diagnostic_export_failed(self, message: str) -> None:
        self.export_diagnostic_button.setEnabled(self.recording is not None)
        self.status_label.setText(f"Diagnostic export failed: {message}")
        QMessageBox.critical(self, "Unable to export diagnostics", message)

    def _diagnostic_thread_finished(self) -> None:
        thread = self._diagnostic_thread
        if thread is not None:
            thread.wait()
            thread.deleteLater()
            self._diagnostic_thread = None

    def _load_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Load IMU recording", "", "Recordings (*.csv *.json);;All files (*)"
        )
        if path:
            try:
                self.set_recording(load_recording(path))
                self.recording_path = Path(path)
            except (CsvFormatError, OSError, ValueError) as exc:
                QMessageBox.critical(self, "Unable to load recording", str(exc))

    def _generate(self) -> None:
        try:
            recording = simulate_recording(
                seed=int(self.seed_selector.currentText()),
                duration_s=self.duration_input.value(),
                acceleration_rate_hz=self.acc_rate_input.value(),
                angular_rate_hz=self.gyro_rate_input.value(),
                scenario=Scenario(self.scenario_selector.currentData()),
                acceleration_noise_std=self.acc_noise_input.value(),
                gyro_noise_std=self.gyro_noise_input.value(),
                event_amplitude=self.event_amplitude_input.value(),
                event_count=self.event_count_input.value(),
                frequency_hz=self.frequency_input.value(),
            )
            self.set_recording(recording)
        except (ValueError, RuntimeError) as exc:
            QMessageBox.critical(self, "Unable to generate recording", str(exc))

    def _save_dialog(self) -> None:
        if self.recording is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save IMU recording", "recording.csv", "Recordings (*.csv *.json)"
        )
        if path:
            destination = Path(path)
            if destination.suffix.lower() not in {".csv", ".json"}:
                destination = destination.with_suffix(".csv")
            if (
                self.calibration_bundle is not None
                and paths_refer_to_same_file(destination, self.calibration_bundle.source)
            ):
                QMessageBox.critical(
                    self,
                    "Unable to save recording",
                    "The recording path must not overwrite the loaded calibration file.",
                )
                return
            if (
                self.temperature_series is not None
                and paths_refer_to_same_file(destination, self.temperature_series.source)
            ):
                QMessageBox.critical(
                    self,
                    "Unable to save recording",
                    "The recording path must not overwrite the loaded temperature series.",
                )
                return
            try:
                save_recording(destination, self.recording)
                self.recording_path = destination
                self.status_label.setText(f"Saved raw recording to {destination}")
            except (CsvFormatError, OSError, ValueError) as exc:
                QMessageBox.critical(self, "Unable to save recording", str(exc))

    def _start_live_capture(self) -> None:
        if self._capture_thread is not None and self._capture_thread.isRunning():
            return
        host, accepted = QInputDialog.getText(self, "TCP capture", "Host", text="127.0.0.1")
        if not accepted or not host.strip():
            return
        port, accepted = QInputDialog.getInt(self, "TCP capture", "Port", value=9100, min=1, max=65535)
        if not accepted:
            return
        duration, accepted = QInputDialog.getDouble(
            self, "TCP capture", "Duration (seconds)", value=30.0, min=0.1, max=86400.0, decimals=1
        )
        if not accepted:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save live capture", "live-capture.csv", "CSV files (*.csv)"
        )
        if not path:
            return
        destination = Path(path)
        if destination.suffix.lower() != ".csv":
            destination = destination.with_suffix(".csv")
        if destination.exists():
            QMessageBox.critical(self, "Unable to start capture", "The selected output already exists.")
            return
        if self._capture_thread is not None:
            self._capture_thread.deleteLater()
        self._live_series = {
            "acceleration": [([], []), ([], []), ([], [])],
            "angular_velocity": [([], []), ([], []), ([], [])],
        }
        event_capture = None
        if self.live_event_checkbox.isChecked():
            event_capture = (
                self.live_event_sensor_selector.currentData(),
                self.live_event_threshold_input.value(),
                self.live_event_pre_input.value(),
                self.live_event_post_input.value(),
            )
        self._capture_thread = _LiveCaptureThread(
            host.strip(), port, destination, duration, event_capture=event_capture
        )
        self._capture_thread.batch_received.connect(self._update_live_capture)
        self._capture_thread.capture_finished.connect(self._live_capture_finished)
        self._capture_thread.capture_failed.connect(self._live_capture_failed)
        self._set_live_capture_active(True)
        self.status_label.setText(f"Connecting to {host.strip()}:{port}; live data is not yet verified as measured.")
        self._capture_thread.start()

    def _stop_live_capture(self) -> None:
        if self._capture_thread is not None and self._capture_thread.isRunning():
            self._capture_thread.stop_event.set()
            self.stop_capture_button.setEnabled(False)
            self.status_label.setText("Stopping capture after the current provider read…")

    def _start_collector_capture(self) -> None:
        if self._capture_thread is not None and self._capture_thread.isRunning():
            return
        host, accepted = QInputDialog.getText(
            self, "Collector receiver", "Bind host (unauthenticated v1; use a trusted LAN)", text="0.0.0.0"
        )
        if not accepted or not host.strip():
            return
        port, accepted = QInputDialog.getInt(
            self, "Collector receiver", "TCP port", value=9101, min=1, max=65535
        )
        if not accepted:
            return
        duration, accepted = QInputDialog.getDouble(
            self, "Collector receiver", "Duration (seconds)", value=30.0, min=0.1, max=86400.0, decimals=1
        )
        if not accepted:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Collector capture", "collector-capture.csv", "CSV files (*.csv)"
        )
        if not path:
            return
        destination = Path(path)
        if destination.suffix.lower() != ".csv":
            destination = destination.with_suffix(".csv")
        if destination.exists():
            QMessageBox.critical(self, "Unable to start capture", "The selected output already exists.")
            return
        if self._capture_thread is not None:
            self._capture_thread.deleteLater()
        self._live_series = {
            "acceleration": [([], []), ([], []), ([], [])],
            "angular_velocity": [([], []), ([], []), ([], [])],
        }
        event_capture = None
        if self.live_event_checkbox.isChecked():
            event_capture = (
                self.live_event_sensor_selector.currentData(),
                self.live_event_threshold_input.value(),
                self.live_event_pre_input.value(),
                self.live_event_post_input.value(),
            )
        self._capture_thread = _LiveCaptureThread(
            host.strip(), port, destination, duration,
            event_capture=event_capture, collector_listener=True,
        )
        self._capture_thread.batch_received.connect(self._update_live_capture)
        self._capture_thread.capture_finished.connect(self._live_capture_finished)
        self._capture_thread.capture_failed.connect(self._live_capture_failed)
        self._set_live_capture_active(True)
        self.status_label.setText(
            f"Listening on {host.strip()}:{port} for an unauthenticated Collector v1 peer; use a trusted LAN."
        )
        self._capture_thread.start()

    def _set_live_event_controls_enabled(self, enabled: bool) -> None:
        for widget in self.live_event_controls:
            widget.setEnabled(enabled)

    def _set_live_capture_active(self, active: bool) -> None:
        self.live_capture_button.setEnabled(not active)
        self.collector_capture_button.setEnabled(not active)
        self.stop_capture_button.setEnabled(active)
        self.live_event_checkbox.setEnabled(not active)
        self._set_live_event_controls_enabled(
            not active and self.live_event_checkbox.isChecked()
        )

    def _update_live_capture(self, batch) -> None:
        sensor_name = self.sensor_selector.currentData()
        sensor = batch.acceleration if sensor_name == "acceleration" else batch.angular_velocity
        if sensor is None:
            return
        series = self._live_series[sensor_name]
        last_time = float(sensor.timestamps_s[-1])
        for axis_index, values in enumerate((sensor.x, sensor.y, sensor.z)):
            times, amplitudes = series[axis_index]
            times.extend(float(value) for value in sensor.timestamps_s)
            amplitudes.extend(float(value) for value in values)
            cutoff = last_time - 10.0
            first = next((index for index, value in enumerate(times) if value >= cutoff), len(times))
            if first:
                del times[:first]
                del amplitudes[:first]
            self.curves[axis_index].setData(times, amplitudes)
            self.plots[axis_index].setLabel("left", "XYZ"[axis_index], units=sensor.unit)
            self.plots[axis_index].setLabel("bottom", "Sensor time", units="s")
            if times:
                self.plots[axis_index].setXRange(max(times[0], last_time - 10.0), last_time, padding=0.02)
            display_plot = self.sensor_display_plots[sensor_name]
            self.sensor_display_curves[sensor_name][axis_index].setData(times, amplitudes)
            display_plot.setLabel("left", "Acceleration" if sensor_name == "acceleration"
                                  else "Angular velocity", units=sensor.unit)
            display_plot.setLabel("bottom", "Sensor time", units="s")
            if times:
                display_plot.setXRange(max(times[0], last_time - 10.0), last_time, padding=0.02)
            self.sensor_value_labels[sensor_name][axis_index].setText(
                f"{float(values[-1]):.4g} {sensor.unit}"
            )
        self.source_label.setText(f"Live {sensor_name} · {sensor.unit} · source classification unspecified")

    def _live_capture_finished(self, path: str, event_paths: tuple[str, ...] | None) -> None:
        self._set_live_capture_active(False)
        try:
            self.set_recording(load_recording(path))
            self.recording_path = Path(path)
            if event_paths is None:
                event_summary = "; event windows were disabled"
            elif event_paths:
                event_summary = f"; {len(event_paths)} event window(s): {', '.join(event_paths)}"
            else:
                event_summary = "; no event windows triggered"
            self.status_label.setText(f"Live capture saved: {path}{event_summary}")
        except (CsvFormatError, OSError, ValueError) as exc:
            self.status_label.setText(f"Capture saved but could not be loaded: {exc}")
        if self._capture_thread is not None:
            self._capture_thread.deleteLater()
            self._capture_thread = None

    def _live_capture_failed(self, message: str) -> None:
        self._set_live_capture_active(False)
        self.status_label.setText(f"Live capture failed: {message}")
        if self._capture_thread is not None:
            self._capture_thread.deleteLater()
            self._capture_thread = None

    def closeEvent(self, event) -> None:
        if self._diagnostic_thread is not None and self._diagnostic_thread.isRunning():
            event.ignore()
            self.status_label.setText(
                "Diagnostic export is still running; wait for it to finish before closing."
            )
            return
        if self._capture_thread is not None and self._capture_thread.isRunning():
            self._capture_thread.stop_event.set()
            if not self._capture_thread.wait(1500):
                event.ignore()
                self.status_label.setText("Waiting for the current TCP read to finish before closing.")
                return
        if not self.dataset_panel.request_close():
            event.ignore()
            return
        super().closeEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_responsive_layout()


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    apply_industrial_theme(app)
    window = MainWindow()
    window.show()
    return app.exec()
