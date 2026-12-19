#!/usr/bin/env python3
"""Open the local manual indexing dashboard, starting its server if needed."""

import subprocess
import sys
import time
import urllib.error
import urllib.request

URL = "http://127.0.0.1:8765/manual-progress.html"
HEALTH = "http://127.0.0.1:8765/__ridgeline_local_launcher__/health"
LAUNCHER = "/home/vd/.local/share/ridgeline-launcher.py"


def server_ready():
    try:
        with urllib.request.urlopen(HEALTH, timeout=1) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError):
        return False


if not server_ready():
    subprocess.Popen(
        [sys.executable, LAUNCHER, "--server-only"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    for _ in range(20):
        if server_ready():
            break
        time.sleep(0.25)

subprocess.run([
    "chromium",
    f"--app={URL}",
    "--start-fullscreen",
    "--disable-session-crashed-bubble",
    "--no-first-run",
], check=False)
