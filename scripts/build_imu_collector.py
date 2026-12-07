#!/usr/bin/env python3
"""Build the pure-Python standalone zipapp using the current Python runtime."""

import argparse
import re
import shutil
import subprocess
import tempfile
import zipapp
from pathlib import Path


def _build_commit(root: Path, override: str | None = None) -> str:
    commit = override
    if commit is None:
        try:
            commit = subprocess.run(
                ["git", "rev-parse", "--verify", "HEAD"],
                cwd=root,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return "source-tree"
    if commit == "source-tree":
        return commit
    try:
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=all"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        # If Git cannot establish a clean tree, do not advertise a clean SHA.
        status = "unknown"
    if status.strip() and not commit.endswith("-dirty"):
        commit = f"{commit}-dirty"
    return commit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="dist/imu-collector.pyz")
    parser.add_argument(
        "--commit",
        help="build commit to embed (defaults to the current Git HEAD; use 'source-tree' outside Git)",
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    commit = _build_commit(root, args.commit)
    if commit != "source-tree" and not re.fullmatch(r"[0-9a-f]{7,40}(?:-dirty)?", commit):
        parser.error("--commit must be a lowercase Git SHA, optionally suffixed -dirty, or source-tree")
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
        (stage / "imu_collector" / "build_info.py").write_text(
            f'"""Build identity embedded into the standalone zipapp."""\n\n'
            f'BUILD_COMMIT = "{commit}"\n',
            encoding="utf-8",
        )
        zipapp.create_archive(
            str(stage), str(output), interpreter="/usr/bin/env python3.10", compressed=True
        )
    print(output)


if __name__ == "__main__":
    main()
