"""Builds `Wingman Launcher.exe` into the repository folder.

Run with the venv's Python: `venv\Scripts\python.exe scripts\build_launcher.py`.
The exe contains launcher.py and its own small Python, nothing of Wingman
itself: it starts Wingman from the folder it lies in, so it has to stay there.
"""

import os
import sys
import tempfile

import PyInstaller.__main__

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> int:
    work = tempfile.mkdtemp(prefix="wingman-launcher-build-")
    # A launcher that is open cannot be overwritten, but Windows lets it be
    # renamed: move it aside, and clear it away on a later build.
    target = os.path.join(ROOT, "Wingman Launcher.exe")
    aside = os.path.join(ROOT, "Wingman Launcher.old.exe")
    for path, action in ((aside, os.remove), (target, lambda p: os.replace(p, aside))):
        try:
            if os.path.exists(path):
                action(path)
        except OSError:
            pass
    PyInstaller.__main__.run(
        [
            os.path.join(ROOT, "launcher.py"),
            "--name", "Wingman Launcher",
            "--onefile",
            "--noconsole",
            "--noconfirm",
            "--icon", os.path.join(ROOT, "assets", "wingman-ai.ico"),
            "--distpath", ROOT,
            "--workpath", work,
            "--specpath", work,
        ]  # fmt: skip
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
