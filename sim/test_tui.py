"""Drive the settings console with scripted keystrokes.

The board spends its life asleep and is not writable from here, so this is the
only way to exercise the console before deploying. It swaps in a fake terminal
that replays a list of keys and records what was drawn.

    ./.venv/bin/python test_tui.py
"""

import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# settings_tui only imports supervisor inside SerialConsole, but the reload path
# reaches for it too.
sys.modules.setdefault("supervisor", types.ModuleType("supervisor"))
sys.modules["supervisor"].reload = lambda: None

import settings_tui

settings_tui.ERROR_PAUSE = 0

SCRATCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
os.makedirs(SCRATCH, exist_ok=True)
PATH = os.path.join(SCRATCH, "settings.toml")

ORIGINAL = '''CIRCUITPY_WIFI_SSID = "MadeUpNet"
CIRCUITPY_WIFI_PASSWORD = "not a !real 1"

# Hours from UTC in standard (winter) time. -6 is US Central.
TZ_OFFSET = -6
TZ_DST_RULE = "US"

# something this console does not manage
SOME_OTHER_KEY = "left alone"
'''

failures = []
checks = []


def check(name, got, want):
    """Record a failure unless got equals want."""
    checks.append(name)
    if got != want:
        failures.append("%s:\n    got  %r\n    want %r" % (name, got, want))


class FakeConsole:
    """A terminal that replays keys and remembers what was drawn.

    Running out of keys returns None, which is what the real console does on an
    idle timeout, so a script that simply stops models an abandoned session.

    Attributes:
        keys: The keystrokes left to replay.
        chunks: Everything written, in order.
    """

    def __init__(self, keys):
        self.keys = list(keys)
        self.chunks = []

    def write(self, text):
        self.chunks.append(text)

    def connected(self):
        return True

    def read_key(self, timeout=None):
        return self.keys.pop(0) if self.keys else None

    def screen(self):
        """Everything drawn so far, with the ANSI stripped out."""
        text = "".join(self.chunks)
        out = ""
        index = 0
        while index < len(text):  # strip ANSI so assertions read the words
            if text[index] == "\x1b" and index + 1 < len(text) and text[index + 1] == "[":
                index += 2
                while index < len(text) and not text[index].isalpha():
                    index += 1
                index += 1
                continue
            out += text[index]
            index += 1
        return out


def reset():
    """Put the scratch settings.toml back to its starting contents."""
    with open(PATH, "w") as handle:
        handle.write(ORIGINAL)


def settings_text():
    """The scratch settings.toml as written on disk."""
    with open(PATH) as handle:
        return handle.read()


ENTER = "\r"

# --- reading -----------------------------------------------------------------
reset()
values = settings_tui.read_settings(PATH)
check("reads ssid", values["CIRCUITPY_WIFI_SSID"], "MadeUpNet")
check("reads password with a space and a bang", values["CIRCUITPY_WIFI_PASSWORD"], "not a !real 1")
check("reads negative int", values["TZ_OFFSET"], -6)
check("reads choice", values["TZ_DST_RULE"], "US")
check("absent key falls back to default", values["SHEETS"],
      "Wisdom Passages:99, Secret Messages:1")
check("absent hours fall back", values["REFRESH_HOURS"], "6,12,17,21")

# --- editing an int, then saving ---------------------------------------------
reset()
console = FakeConsole(["down", "down", ENTER, "\x7f", "\x7f", "-", "5", ENTER, "s", "q"])
outcome = settings_tui.run(PATH, status=None, console=console)
check("save then quit reports quit", outcome, "quit")
check("int written", settings_tui.read_settings(PATH)["TZ_OFFSET"], -5)
check("comment preserved",
      "# Hours from UTC in standard (winter) time. -6 is US Central." in settings_text(), True)
check("unmanaged key preserved", 'SOME_OTHER_KEY = "left alone"' in settings_text(), True)
check("new keys appended", 'SHEETS = "Wisdom Passages:99, Secret Messages:1"' in settings_text(), True)

