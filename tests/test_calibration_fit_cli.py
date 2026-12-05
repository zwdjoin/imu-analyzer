import json

import numpy as np
import pytest

from imu_analyzer.calibration import calibrate_sensor, load_calibration_bundle
from imu_analyzer.cli import run
from imu_analyzer.csv_io import save_csv
from imu_analyzer.models import ImuRecording, SensorAxis


def test_cli_fits_multi_pose_calibration_to_loadable_bundle(tmp_path, capsys):
    expected = 9.80665 * np.vstack((np.eye(3), -np.eye(3)))
    transform = np.array([[1.03, 0.02, 0.0], [-0.01, 0.97, 0.01], [0.0, -0.02, 1.01]])
    bias = np.array([0.2, -0.1, 0.35])
    measured = expected @ np.linalg.inv(transform.T) + bias
    pose_path = tmp_path / "poses.json"
    calibration_path = tmp_path / "calibration.json"
    pose_path.write_text(
        json.dumps(
            {
                "sensor": "acceleration",
                "input_unit": "counts",
                "unit": "m/s^2",
                "reference": "six-face 1g reference set",
                "measured_means": measured.tolist(),
                "expected_vectors": expected.tolist(),
            }
        ),
        encoding="utf-8",
    )

    status = run(["fit-calibration", str(pose_path), str(calibration_path)])
    output = capsys.readouterr()

    assert status == 0
    result = json.loads(output.out)
    assert result["fit_diagnostics"]["pose_count"] == 6
    assert result["fit_diagnostics"]["residual_rms"] == pytest.approx(0, abs=1e-12)
    bundle = load_calibration_bundle(calibration_path)
    assert bundle.fit_diagnostics["method"] == "affine_least_squares_known_pose_vectors_v1"
    assert bundle.acceleration.input_unit == "counts"
    assert bundle.acceleration.output_unit == "m/s^2"
    np.testing.assert_allclose(bundle.acceleration.bias, bias, atol=1e-12)
    np.testing.assert_allclose(bundle.acceleration.transform, transform, atol=1e-12)

    sensor = SensorAxis(
        [0, 0.1], measured[:2, 0], measured[:2, 1], measured[:2, 2], "counts"
    )
    calibrated = calibrate_sensor(sensor, bundle.acceleration)
    assert calibrated.unit == "m/s^2"
    np.testing.assert_allclose(
        np.column_stack((calibrated.x, calibrated.y, calibrated.z)), expected[:2], atol=1e-12
    )


def test_cli_fit_calibration_rejects_coplanar_poses_and_input_overwrite(tmp_path, capsys):
    pose_path = tmp_path / "bad-poses.json"
    pose_path.write_text(
        json.dumps(
            {
                "sensor": "acceleration",
                "input_unit": "counts",
                "unit": "m/s^2",
                "reference": "bad set",
                "measured_means": [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]],
                "expected_vectors": [[0, 0, 1], [1, 0, 0], [0, 1, 0], [1, 1, 0]],
            }
        ),
        encoding="utf-8",
    )
    original = pose_path.read_bytes()

    status = run(["fit-calibration", str(pose_path), str(pose_path)])
    output = capsys.readouterr()
    assert status == 2
    assert "must not overwrite" in output.err
    assert pose_path.read_bytes() == original

    status = run(["fit-calibration", str(pose_path), str(tmp_path / "should-not-exist.json")])
    output = capsys.readouterr()
    assert status == 2
    assert "non-coplanar" in output.err


@pytest.mark.parametrize(
    "change,message",
    [
        (lambda value: value["fit_diagnostics"].update(residual_rms=1), "residual_rms disagrees"),
        (lambda value: value["fit_diagnostics"].update(sensor="angular_velocity"), "does not have a matching"),
        (lambda value: value["fit_diagnostics"].update(reference="other"), "reference disagrees"),
        (lambda value: value["fit_diagnostics"].update(input_unit="volts"), "input_unit disagrees"),
        (lambda value: value["fit_diagnostics"].update(unit="g"), "unit disagrees"),
    ],
)
def test_calibration_bundle_rejects_contradictory_fit_diagnostics(
    tmp_path, capsys, change, message
):
    from imu_analyzer.calibration import load_calibration_bundle

    expected = 9.80665 * np.vstack((np.eye(3), -np.eye(3)))
    measured = expected + [0.2, -0.1, 0.35]
    pose_path = tmp_path / "poses.json"
    calibration_path = tmp_path / "calibration.json"
    pose_path.write_text(
        json.dumps(
            {
                "sensor": "acceleration",
                "input_unit": "counts",
                "unit": "m/s^2",
                "reference": "six-face fixture",
                "measured_means": measured.tolist(),
                "expected_vectors": expected.tolist(),
            }
        ),
        encoding="utf-8",
    )
    assert run(["fit-calibration", str(pose_path), str(calibration_path)]) == 0
    capsys.readouterr()
    value = json.loads(calibration_path.read_text(encoding="utf-8"))
    change(value)
    calibration_path.write_text(json.dumps(value), encoding="utf-8")

    with pytest.raises(ValueError, match=message):
        load_calibration_bundle(calibration_path)


def test_cli_rejects_applying_fit_to_sensor_with_different_input_unit(tmp_path, capsys):
    expected = 9.80665 * np.vstack((np.eye(3), -np.eye(3)))
    measured = expected + [0.2, -0.1, 0.35]
    pose_path = tmp_path / "poses.json"
    calibration_path = tmp_path / "calibration.json"
    pose_path.write_text(
        json.dumps(
            {
                "sensor": "acceleration",
                "input_unit": "counts",
                "unit": "m/s^2",
                "reference": "six-face fixture",
                "measured_means": measured.tolist(),
                "expected_vectors": expected.tolist(),
            }
        ),
        encoding="utf-8",
    )
    assert run(["fit-calibration", str(pose_path), str(calibration_path)]) == 0
    capsys.readouterr()

    times = np.arange(4, dtype=float) / 10
    acceleration = SensorAxis(times, times, times, times, "g")
    angular_velocity = SensorAxis(times, times, times, times, "deg/s")
    recording_path = tmp_path / "recording.csv"
    save_csv(recording_path, ImuRecording(acceleration, angular_velocity, "fixture"))
    status = run(
        [
            "analyze",
            str(recording_path),
            "--features",
            "--calibration",
            str(calibration_path),
        ]
    )
    output = capsys.readouterr()

    assert status == 2
    assert "calibration expects counts input, sensor has g" in output.err
    assert output.out == ""
