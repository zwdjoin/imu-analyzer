from PySide6.QtCore import Qt


def test_industrial_shell_navigates_existing_workflows_and_adapts(qtbot):
    from imu_analyzer.ui import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    assert window.sensor_display_plots["acceleration"].getAxis("left").labelUnits == ""
    assert window.sensor_display_plots["angular_velocity"].getAxis("left").labelUnits == ""

    assert set(window._workspace_indices) == {
        "realtime",
        "history",
        "analysis",
        "dataset",
        "events",
    }
    assert "设备管理" not in [button.text() for button, *_ in window._navigation_buttons.values()]
    assert "系统设置" not in [button.text() for button, *_ in window._navigation_buttons.values()]

    qtbot.mouseClick(window._navigation_buttons["analysis"][0], Qt.MouseButton.LeftButton)
    assert window.workspace_stack.currentWidget().objectName() == "workspacePage_analysis"
    assert "信号分析" in window.statusBar().currentMessage()

    qtbot.mouseClick(window._navigation_buttons["dataset"][0], Qt.MouseButton.LeftButton)
    assert window.dataset_dock.isVisible()
    assert sum(button.isChecked() for button, *_ in window._navigation_buttons.values()) == 1
    qtbot.mouseClick(window._navigation_buttons["history"][0], Qt.MouseButton.LeftButton)
    assert not window.dataset_dock.isVisible()

    window.resize(1100, 720)
    qtbot.wait(20)
    assert not window.inspector_panel.isVisible()
    assert not window.navigation_heading.isVisible()
    assert all(button.text() == icon for button, icon, _label in window._navigation_buttons.values())
    window.resize(1279, 720)
    qtbot.wait(20)
    assert not window.inspector_panel.isVisible()
    window.resize(1366, 768)
    qtbot.wait(20)
    assert window.inspector_panel.isVisible()
    assert window.navigation_heading.isVisible()
    assert all(label in button.text() for button, _icon, label in window._navigation_buttons.values())


def test_dual_sensor_workspace_preserves_independent_timestamps(qtbot):
    import numpy as np

    from imu_analyzer.models import ImuRecording, SensorAxis
    from imu_analyzer.ui import MainWindow

    acc_times = np.arange(0.0, 1.0, 0.01)
    gyro_times = np.arange(0.02, 1.0, 0.02)
    acceleration = SensorAxis(
        acc_times, np.ones_like(acc_times), np.full_like(acc_times, 2),
        np.full_like(acc_times, 3), "g",
    )
    gyro = SensorAxis(
        gyro_times, np.full_like(gyro_times, 4), np.full_like(gyro_times, 5),
        np.full_like(gyro_times, 6), "deg/s",
    )
    window = MainWindow(ImuRecording(acceleration, gyro, "simulator:independent-clock"))
    qtbot.addWidget(window)

    np.testing.assert_array_equal(
        window.sensor_display_curves["acceleration"][0].getData()[0], acc_times
    )
    np.testing.assert_array_equal(
        window.sensor_display_curves["angular_velocity"][0].getData()[0], gyro_times
    )
    assert window.sensor_value_labels["acceleration"][0].text() == "X: 1 g"
    assert window.sensor_value_labels["angular_velocity"][0].text() == "X: 4 deg/s"
    assert window.sensor_display_regions["acceleration"].movable
    assert not window.sensor_display_regions["angular_velocity"].isVisible()
    assert window.sensor_display_plots["acceleration"].getAxis("left").labelText == "Acceleration"
    assert window.sensor_display_plots["angular_velocity"].getAxis("left").labelText == "Angular velocity"
    assert window.sensor_display_plots["acceleration"].getAxis("left").labelUnits == "g"
    assert window.sensor_display_plots["angular_velocity"].getAxis("left").labelUnits == "deg/s"
    assert window.sensor_display_playheads["acceleration"].isVisible()
    assert not window.sensor_display_playheads["angular_velocity"].isVisible()
    window._seek_playhead(window.playhead.maximum() // 2)
    assert window.sensor_display_playheads["angular_velocity"].isVisible()
    window._seek_playhead(window.playhead.maximum())
    assert not window.sensor_display_playheads["angular_velocity"].isVisible()