# --- offsets of part of an hour -------------------------------------------------
reset()
console = FakeConsole(["down", "down", ENTER, "\x7f", "\x7f"] + list("5:30") + [ENTER, "s", "q"])
settings_tui.run(PATH, status=None, console=console)
check("half hour written as text", 'TZ_OFFSET = "5:30"' in settings_text(), True)
check("half hour read back", settings_tui.read_settings(PATH)["TZ_OFFSET"], "5:30")

OFFSET = [s for s in settings_tui.SETTINGS if s.key == "TZ_OFFSET"][0]
for raw, want in (("-6", -6), ("+1", 1), ("0", 0), ("5.5", "5:30"), ("+5:45", "5:45"),
                  ("-3:30", "-3:30"), ("-0:30", "-0:30"), ("9:00", 9), ("14", 14), ("-12", -12)):
    check("offset " + raw, OFFSET.parse(raw), want)
    check("offset " + raw + " again", OFFSET.parse(str(want)), want)
for raw in ("", "-", "abc", "--5", "5:", ":30", "5:3", "5:-30", "5:60", "5:20", "5.4",
            "14:15", "-12:30", "inf", "nan", "1e999"):
    try:
        check("offset refused " + repr(raw), OFFSET.parse(raw), "an error")
    except ValueError:
        checks.append("offset refused " + repr(raw))

# --- a choice cycles with left/right -----------------------------------------
reset()
console = FakeConsole(["down", "down", "down", ENTER, "right", ENTER, "s", "q"])
settings_tui.run(PATH, status=None, console=console)
check("choice cycled to EU", settings_tui.read_settings(PATH)["TZ_DST_RULE"], "EU")

# --- validation rejects nonsense and keeps the old value ---------------------
reset()
console = FakeConsole(["down", "down", ENTER] + list("abc") + [ENTER, "esc", "q"])
console_out = settings_tui.run(PATH, status=None, console=console)
check("rejects non numeric", "hours please" in console.screen(), True)
check("bad edit left the value alone", settings_tui.read_settings(PATH)["TZ_OFFSET"], -6)

reset()
console = FakeConsole(["down", "down", ENTER, "\x7f", "\x7f", "9", "9", ENTER, "esc", "q"])
settings_tui.run(PATH, status=None, console=console)
check("rejects out of range", "must be at most 14" in console.screen(), True)

# --- tabs and weights ----------------------------------------------------------
reset()
keys = ["down"] * 4 + [ENTER, "\x15"] + list("Wisdom Passages:3,Psalms , My: Tab:0") + [ENTER, "s", "q"]
settings_tui.run(PATH, status=None, console=FakeConsole(keys))
check("tabs tidied and saved", settings_tui.read_settings(PATH)["SHEETS"],
      "Wisdom Passages:3, Psalms:1, My: Tab:0")
check("tabs parsed", settings_tui.parse_sheets("Wisdom Passages:3, Psalms:1, My: Tab:0"),
      [("Wisdom Passages", 3, None), ("Psalms", 1, None), ("My: Tab", 0, None)])
check("hours parsed", settings_tui.parse_sheets("A:5@17-21, B:1@ 21 - 6"),
      [("A", 5, (17, 21)), ("B", 1, (21, 6))])
check("hours tidied", next(s for s in settings_tui.SETTINGS if s.key == "SHEETS").parse("A:5@17 -21"), "A:5@17-21")
for bad in ("", "A:0", "A:-1", "A:x", "A:1@", "A:1@5", "A:1@5-5", "A:1@5-25", ":5", "A:1,A:2"):
    try:
        settings_tui.parse_sheets(bad)
        check("rejects tabs %r" % bad, "accepted", "rejected")
    except ValueError:
        check("rejects tabs %r" % bad, "rejected", "rejected")

