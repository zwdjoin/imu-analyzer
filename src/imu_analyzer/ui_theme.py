"""Industrial dark theme shared by the desktop application."""

from __future__ import annotations

import pyqtgraph as pg
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

AXIS_COLORS = {
    "x": "#4aa8ff",
    "y": "#39d17a",
    "z": "#ffa629",
}


def apply_industrial_theme(app: QApplication) -> None:
    """Apply the approved dark engineering palette without encoding device data."""
    pg.setConfigOption("background", "#0b1118")
    pg.setConfigOption("foreground", "#dce6f1")
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#111923"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#e6edf5"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#0b1118"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#151f2a"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#e6edf5"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#1a2633"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#e6edf5"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#1d6dc1"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#1a2633"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#f4f7fa"))
    app.setPalette(palette)
    app.setStyleSheet(
        """
        QWidget { color: #e6edf5; font-size: 10pt; }
        QMainWindow, QWidget#applicationRoot { background: #0b1118; }
        QFrame#navigationPanel, QFrame#inspectorPanel { background: #111923; }
        QFrame#navigationPanel { border-right: 1px solid #283543; }
        QFrame#inspectorPanel { border-left: 1px solid #283543; }
        QFrame#waveformSection { background: #101820; border: 1px solid #2d3b49; border-radius: 5px; }
        QLabel#applicationTitle { color: #f2f6fb; font-size: 15pt; font-weight: 650; }
        QLabel#sectionTitle { color: #f2f6fb; font-size: 11pt; font-weight: 600; }
        QLabel#mutedLabel { color: #9dadbd; }
        QLabel#axisValue_x { color: #4aa8ff; font-weight: 600; }
        QLabel#axisValue_y { color: #39d17a; font-weight: 600; }
        QLabel#axisValue_z { color: #ffa629; font-weight: 600; }
        QToolButton { background: #151f2a; border: 1px solid #2d3b49; border-radius: 4px;
            padding: 5px 8px; text-align: left; }
        QToolButton:hover { background: #1b2c3c; border-color: #3d9cff; }
        QPushButton, QToolButton, QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {
            background: #1a2633; border: 1px solid #354555; border-radius: 4px;
            padding: 5px 8px; selection-background-color: #1d6dc1;
        }
        QPushButton:hover, QToolButton:hover { background: #233447; border-color: #4b83b5; }
        QPushButton:pressed, QPushButton:checked, QToolButton:checked {
            background: #174a7c; border-color: #3d9cff;
        }
        QPushButton:disabled { color: #7c8997; background: #141c25; }
        QComboBox QAbstractItemView { background: #151f2a; selection-background-color: #1d6dc1; }
        QTabWidget::pane, QGroupBox, QTableWidget, QPlainTextEdit {
            border: 1px solid #2d3b49; border-radius: 4px; background: #101820;
        }
        QGroupBox { margin-top: 10px; padding-top: 8px; }
        QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #aebdcb; }
        QHeaderView::section { background: #1a2633; color: #dce6f1; border: 0; padding: 5px; }
        QTableWidget { gridline-color: #263340; alternate-background-color: #141e28; }
        QTabBar::tab { background: #151f2a; padding: 7px 12px; border: 1px solid #2d3b49; }
        QTabBar::tab:selected { background: #174a7c; border-bottom: 2px solid #3d9cff; }
        QToolBar { background: #111923; border-bottom: 1px solid #283543; spacing: 5px; padding: 4px; }
        QStatusBar { background: #111923; border-top: 1px solid #283543; color: #aebdcb; }
        QSplitter::handle { background: #273442; }
        QScrollArea { border: 0; background: transparent; }
        """
    )


def style_plot(plot: pg.PlotWidget) -> None:
    """Use the same engineering canvas and subdued grid across workspaces."""
    plot.setBackground("#0b1118")
    plot.getPlotItem().getViewBox().setBackgroundColor("#0b1118")
    plot.getPlotItem().getAxis("bottom").setPen("#718294")
    plot.getPlotItem().getAxis("left").setPen("#718294")
    plot.getPlotItem().getAxis("bottom").setTextPen("#c8d3de")
    plot.getPlotItem().getAxis("left").setTextPen("#c8d3de")
