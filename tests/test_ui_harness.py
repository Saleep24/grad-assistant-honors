"""Run the Node DOM harness over the chat page's inline script.

Covers the render path, XSS escaping, the staged loader, chip clicks,
Enter-to-send, streaming with in-place final render, the Stop button,
smart autoscroll, the message action row with copy, regenerate, and
feedback, the edit affordance, the markdown conversation export, and
all error paths. Skipped when node is absent.
"""

import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_ui_harness():
    harness = Path(__file__).parent / "ui" / "harness.mjs"
    proc = subprocess.run(
        ["node", str(harness)], capture_output=True, text=True, timeout=180
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "FAIL" not in proc.stdout, proc.stdout
