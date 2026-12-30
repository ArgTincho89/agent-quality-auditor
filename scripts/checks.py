from pathlib import Path
import subprocess
import sys


PROJECT_ROOT = Path(__file__).resolve().parent.parent
CHECKS = (
    ("pytest", "-q"),
    ("compileall", "-q", "aqa_api", "aqa_core", "alembic", "tests", "scripts"),
)


def main() -> int:
    for module, *arguments in CHECKS:
        command = [sys.executable, "-m", module, *arguments]
        print(f"Running: {' '.join(command)}", flush=True)
        result = subprocess.run(command, cwd=PROJECT_ROOT, check=False)
        if result.returncode != 0:
            return result.returncode

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
