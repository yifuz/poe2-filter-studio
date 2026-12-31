"""Run only the isolated environment's pip and PyInstaller."""
import os
from pathlib import Path
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parents[1]


def main():
    if os.name != "nt" or sys.version_info < (3, 11):
        raise SystemExit("Windows and Python 3.11+ required")
    env = ROOT / ".build-venv"
    python = env / "Scripts/python.exe"
    if not python.exists():
        venv.create(env, with_pip=True)
    for command in (
        ["pip", "install", "--disable-pip-version-check", "-r", "requirements.txt", "pyinstaller", "tzdata", "pywebview"],
        ["PyInstaller", "--clean", "--noconfirm", "PoE2FilterStudio.spec"],
    ):
        subprocess.run([str(python), "-I", "-m", *command], cwd=ROOT, check=True)
    print(ROOT / "dist/PoE2FilterStudio.exe")


if __name__ == "__main__":
    main()
