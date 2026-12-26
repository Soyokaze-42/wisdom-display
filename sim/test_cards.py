"""Check the shuffle, the panel's warnings and the no-proverbs card.

    ./.venv/bin/python test_cards.py
"""

import os
import pathlib
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from preview import SIM_DIR, install_stubs, load_code, _VPath

install_stubs()
os.environ["SHEET_ID"] = "1AbCdEfGhIjKlMnOpQrStUvWxYz_0123456789-abcde"
os.environ["SHEETS"] = "Wisdom Passages:1, Secret Messages:0"
os.environ["CIRCUITPY_WIFI_SSID"] = "testnet"
mod = load_code()
nvm = mod.microcontroller.nvm
analog = sys.modules["analogio"].AnalogIn
failures = []
KEY = mod.SOURCES[0].key
NOW = mod.time.mktime(mod.clock.datetime)
DAY = 86400


def check(name, got, want):
    """Record a failure unless got equals want."""
    if got != want:
        failures.append(f"{name}: got {got!r}, want {want!r}")


def stamp(seconds):
    """Set the last sync time."""
    nvm[:8] = struct.pack("q", int(seconds))


# --- the shuffle -------------------------------------------------------------
for fill in (0x00, 0xFF): # fresh NVM may read as either
    nvm[:] = bytes([fill]) * len(nvm)
    stamp(NOW)
    before = bytes(nvm[:8])
    draws = [mod.draw_from_deck(KEY, 899) for _ in range(899 + 898)]
    check(f"first pass deals every row, nvm {fill:#x}", sorted(draws[:899]), list(range(1, 900)))
    check("second pass repeats nothing", len(set(draws[899:])), 898)
    check("no row twice running", any(a == b for a, b in zip(draws, draws[1:])), False)
    check("sync stamp untouched", bytes(nvm[:8]), before)

nvm[8:] = bytes(len(nvm) - 8)
seen = {mod.draw_from_deck(KEY, 20) for _ in range(15)}
check("rows added mid-pass are dealt",
      sorted(seen | {mod.draw_from_deck(KEY, 30) for _ in range(15)}), list(range(1, 31)))
check("a shrunken sheet stays in range",
      all(1 <= mod.draw_from_deck(KEY, 3) <= 3 for _ in range(50)), True)
check("one row", {mod.draw_from_deck(KEY, 1) for _ in range(5)}, {1})
nvm[8:] = bytes(len(nvm) - 8)
other = mod.Source("Another", 1)
mod.SOURCES.append(other)
first = [mod.draw_from_deck(KEY, 40) for _ in range(20)]
second = [mod.draw_from_deck(other.key, 40) for _ in range(40)]
first += [mod.draw_from_deck(KEY, 40) for _ in range(20)]
check("sources shuffled separately", (len(set(first)), len(set(second))), (40, 40))
mod.SOURCES.remove(other)
mod.draw_from_deck(KEY, 40)
check("a dropped source gives its NVM back", list(mod.read_decks()), [KEY])
check("too many rows still picks", 1 <= mod.draw_from_deck(KEY, 100000) <= 100000, True)

# --- when to sync ------------------------------------------------------------
_VPath.roots = {"/data": SIM_DIR / "fixtures/data"}
calls = []
real_sync = mod.WisdomData.sync_data
mod.WisdomData.sync_data = classmethod(lambda cls: calls.append(1) or True)
for name, when, want in (("fresh", NOW - DAY, 0), ("over a week", NOW - 8 * DAY, 1),
                         ("clock lost", NOW + 900 * DAY, 1), ("never", 0, 1)):
    calls.clear()
    stamp(when)
    mod.STATE.skip = 0
    mod.WisdomData.sync_if_due(False)
    check(f"syncs when {name}", len(calls), want)
mod.WisdomData.sync_data = real_sync

mod.STATE.trouble = 0

# --- warnings ----------------------------------------------------------------
for when, want in ((NOW - DAY, ""), (NOW - 13 * DAY, ""),
                   (NOW - 20 * DAY, "Last synced 20 days ago"),
                   (NOW + DAY, "Clock not set"), (0, "Not synced yet")):
    stamp(when)
    check("sync notice", mod.sync_notice(), want)
for volts, want in ((4.1, False), (3.4, True), (0.1, False)):
    analog.battery_volts = volts
    mod._battery.clear()
    check(f"battery low at {volts}", mod.battery_low(), want)
analog.battery_volts = 3.4
mod._battery.clear()
mod.supervisor.runtime.usb_connected = True
check("no battery warning on USB", mod.battery_low(), False)
mod.supervisor.runtime.usb_connected = False
check("voltage", round(mod.measure_battery(), 1), 3.4)


def broken(pin):
    raise ValueError("pin in use")


sys.modules["analogio"].AnalogIn = broken
mod._battery.clear()
check("measured once a run", (mod.battery_voltage(), mod._battery), (None, [None]))
check("a broken gauge is not fatal", mod.battery_low(), False)
sys.modules["analogio"].AnalogIn = analog

mod.STATE.trouble = 0

# --- which card --------------------------------------------------------------
stamp(NOW)
check("normally a proverb", type(mod.build_card()).__name__, "Passage")

reasons = []
real_card = mod.templates.Problem
mod.templates.Problem = lambda title, text: reasons.append(text) or real_card(title, text)
with tempfile.TemporaryDirectory() as tmp:
    _VPath.roots = {"/data": pathlib.Path(tmp) / "data"}
    check("no rows gets the problem card", type(mod.build_card()).__name__, "Problem")
    check("which names the wifi", "testnet" in reasons[-1], True)
    del os.environ["CIRCUITPY_WIFI_SSID"]
    mod.build_card()
    check("or says none is set", reasons[-1], "No Wi-Fi network has been set up.")
_VPath.roots = {"/data": SIM_DIR / "fixtures/data"}
mod.SOURCES[:] = [mod.Source("Wisdom Passages", 1), mod.Source("Gone", 100000)]
check("an empty source is passed over", type(mod.build_card()).__name__, "Passage")
_VPath.roots["/secret_messages"] = SIM_DIR / "fixtures/secret_messages"
mod.SOURCES[:] = [mod.Source("Secret Messages", 1)]
check("headings choose the card", type(mod.build_card()).__name__, "Cipher")
real_build = mod.templates.build
mod.templates.build = lambda row, *rest: 1 / 0 if "Message" in row else real_build(row, *rest)
check("a card that will not draw says so", type(mod.build_card()).__name__, "Problem")
mod.SOURCES.append(mod.Source("Wisdom Passages", 1))
check("unless another source can", type(mod.build_card()).__name__, "Passage")
check("status lines", dict(mod.status_lines())["Content"][-11:], "from 2 tabs")

print("FAILURES:\n  " + "\n  ".join(failures) if failures else "all checks passed")
sys.exit(1 if failures else 0)
