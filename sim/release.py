"""Make the zip that people download, in out/.

    ./.venv/bin/python release.py v1.0.0

Compiles the program with build.py, so it needs sim/mpy-cross too. GitHub runs
this when a version tag is pushed: see .github/workflows/release.yml.
"""

import re
import shutil
import sys

import build

# code.py and boot.py go last: one starts the program, and the other takes the
# drive away from the computer at the next reset.
START = ("boot.py", "code.py")

INSTALL = """\
Wisdom Display {version}
https://github.com/Soyokaze-42/wisdom-display

For a Seeed XIAO ESP32-S3 on Seeed's EE04 e-paper board, with the 7.5 inch
800x480 panel. This is what comes in the TRMNL 7.5" DIY kit.


A NEW DISPLAY

1. Install CircuitPython 10.x. A drive called CIRCUITPY appears.
   https://circuitpython.org/board/seeed_xiao_esp32_s3_sense/
2. Copy what is inside "1-program" to the CIRCUITPY drive, not the folder itself.
3. Copy the settings.toml inside "2-settings-new-display-only" to it, replacing
   the one there. You do not need to edit it.
4. Copy the two files inside "3-start" to it.
5. Eject the drive and press Reset. The display explains itself, then shows a
   code to scan with your phone, to choose your Wi-Fi, time zone and cards.

The computer now sees the drive as read only, which is normal.


UPDATING A DISPLAY

1. Hold the two buttons farthest from Reset while pressing Reset, so that the
   computer can write to the drive.
2. Copy what is inside "1-program", replacing what is there. Skip "2-settings",
   which would erase your Wi-Fi and your sheet.
3. If the drive has any of these, delete them, or the old program will run:
   {stale}
4. Copy the two files inside "3-start", eject the drive and press Reset.


Using the display: https://github.com/Soyokaze-42/wisdom-display/blob/main/docs/using.md
"""


def main():
    """Build the zip. Returns a process exit status."""
    if len(sys.argv) != 2 or not re.fullmatch(r"v\d+\.\d+\.\d+", sys.argv[1]):
        print(__doc__)
        return 1
    version = sys.argv[1]
    if build.main():
        return 1

    name = "wisdom-display-" + version
    top = build.SIM / "out" / name
    shutil.rmtree(top, ignore_errors=True)
    program, settings, start = [
        top / part for part in ("1-program", "2-settings-new-display-only", "3-start")]
    shutil.copytree(build.BUILD, program)
    settings.mkdir()
    start.mkdir()
    for file in START:
        shutil.move(program / file, start / file)

    # With no network set, the board opens its setup page for a phone.
    text = (build.PROJECT / "settings.toml.example").read_text(encoding="utf-8")
    text, count = re.subn(r"(?m)^(?=CIRCUITPY_WIFI_)", "# ", text)
    if count != 2:
        print("settings.toml.example should set the Wi-Fi name and password.")
        return 1
    (settings / "settings.toml").write_text(text, encoding="utf-8")

    for file in ("LICENSE", "THIRD_PARTY.md"):
        shutil.copy(build.PROJECT / file, top)
    stale = ", ".join(path.stem + ".py" for path in sorted(program.glob("*.mpy")))
    (top / "INSTALL.txt").write_text(INSTALL.format(version=version, stale=stale),
                                     encoding="utf-8")
    print(shutil.make_archive(str(top), "zip", top.parent, name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
