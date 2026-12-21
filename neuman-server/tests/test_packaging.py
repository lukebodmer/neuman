"""The packaged builds read the checkout directly; check those paths on every run."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_ubuntu_packaging_inputs_exist():
    script = ROOT / "deploy" / "ubuntu" / "check-inputs.py"
    result = subprocess.run(
        [sys.executable, str(script), str(ROOT)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_ubuntu_build_scripts_parse():
    for name in ("build.sh", "build-client.sh"):
        result = subprocess.run(
            ["bash", "-n", str(ROOT / "deploy" / "ubuntu" / name)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, f"{name}: {result.stderr}"
