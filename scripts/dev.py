"""Start AQA locally in one command: migrate, build the web UI if needed, serve it, open the browser."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import time
import urllib.request
import webbrowser


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def build_web(force: bool) -> None:
    if not force and (WEB / "dist" / "index.html").exists():
        return
    npm = shutil.which("npm")
    if npm is None:
        raise SystemExit("npm is required to build the web UI (install Node.js 20+).")
    if not (WEB / "node_modules").exists():
        subprocess.run([npm, "install"], cwd=WEB, check=True)
    subprocess.run([npm, "run", "build"], cwd=WEB, check=True)


def wait_until_healthy(url: str, timeout_seconds: float = 20) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{url}health", timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.3)
    raise SystemExit(f"AQA did not answer on {url}health; is the port already in use?")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--build", action="store_true", help="rebuild the web UI even if web/dist exists")
    parser.add_argument("--reload", action="store_true", help="restart the API when Python files change")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser tab")
    args = parser.parse_args()

    env = dict(os.environ)
    # An ephemeral local key unless one is configured; it is never printed.
    env.setdefault("AQA_API_TOKEN", secrets.token_urlsafe(32))
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, check=True)
    build_web(args.build)

    url = f"http://127.0.0.1:{args.port}/"
    command = [sys.executable, "-m", "uvicorn", "aqa_api.main:app", "--host", "127.0.0.1", "--port", str(args.port)]
    if args.reload:
        command += ["--reload", "--reload-dir", "aqa_api", "--reload-dir", "aqa_core"]
    server = subprocess.Popen(command, cwd=ROOT, env=env)
    try:
        wait_until_healthy(url)
        if not args.no_browser:
            # The fragment never reaches the server; the UI moves the key into sessionStorage and drops it.
            webbrowser.open(f"{url}#key={env['AQA_API_TOKEN']}")
        print(f"AQA is running at {url} (Ctrl+C to stop).", flush=True)
        return server.wait()
    except KeyboardInterrupt:
        return 0
    finally:
        if server.poll() is None:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    raise SystemExit(main())