# --- the sheet can be given as a link or an id ---------------------------------
sheet = [s for s in settings_tui.SETTINGS if s.key == "SHEET_ID"][0]
other = "1AbCdEfGhIjKlMnOpQrStUvWxYz_0123456789-abcde"
reset()
link = "https://docs.google.com/spreadsheets/d/" + other + "/edit?gid=0#gid=0"
console = FakeConsole(["down"] * 6 + [ENTER, "\x15"] + list(link) + [ENTER, "s", "q"])
settings_tui.run(PATH, status=None, console=console)
check("sheet link reduced to its id", settings_tui.read_settings(PATH)["SHEET_ID"], other)
check("bare sheet id kept", sheet.parse(other), other)
for bad in ("nonsense", "https://docs.google.com/spreadsheets/d/e/2PACX-abc/pub"):
    try:
        sheet.parse(bad)
        check("rejects sheet %r" % bad, "accepted", "rejected")
    except ValueError:
        check("rejects sheet %r" % bad, "rejected", "rejected")

# --- refresh hours are parsed, sorted and validated --------------------------
reset()
keys = ["down"] * 5 + [ENTER] + ["\x7f"] * 12 + list("21, 6,12") + [ENTER, "s", "q"]
settings_tui.run(PATH, status=None, console=FakeConsole(keys))
check("hours sorted", settings_tui.read_settings(PATH)["REFRESH_HOURS"], "6,12,21")

reset()
console = FakeConsole(["down"] * 5 + [ENTER] + ["\x7f"] * 12 + list("6,99") + [ENTER, "esc", "q"])
settings_tui.run(PATH, status=None, console=console)
check("rejects hour above 23", "hours must be 0 to 23" in console.screen(), True)

# --- the password is never echoed --------------------------------------------
reset()
console = FakeConsole(["down", ENTER] + list("hunter2") + [ENTER, "s", "q"])
settings_tui.run(PATH, status=None, console=console)
check("password stored", settings_tui.read_settings(PATH)["CIRCUITPY_WIFI_PASSWORD"], "hunter2")
check("password not echoed while typing", "hunter2" not in console.screen(), True)
check("password masked on the list", "*******" in console.screen(), True)

# --- quoting survives a round trip -------------------------------------------
reset()
nasty = 'a "quoted" \\ mess'
values = settings_tui.read_settings(PATH)
values["CIRCUITPY_WIFI_PASSWORD"] = nasty
settings_tui.write_settings(PATH, values)
check("quotes and backslashes round trip",
      settings_tui.read_settings(PATH)["CIRCUITPY_WIFI_PASSWORD"], nasty)

# --- quitting with unsaved changes asks first --------------------------------
reset()
console = FakeConsole(["down", "down", ENTER, "\x7f", "\x7f", "-", "3", ENTER, "q", "q"])
outcome = settings_tui.run(PATH, status=None, console=console)
check("q q discards", outcome, "quit")
check("discarded edit not written", settings_tui.read_settings(PATH)["TZ_OFFSET"], -6)
check("warned about unsaved changes", "unsaved changes" in console.screen(), True)

reset()
console = FakeConsole(["down", "down", ENTER, "\x7f", "\x7f", "-", "3", ENTER, "q", "s", "q"])
settings_tui.run(PATH, status=None, console=console)
check("q then s saves", settings_tui.read_settings(PATH)["TZ_OFFSET"], -3)

# --- an abandoned session carries on rather than hanging ---------------------
reset()
console = FakeConsole(["down"])
check("running out of input reports idle",
      settings_tui.run(PATH, status=None, console=console), "idle")

# --- a read only filesystem is reported, not fatal ---------------------------
reset()
real_write = settings_tui.write_settings
def refuse(path, values):
    raise OSError(30, "Read-only filesystem")
