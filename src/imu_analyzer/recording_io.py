"""File extension dispatch for supported raw recording formats."""

from pathlib import Path

from .csv_io import load_csv, save_csv
from .json_io import load_json_recording, save_json_recording
from .models import ImuRecording


def load_recording(path: str | Path) -> ImuRecording:
    suffix = Path(path).suffix.lower()
    if suffix == ".csv":
        return load_csv(path)
    if suffix == ".json":
        return load_json_recording(path)
    # Let the strict CSV parser return its detailed unsupported-layout message.
    return load_csv(path)


def save_recording(path: str | Path, recording: ImuRecording) -> None:
    suffix = Path(path).suffix.lower()
    if suffix == ".csv":
        save_csv(path, recording)
    elif suffix == ".json":
        save_json_recording(path, recording)
    else:
        raise ValueError(f"unsupported recording extension {suffix!r}; expected .csv or .json")
