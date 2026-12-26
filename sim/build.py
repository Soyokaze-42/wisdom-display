"""Make build/, a copy of the drive with the program compiled.

    ./.venv/bin/python build.py

Needs Adafruit's mpy-cross for the CircuitPython version on the board, saved as
sim/mpy-cross and made executable. Downloads are listed at
https://adafruit-circuit-python.s3.amazonaws.com/index.html?prefix=bin/mpy-cross/
The mpy-cross on PyPI is MicroPython's, and its files will not load.

Copy what is in build/ to the board, and delete any .py there that build/ has as
.mpy, because CircuitPython prefers the .py.
"""

import pathlib
import shutil
import subprocess
import sys

SIM = pathlib.Path(__file__).resolve().parent
PROJECT = SIM.parent
BUILD = PROJECT / "build"
COMPILER = SIM / "mpy-cross"
# CircuitPython looks for these by name and only as source.
AS_SOURCE = ("boot.py", "code.py", "safemode.py")


def main():
    """Build. Returns a process exit status."""
    if not COMPILER.exists():
        print(__doc__)
        return 1
    shutil.rmtree(BUILD, ignore_errors=True)
    BUILD.mkdir()
    for path in sorted(PROJECT.glob("*.py")):
        if path.name in AS_SOURCE:
            shutil.copy(path, BUILD)
            continue
        target = BUILD / (path.stem + ".mpy")
        subprocess.run([COMPILER, path, "-s", path.name, "-o", target], check=True)
        # The libraries came compiled for the board, so the format must match.
        if target.read_bytes()[:2] != (PROJECT / "lib/adafruit_ntp.mpy").read_bytes()[:2]:
            print("That mpy-cross is for another version of CircuitPython.")
            return 1
        print(f"{target.name}  {path.stat().st_size // 1024}K to {target.stat().st_size // 1024}K")
    for name in ("fonts", "lib"):
        shutil.copytree(PROJECT / name, BUILD / name,
                        ignore=shutil.ignore_patterns(".*"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
