#!/usr/bin/env python3
"""Build the pure-Python standalone zipapp using the current Python runtime."""

import argparse
import shutil
import tempfile
import zipapp
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="dist/imu-collector.pyz")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="imu-collector-build-") as temp_dir:
        stage = Path(temp_dir)
        shutil.copy2(root / "collector" / "__main__.py", stage / "__main__.py")
        shutil.copytree(
            root / "collector" / "imu_collector",
            stage / "imu_collector",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        shutil.copytree(
            root / "src" / "imu_wire",
            stage / "imu_wire",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        zipapp.create_archive(
            str(stage), str(output), interpreter="/usr/bin/env python3.10", compressed=True
        )
    print(output)


if __name__ == "__main__":
    main()