settings_tui.write_settings = refuse
console = FakeConsole(["down", "down", ENTER, "\x7f", "\x7f", "-", "4", ENTER, "s", "q", "q"])
outcome = settings_tui.run(PATH, status=None, console=console)
settings_tui.write_settings = real_write
check("read only filesystem reported", "could not write" in console.screen(), True)
check("read only filesystem is not fatal", outcome, "quit")

# --- status lines are rendered -----------------------------------------------
reset()
console = FakeConsole(["q"])
settings_tui.run(PATH, status=(("Local time", "2026-09-07 14:33"),
                               ("Proverbs", "899 rows")), console=console)
screen = console.screen()
check("status shown", "899 rows" in screen, True)
check("quit mentions the REPL", "REPL" in screen or "repl" in screen, True)

# --- wait_on_usb: greeting a terminal that attaches after the run --------
# Driven with a fake supervisor and a scripted settings_tui.run, so this covers
# the watching loop rather than the console again.
from preview import install_stubs, load_code

install_stubs()
code = load_code()
real_runtime = code.supervisor.runtime
code.status_lines = lambda: ()          # not what is under test here


class FlippingRuntime:
    """A supervisor.runtime whose serial_connected turns true after n polls."""

    def __init__(self, after):
        self.polls, self.after = 0, after
        self.usb_connected, self.serial_bytes_available = True, 0

    @property
    def serial_connected(self):
        self.polls += 1
        return self.polls > self.after


def drive_offer(after, outcomes, budget=5.0):
    """Run wait_on_usb against a scripted console.

    Args:
        after: How many polls before a terminal appears.
        outcomes: What each console session returns, in order.
        budget: Seconds to give wait_on_usb before its deadline.

    Returns:
        An (result, sessions run) pair.
    """
    code.supervisor.runtime = FlippingRuntime(after)
    calls = []

    def fake_run(status=None, **kw):
        calls.append(status)
        return outcomes[len(calls) - 1] if len(calls) <= len(outcomes) else "idle"

    real_run = code.settings_tui.run
    code.settings_tui.run = fake_run
    try:
        return code.wait_on_usb(code.time.monotonic() + budget, code.Buttons()), len(calls)
    finally:
        code.settings_tui.run = real_run


# A terminal appears and the user quits: the caller must hand over the REPL.
result, sessions = drive_offer(after=2, outcomes=["quit"])
check("wait_on_usb returns quit", result, "quit")
check("wait_on_usb ran one session", sessions, 1)

# Attached but left alone until the idle timeout: stop offering, rather than
# redrawing the console over and over at someone who is not there.
result, sessions = drive_offer(after=0, outcomes=["idle"])
check("wait_on_usb returns None on idle", result, None)
check("wait_on_usb stops offering after idle", sessions, 1)

# The terminal goes away and another arrives: keep watching, greet the second.
result, sessions = drive_offer(after=0, outcomes=["disconnected", "quit"])
check("wait_on_usb survives a dropped terminal", result, "quit")
check("wait_on_usb greets the next terminal", sessions, 2)

# Nobody ever attaches: give up at the deadline so the caller can still sleep
# on time. This is what stops a waiting board from missing its refresh.
code.supervisor.runtime = type("R", (), {"serial_connected": False,
                                         "usb_connected": True,
                                         "serial_bytes_available": 0})()
start = code.time.monotonic()
check("wait_on_usb gives up at the deadline",
      code.wait_on_usb(start + 1.0, code.Buttons()), None)
elapsed = code.time.monotonic() - start
check("wait_on_usb waited for the deadline", elapsed >= 1.0, True)
check("wait_on_usb did not overrun it", elapsed < 3.0, True)

buttons = code.Buttons()
buttons.keys.queue.append((1, True))
check("wait_on_usb returns a press", code.wait_on_usb(start + 60, buttons), code.BACK)
code.supervisor.runtime = real_runtime

print("ran %d checks" % len(checks))
if failures:
    print("\nFAILURES:\n" + "\n".join(failures))
    sys.exit(1)
print("all checks passed")
