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


def test_cli_fits_and_applies_explicit_temperature_bias_model(tmp_path, capsys):
    expected_one_temperature = 9.80665 * np.vstack((np.eye(3), -np.eye(3)))
    expected = np.vstack((expected_one_temperature, expected_one_temperature))
    temperatures = np.repeat([10.0, 30.0], 6)
    reference_temperature = 20.0
    bias = np.array([0.12, -0.2, 0.4])
    coefficient = np.array([0.003, -0.001, 0.002])
    measured = expected + bias + (temperatures - reference_temperature)[:, None] * coefficient
    pose_path = tmp_path / "thermal-poses.json"
    calibration_path = tmp_path / "thermal-calibration.json"
    pose_path.write_text(
        json.dumps(
            {
                "sensor": "acceleration",
                "input_unit": "counts",
                "unit": "m/s^2",
                "reference": "six-face temperatures at 10 and 30 C",
                "measured_means": measured.tolist(),
                "expected_vectors": expected.tolist(),
                "temperatures_c": temperatures.tolist(),
                "reference_temperature_c": reference_temperature,
            }
        ),
        encoding="utf-8",
    )

    assert run(["fit-calibration", str(pose_path), str(calibration_path)]) == 0
    capsys.readouterr()
    bundle = load_calibration_bundle(calibration_path)
    calibration = bundle.acceleration
    assert calibration.temperature_coefficient is not None
    np.testing.assert_allclose(calibration.temperature_coefficient, coefficient, atol=1e-12)
    assert bundle.fit_diagnostics["method"] == "affine_least_squares_known_pose_vectors_thermal_v1"
    assert bundle.fit_diagnostics["reference_temperature_c"] == reference_temperature

    sensor = SensorAxis([0, 0.1], measured[:2, 0], measured[:2, 1], measured[:2, 2], "counts")
    calibrated = calibrate_sensor(sensor, calibration, temperature_c=10.0)
    np.testing.assert_allclose(
        np.column_stack((calibrated.x, calibrated.y, calibrated.z)), expected[:2], atol=1e-12
    )
    with pytest.raises(ValueError, match="requires an explicit finite temperature"):
        calibrate_sensor(sensor, calibration)
    with pytest.raises(ValueError, match="finite"):
        calibrate_sensor(sensor, calibration, temperature_c=float("nan"))

    times = np.arange(6, dtype=float) / 10.0
    recording = ImuRecording(
        SensorAxis(times, *(expected[:6] + bias).T, "counts"),
        SensorAxis(times, np.zeros(6), np.zeros(6), np.zeros(6), "deg/s"),
        "thermal fixture",
    )
    recording_path = tmp_path / "thermal-recording.csv"
    save_csv(recording_path, recording)
    assert run(
        ["analyze", str(recording_path), "--features", "--calibration", str(calibration_path)]
    ) == 2
    assert "requires an explicit finite temperature_c" in capsys.readouterr().err

    assert run(
        [
            "analyze", str(recording_path), "--features", "--calibration", str(calibration_path),
            "--temperature-c", str(reference_temperature),
        ]
    ) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["analysis_parameters"]["temperature_c"] == reference_temperature
    np.testing.assert_allclose(
        np.column_stack(
            [output["waveforms"]["acceleration"]["analysis"]["channels"][axis] for axis in "xyz"]
        ),
        expected[:6],
        atol=1e-12,
    )

    bundle_data = json.loads(calibration_path.read_text(encoding="utf-8"))
    valid_bundle_data = json.loads(json.dumps(bundle_data))
    bundle_data["fit_diagnostics"]["temperature_coefficient"][0] += 0.1
    calibration_path.write_text(json.dumps(bundle_data), encoding="utf-8")
    with pytest.raises(ValueError, match="temperature_coefficient disagrees"):
        load_calibration_bundle(calibration_path)

    valid_bundle_data["fit_diagnostics"]["pose_count"] = 4
    valid_bundle_data["fit_diagnostics"]["residual_vectors"] = [[0, 0, 0]] * 4
    valid_bundle_data["fit_diagnostics"]["residual_rms"] = 0
    valid_bundle_data["fit_diagnostics"]["maximum_residual"] = 0
    calibration_path.write_text(json.dumps(valid_bundle_data), encoding="utf-8")
    with pytest.raises(ValueError, match="pose_count must be an integer of at least 5"):
        load_calibration_bundle(calibration_path)


def test_cli_aligns_temperature_csv_and_records_digest(tmp_path, capsys):
    times = np.arange(5, dtype=float) / 2
    sensor = SensorAxis(times, [1] * 5, [0] * 5, [0] * 5, "g")
    recording_path = tmp_path / "recording.csv"
    save_csv(recording_path, ImuRecording(sensor, sensor, "temperature fixture"))
    calibration_path = tmp_path / "calibration.json"
    calibration_path.write_text(
        json.dumps({
            "acceleration": {
                "bias": [0, 0, 0], "transform": np.eye(3).tolist(), "reference": "thermal acc",
                "temperature_coefficient": [0.1, 0, 0],
                "reference_temperature_c": 20,
            },
            "angular_velocity": {"bias": [0, 0, 0], "transform": np.eye(3).tolist(), "reference": "plain gyro"},
        }),
        encoding="utf-8",
    )
    temperature_path = tmp_path / "temperatures.csv"
    temperature_path.write_text(
        "time_s,temperature_c\n0,10\n0.75,20\n1.5,30\n2,40\n", encoding="utf-8"
    )
    report_path = tmp_path / "report.json"

    assert run([
        "analyze", str(recording_path), "--calibration", str(calibration_path),
        "--temperature-csv", str(temperature_path), "--report", str(report_path),
    ]) == 0
    report = json.loads(capsys.readouterr().out)
    assert json.loads(report_path.read_text(encoding="utf-8")) == report
    np.testing.assert_allclose(
        report["waveforms"]["acceleration"]["analysis"]["channels"]["x"],
        [2, 4 / 3, 2 / 3, 0, -1],
    )
    provenance = report["analysis_parameters"]["temperature_series"]
    assert provenance["sample_count"] == 4
    assert provenance["alignment"].startswith("linear interpolation")
    assert provenance["applied_to"] == ["acceleration"]
    assert len(provenance["sha256"]) == 64


def test_cli_temperature_csv_rejects_extrapolation_and_overwrite(tmp_path, capsys):
    from imu_analyzer.simulator import simulate_recording

    recording = simulate_recording(seed=1, duration_s=1, acceleration_rate_hz=10, angular_rate_hz=10)
    recording_path = tmp_path / "recording.csv"
    save_csv(recording_path, recording)
    calibration_path = tmp_path / "calibration.json"
    calibration_path.write_text(json.dumps({
        "acceleration": {
            "bias": [0, 0, 0], "transform": np.eye(3).tolist(), "reference": "thermal",
            "temperature_coefficient": [0.1, 0, 0], "reference_temperature_c": 20,
        }
    }), encoding="utf-8")
    temperature_path = tmp_path / "temperature.csv"
    temperature_path.write_text("time_s,temperature_c\n0.1,10\n0.9,20\n", encoding="utf-8")

    assert run([
        "analyze", str(recording_path), "--calibration", str(calibration_path),
        "--temperature-csv", str(temperature_path),
    ]) == 2
    assert "extrapolation is not allowed" in capsys.readouterr().err
    assert run([
        "analyze", str(recording_path), "--calibration", str(calibration_path),
        "--temperature-csv", str(temperature_path), "--report", str(temperature_path),
    ]) == 2
    assert "must not be overwritten" in capsys.readouterr().err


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
