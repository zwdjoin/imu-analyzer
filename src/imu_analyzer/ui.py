"""Desktop waveform viewer for importing or simulating M1 recordings."""
from __future__ import annotations

import sys
import time
from functools import partial
from pathlib import Path

import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSlider,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .analysis import calculate_statistics
from .csv_io import CsvFormatError, load_csv, save_csv
from .models import ImuRecording, SensorAxis
from .simulator import Scenario, simulate_recording


class MainWindow(QMainWindow):
    """Keep plotted data and interaction ranges tied to the source timestamps."""

    _MAX_SLIDER_VALUE = 2_147_483_647

    def __init__(self, recording: ImuRecording | None = None) -> None:
        super().__init__()
        self.setWindowTitle("IMU Analyzer")
        self.resize(1100, 720)
        self.recording: ImuRecording | None = None
        self._playhead_start_s = 0.0
        self._playhead_end_s = 0.0

        central = QWidget(self)
        layout = QVBoxLayout(central)
        controls = QHBoxLayout()
        self.sensor_selector = QComboBox()
        self.sensor_selector.addItem("Acceleration", "acceleration")
        self.sensor_selector.addItem("Angular velocity", "angular_velocity")
        self.scenario_selector = QComboBox()
        for scenario in Scenario:
            self.scenario_selector.addItem(scenario.value.replace("_", " ").title(), scenario.value)
        self.seed_label = QLabel("Seed")
        self.seed_selector = QComboBox()
        self.seed_selector.addItems(["0", "1", "42", "1234"])
        self.load_button = QPushButton("Load CSV")
        self.simulate_button = QPushButton("Generate sample")
        self.save_button = QPushButton("Save CSV")
        self.save_button.setEnabled(False)
        self.play_button = QPushButton("Play")
        self.play_button.setEnabled(False)
        self.pause_button = QPushButton("Pause")
        self.pause_button.setEnabled(False)
        self.playhead = QSlider(Qt.Orientation.Horizontal)
        self.playhead.setRange(0, 0)
        self.playhead.setEnabled(False)
        for widget in (self.sensor_selector, self.scenario_selector, self.seed_label, self.seed_selector,
                       self.load_button, self.simulate_button, self.save_button,
                       self.play_button, self.pause_button):
            controls.addWidget(widget)
        layout.addLayout(controls)
        layout.addWidget(self.playhead)

        splitter = QSplitter(Qt.Orientation.Vertical)
        self.plots: list[pg.PlotWidget] = []
        self.curves = []
        self.range_regions = []
        self._syncing_selection_regions = False
        self.playhead_lines = []
        for axis in "xyz":
            plot = pg.PlotWidget()
            plot.setLabel("left", axis.upper())
            plot.showGrid(x=True, y=True, alpha=0.25)
            plot.setMouseEnabled(x=True, y=True)
            plot.setDownsampling(auto=True, mode="peak")
            plot.setClipToView(True)
            curve = plot.plot(pen=pg.mkPen("#147d92", width=1.2))
            region = pg.LinearRegionItem(values=(0, 1), movable=True, brush=pg.mkBrush(55, 161, 174, 40))
            region.setZValue(10)
            plot.addItem(region)
            region.sigRegionChanged.connect(partial(self._selection_region_changed, region))
            playhead_line = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen("#dc6b35", width=1.5))
            playhead_line.setVisible(False)
            plot.addItem(playhead_line)
            self.plots.append(plot)
            self.curves.append(curve)
            self.range_regions.append(region)
            self.playhead_lines.append(playhead_line)
            splitter.addWidget(plot)
        layout.addWidget(splitter, stretch=1)

        self.source_label = QLabel("Load a CSV file or generate a simulated recording.")
        self.status_label = QLabel("")
        layout.addWidget(self.source_label)
        statistics = QFormLayout()
        self.x_statistic = QLabel("—")
        self.y_statistic = QLabel("—")
        self.z_statistic = QLabel("—")
        statistics.addRow("X · Peak / RMS", self.x_statistic)
        statistics.addRow("Y · Peak / RMS", self.y_statistic)
        statistics.addRow("Z · Peak / RMS", self.z_statistic)
        layout.addLayout(statistics)
        layout.addWidget(self.status_label)
        self.setCentralWidget(central)

        self.sensor_selector.currentIndexChanged.connect(self._refresh_view)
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
        self.save_button.clicked.connect(self._save_dialog)
        if recording is not None:
            self.set_recording(recording)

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
        self.save_button.setEnabled(True)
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
        self.source_label.setText(f"Source: {recording.source}")
        self._refresh_view()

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
        self._update_statistics()

    def _refresh_view(self) -> None:
        if self.recording is None:
            return
        sensor = self._sensor()
        self.setUpdatesEnabled(False)
        try:
            for plot, curve, region, channel in zip(
                self.plots, self.curves, self.range_regions, (sensor.x, sensor.y, sensor.z), strict=True
            ):
                curve.setData(sensor.timestamps_s, channel, connect="finite")
                plot.setLabel("left", units=sensor.unit)
                plot.setLabel("bottom", "Time", units="s")
                plot.setXRange(float(sensor.timestamps_s[0]), float(sensor.timestamps_s[-1]), padding=0.01)
                region.setBounds((float(sensor.timestamps_s[0]), float(sensor.timestamps_s[-1])))
                region.setRegion((float(sensor.timestamps_s[0]), float(sensor.timestamps_s[-1])))
            self.status_label.setText(
                f"{sensor.sample_count} samples · {sensor.duration_s:.6g} s · {sensor.unit} · Raw values"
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

    def _load_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Load IMU CSV", "", "CSV files (*.csv);;All files (*)")
        if path:
            try:
                self.set_recording(load_csv(path))
            except (CsvFormatError, OSError, ValueError) as exc:
                QMessageBox.critical(self, "Unable to load recording", str(exc))

    def _generate(self) -> None:
        try:
            recording = simulate_recording(
                seed=int(self.seed_selector.currentText()),
                duration_s=10.0,
                scenario=Scenario(self.scenario_selector.currentData()),
            )
            self.set_recording(recording)
        except (ValueError, RuntimeError) as exc:
            QMessageBox.critical(self, "Unable to generate recording", str(exc))

    def _save_dialog(self) -> None:
        if self.recording is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save IMU CSV", "recording.csv", "CSV files (*.csv)")
        if path:
            destination = Path(path)
            if destination.suffix.lower() != ".csv":
                destination = destination.with_suffix(".csv")
            try:
                save_csv(destination, self.recording)
                self.status_label.setText(f"Saved raw recording to {destination}")
            except (CsvFormatError, OSError, ValueError) as exc:
                QMessageBox.critical(self, "Unable to save recording", str(exc))


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()
