"""Check dates, hours, the buttons, holding, sync retries and the setup page.

    ./.venv/bin/python test_features.py
"""

import calendar
import http.client
import os
import pathlib
import socket
import struct
import sys
import tempfile
import threading
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from preview import install_stubs, load_code, _VPath

install_stubs()
os.environ["SHEET_ID"] = "1AbCdEfGhIjKlMnOpQrStUvWxYz_0123456789-abcde"
os.environ.update(CIRCUITPY_WIFI_SSID="testnet", TZ_OFFSET="-6", TZ_DST_RULE="US",
                  SHEETS="Quotes:1, Riddles:1@17-21, Off:0")
scratch = tempfile.TemporaryDirectory()
root = pathlib.Path(scratch.name)
_VPath.roots = {"": root}
mod = load_code()
import portal
import settings_tui

nvm = mod.microcontroller.nvm
state = mod.STATE
quotes, riddles, off = mod.SOURCES
real_sync = mod.WisdomData.sync_data
failures = []


def check(name, got, want):
    """Record a failure unless got equals want."""
    if got != want:
        failures.append(f"{name}: got {got!r}, want {want!r}")


def at(year, month, day, hour):
    """Set the clock to a local time in US Central, and the sync to just now."""
    stamp = mod.local_to_utc(calendar.timegm((year, month, day, hour, 0, 0)))
    mod.clock.datetime = time.gmtime(stamp)
    nvm[:8] = struct.pack("q", stamp)
    return stamp


def cache(source, header, rows):
    """Write a source's rows as a sync would."""
    folder = root / source.directory
    folder.mkdir(exist_ok=True)
    for index, row in enumerate([header] + rows):
        (folder / f"{index}.tsv").write_text(row)


def shown():
    """The (source, row) on the panel."""
    key, row, _ = state.current()
    return next(s.name for s in mod.SOURCES if s.key == key), row


cache(quotes, "Quote\tAuthor\tDate", [f"q{n}\ta\t" for n in range(1, 11)])
cache(riddles, "Question\tAnswer", [f"q{n}\ta{n}" for n in range(1, 6)])
at(2026, 6, 1, 9)

# --- dates -------------------------------------------------------------------
for text, want in (("12-25", (0, 12, 25)), ("12/25", (0, 12, 25)), (" 2027-03-14 ", (2027, 3, 14)),
                   ("3/14/2027", (2027, 3, 14)), ("3/14/27", (2027, 3, 14)), ("", None),
                   ("soon", None), ("13-01", None), ("1-2-3-4", None), ("2-30-", None)):
    check(f"date {text!r}", mod.parse_date(text), want)

mod.write_dates({quotes.directory: {3: (0, 12, 25), 4: (2027, 12, 25), 5: (0, 7, 4)}})
check("dates survive storage", mod.read_dates(),
      {quotes.directory: {3: (0, 12, 25), 4: (2027, 12, 25), 5: (0, 7, 4)}})
drawn = set()
for _ in range(60):
    mod.build_card()
    drawn.add(shown())
check("dated rows stay out on other days", drawn,
      {("Quotes", n) for n in (1, 2, 6, 7, 8, 9, 10)})
at(2026, 12, 25, 9)
check("a yearly date comes up", {(mod.build_card(), shown())[1] for _ in range(10)}, {("Quotes", 3)})
mod.build_card(mod.NEW)
check("the first button gets something else", shown()[1] in (3, 4, 5), False)
at(2027, 12, 25, 9)
check("two dated today take turns",
      [(mod.build_card(), shown())[1][1] for _ in range(4)] in ([3, 4, 3, 4], [4, 3, 4, 3]), True)
at(2026, 12, 25, 23)
mod.build_card()
check("local date, not UTC", shown(), ("Quotes", 3))
mod.clock.datetime = time.gmtime(calendar.timegm((2000, 1, 1, 0, 0, 0)))
check("no dates with the clock unset", mod.rows_for_today({quotes.directory: {1: (0, 1, 2)}}), [])
at(2026, 6, 1, 9)
mod.write_dates({quotes.directory: {n: (0, 12, 25) for n in range(1, 11)}})
mod.build_card()
check("a tab of dated rows is passed over", shown()[0], "Riddles")
mod.write_dates({})

# A Date column on a table of no particular kind is a schedule, not content.
check("Record hides Date", [b.text for b in mod.templates.Record.blocks(
    mod.templates.Record.__new__(mod.templates.Record), {"Event": "Party", "Date": "12-25", "Place": "Home"})],
    ["Party", "Place: Home"])

# --- hours -------------------------------------------------------------------
check("within hours", [h for h in range(24) if riddles.is_open(h)], [17, 18, 19, 20])
night = mod.Source("Night", 1, (21, 6))
check("across midnight", [h for h in range(24) if night.is_open(h)], [0, 1, 2, 3, 4, 5, 21, 22, 23])
at(2026, 6, 1, 9)
check("closed in the morning", {(mod.build_card(), shown())[1][0] for _ in range(30)}, {"Quotes"})
at(2026, 6, 1, 17)
check("open in the evening", {(mod.build_card(), shown())[1][0] for _ in range(40)}, {"Quotes", "Riddles"})

# --- buttons -----------------------------------------------------------------
at(2026, 6, 1, 9)
trail = []
for _ in range(4):
    mod.build_card(mod.NEW)
    trail.append(shown())
seeds = [entry[2] for entry in state.history]
check("back shows a card", mod.build_card(mod.BACK) is not None, True)
check("back one", shown(), trail[-2])
mod.build_card(mod.BACK)
check("back two", shown(), trail[-3])
state.save()
check("it survives sleep", mod.State().current(), state.current())
check("same look each time", state.current()[2], seeds[2])
for _ in range(20):
    last = mod.build_card(mod.BACK)
check("nothing older leaves the panel alone", last, None)
state.history, state.back = [], 0
trail = []
for _ in range(4):
    mod.build_card(mod.NEW)
    trail.append(shown())
walk = []
for button in (mod.BACK, mod.BACK, mod.NEW, mod.BACK, mod.NEW, mod.NEW):
    mod.build_card(button)
    walk.append(shown())
check("forward returns the way back came", walk,
      [trail[2], trail[1], trail[2], trail[1], trail[2], trail[3]])
mod.build_card(mod.NEW)
check("then draws a new one", (state.back, len(state.history), state.history[1][1]), (0, 5, trail[3][1]))
mod.build_card(mod.BACK)
mod.build_card()
check("a refresh while back draws a new one", (state.back, len(state.history)), (0, 6))

state.save()
before = list(state.history)
real_show = mod.show_card
mod.show_card = lambda card, thorough: 1 / 0
try:
    mod.draw(mod.NEW, False, mod.Buttons())
except ZeroDivisionError:
    pass
check("a card that never showed is forgotten", state.history, before)
mod.show_card = real_show

state.push((riddles.key, 2, 77))
calls = []
real_build = mod.templates.build
mod.templates.build = lambda row, g, n, revealed=True, dates=(): (
    calls.append(revealed) or real_build(row, g, n, revealed, dates))
mod.build_card(mod.KEEP)
check("third button reveals first", (state.revealed, state.held, calls), (True, False, [True]))
mod.build_card(mod.KEEP)
check("then holds", (state.held, mod.sync_notice()), (True, "Held"))
held = shown()
state.save()
check("a refresh redraws it", (mod.build_card() is not None, shown()), (True, held))
check("a reset puts it back", (mod.build_card(cold=True) is not None, mod.State().held, shown()),
      (True, True, held))
stamp = mod.time.mktime(mod.clock.datetime)
for hours, still in ((20, True), (24, False)):
    mod.clock.datetime = time.gmtime(stamp + hours * 3600)
    nvm[:8] = struct.pack("q", stamp + hours * 3600)
    check(f"held after {hours} hours", (mod.build_card() is not None, shown() == held, state.held),
          (True, still, still))
for button in (mod.NEW, mod.BACK, mod.KEEP):
    state.push((riddles.key, 1, 1)); state.push((quotes.key, 1, 1))
    mod.build_card(mod.KEEP)
    check("held at once when not a question", state.held, True)
    check(f"{button} ends a hold", (mod.build_card(button) is not None, state.held), (True, False))
calls.clear()
while True:
    at(2026, 6, 1, 17)
    calls.clear()
    mod.build_card()
    if shown()[0] == "Riddles":
        break
check("a new question hides its answer", calls, [False])
mod.templates.build = real_build
(root / quotes.directory / "1.tsv").rename(root / "gone")
state.push((quotes.key, 1, 1))
check("holding a lost row gets a new card", type(mod.build_card(mod.KEEP)).__name__ != "Problem", True)
(root / "gone").rename(root / quotes.directory / "1.tsv")

# --- the date and midnight ----------------------------------------------------
def at_second(*when):
    """Set the clock to a local time, to the second."""
    stamp = mod.local_to_utc(calendar.timegm(when))
    mod.clock.datetime = time.gmtime(stamp)
    nvm[:8] = struct.pack("q", stamp)


at(2026, 12, 25, 20) # already the 26th in UTC
check("local date in words", mod.date_texts(), ("Friday, December 25", "Friday, Dec 25"))
at_second(2026, 12, 31, 23, 59, 30)
check("a wake just early has the new date", mod.date_texts()[0], "Friday, January 1")
check("and counts as midnight", mod.only_date_due(), True)
for when, wait in (((2026, 6, 1, 21, 0, 0), 3 * 3600), ((2026, 6, 1, 0, 0, 20), 6 * 3600 - 20),
                   ((2026, 6, 1, 12, 0, 0), 5 * 3600)):
    at_second(*when)
    check(f"sleeps from {when[3]}:00", mod.next_wake(), wait)
mod.clock.datetime = time.gmtime(calendar.timegm((2000, 1, 1, 0, 0, 0)))
check("no date with the clock unset", (mod.date_texts(), mod.only_date_due(),
      mod.next_wake() == mod.time_diff()), ((), False, True))

syncs = []
real_due = mod.WisdomData.sync_if_due
mod.WisdomData.sync_if_due = classmethod(lambda cls, cold: syncs.append(cold))
at(2026, 6, 1, 21)
mod.build_card()
mod.build_card(mod.NEW)
mod.build_card(mod.BACK)
before = (list(state.history), state.back, state.current())
syncs.clear()
at(2026, 6, 2, 0)
check("midnight keeps the card", (mod.build_card() is not None, state.history, state.back,
      state.current()), (True,) + before)
check("midnight does not sync", syncs, [])
mod.build_card(mod.NEW)
mod.build_card(mod.NEW)
check("a press at midnight still works", state.history == before[0], False)
before = shown(), len(syncs)
at(2026, 6, 2, 6)
entries = list(state.history)
mod.build_card()
check("morning brings a new card, and may sync", (state.history == entries, len(syncs)), (False, 1))

mod.write_dates({quotes.directory: {3: (0, 12, 25)}})
state.push((quotes.key, 1, 1))
at(2026, 12, 25, 0)
mod.build_card()
check("a dated row starts at midnight", shown(), ("Quotes", 3))
at(2026, 12, 26, 0)
mod.build_card()
check("and ends at midnight", shown() == ("Quotes", 3), False)
state.push((quotes.key, 1, 1))
at(2026, 12, 24, 20)
mod.build_card(mod.KEEP)
at(2026, 12, 25, 0)
mod.build_card()
check("a held card outranks it", (shown(), state.held), (("Quotes", 1), True))
state.held = False
mod.write_dates({})
hours, mod.REFRESH_HOURS = mod.REFRESH_HOURS, (0, 12)
check("a refresh at midnight is a refresh", mod.only_date_due(), False)
mod.REFRESH_HOURS = hours
mod.WisdomData.sync_if_due = real_due

# --- presses while busy --------------------------------------------------------
Keys = sys.modules["keypad"].Keys
buttons = mod.Buttons()
check("nothing pressed", buttons.poll(), None)
buttons.keys.queue += [(1, True), (1, False)]
check("a press made while busy is kept", (buttons.poll(), buttons.poll()), (mod.BACK, None))
buttons.keys.queue += [(1, True), (1, False), (0, True), (0, False)]
check("the last of several counts, once", (buttons.poll(), buttons.poll()), (mod.NEW, None))
buttons.keys.queue += [(2, True), (2, False)]
buttons.poll()
check("let go already is not a long press", buttons.still_held(mod.KEEP, 0.2), False)
Keys.at_start = [(2, True)] # still down from waking the board
buttons = mod.Buttons()
check("the waking press does not act twice", buttons.poll(), None)
check("but can become a long one", buttons.still_held(mod.KEEP, 0.2), True)
buttons.keys.queue.append((2, False))
check("until let go", buttons.still_held(mod.KEEP, 0.2), False)
Keys.at_start = ()

# --- the how-to guide ---------------------------------------------------------
shown_cards = []
mod.show_card = lambda card, thorough=False: shown_cards.append(card)
setups = []
real_setup, mod.run_setup = mod.run_setup, lambda buttons: setups.append(1)
number = {name: index for index, (name, _) in enumerate(mod.BUTTONS)}


def run(button=None, cold=False, held=False):
    """Do one wake's draw. Returns the guide page shown, "card" or "setup"."""
    Keys.at_start = [(number[button], True)] if held else ()
    before = len(setups)
    mod.draw(button, cold, mod.Buttons())
    Keys.at_start = ()
    mod.STATE.__init__() # each press on battery is a separate wake
    if len(setups) > before:
        return "setup"
    card = shown_cards[-1]
    if type(card).__name__ != "Guide":
        return "card"
    return [part.text for part in card.g if " of " in getattr(part, "text", "")][0][0]


pages = len(mod.templates.GUIDE)
check("State has room for every page", mod.GUIDE_OPEN + pages - 1 <= 7, True)
at(2026, 6, 1, 9)
check("no guide on an ordinary wake", run(), "card")
before = state.current()
state.held, state.held_since, state.presses, state.guide = True, mod.utc_now(), 5, mod.GUIDE_NEW
state.save()
check("opens on first boot", run(cold=True), "1")
check("Back stops at the first page", run(mod.BACK), "1")
check("Forward and Back turn pages", [run(b) for b in (mod.NEW, mod.NEW, mod.BACK)],
      ["2", "3", "2"])
at(2026, 6, 2, 0)
check("midnight leaves it open", run(), "2")
at(2026, 6, 1, 9)
check("Keep closes it", run(mod.KEEP), "card")
check("onto the card it covered, still held", (state.current(), state.held), (before, True))
check("not on later boots", run(cold=True), "card")
check("a short press is a new card", (run(mod.NEW), state.current() != before), ("card", True))
before = state.current()
check("holding Forward opens it", run(mod.NEW, held=True), "1")
check("Forward goes through and out", [run(mod.NEW) for _ in range(pages)],
      [str(n) for n in range(2, pages + 1)] + ["card"])
check("back at the same card", state.current(), before)
run(mod.NEW, held=True)
check("the next card's time closes it", (run(), state.current() != before, state.guide),
      ("card", True, mod.GUIDE_CLOSED))
run(mod.NEW, held=True)
check("a reset closes it", run(cold=True), "card")
run(mod.NEW, held=True)
check("holding Keep opens the settings from it", (run(mod.KEEP, held=True), state.guide),
      ("setup", mod.GUIDE_CLOSED))
network = os.environ.pop("CIRCUITPY_WIFI_SSID")
state.guide = mod.GUIDE_NEW
state.save()
check("before the settings when there is no network", run(cold=True), "1")
check("then on to them", run(mod.KEEP), "setup")
check("and straight there next time", run(cold=True), "setup")
os.environ["CIRCUITPY_WIFI_SSID"] = network
state.history = []
state.guide = mod.GUIDE_OPEN
state.save()
check("closed with nothing under it, a new card", (run(mod.KEEP), len(state.history)), ("card", 1))
state.presses, state.held, state.revealed = 7, True, True
state.guide = mod.GUIDE_OPEN + pages - 1
state.save()
check("it all survives sleep", [getattr(mod.State(), name) for name in
      ("presses", "held", "revealed", "guide")], [7, True, True, mod.GUIDE_OPEN + pages - 1])
state.presses, state.held, state.revealed, state.guide = 0, False, False, mod.GUIDE_CLOSED
state.save()
mod.run_setup = real_setup

# --- quick or thorough --------------------------------------------------------
shows = []
mod.show_card = lambda card, thorough=False: shows.append(thorough)
for hour, button, cold in ((9, None, False), (9, mod.NEW, False), (0, mod.NEW, False),
                           (0, None, False), (9, None, True)):
    at(2026, 6, 1, hour)
    mod.draw(button, cold, mod.Buttons())
check("thorough at midnight and after a reset", shows, [False, False, False, True, True])
shows.clear()
hours, mod.REFRESH_HOURS = mod.REFRESH_HOURS, (0, 12)
for hour in (0, 12):
    at(2026, 6, 1, hour)
    mod.draw(None, False, mod.Buttons())
check("midnight is thorough as a refresh hour too", shows, [True, False])
mod.REFRESH_HOURS = hours
shows.clear()
at(2026, 6, 1, 0)
mod.draw(None, False, mod.Buttons()) # midnight starts the count again
at(2026, 6, 1, 12)
for press in range(1, 18):
    mod.draw(mod.NEW, False, mod.Buttons())
    if press == 5:
        mod.draw(None, False, mod.Buttons()) # scheduled: quick, and not counted
        shows.pop()
    state.__init__() # on battery each press is a separate wake
check("every eighth press is thorough", [n for n, full in enumerate(shows) if full], [0, 8, 16])
mod.show_card = real_show


def commands(sequence):
    """Split a panel command sequence, failing if its lengths do not add up."""
    found, position = [], 0
    while position < len(sequence):
        size = sequence[position + 1] & 0x7F
        found.append((sequence[position], bytes(sequence[position + 2:position + 2 + size])))
        position += 2 + size + (sequence[position + 1] >> 7) # a delay follows the data
    check("sequence ends cleanly", position, len(sequence))
    return found


check("panel start", [code for code, _ in commands(mod.CardDisplay.START)],
      [0x01, 0x04, 0x00, 0x61, 0x15, 0x50, 0x60])
check("panel stop", commands(mod.CardDisplay.STOP), [(0x02, b""), (0x07, b"\xa5")])
check("panel quick", [code for code, _ in commands(mod.CardDisplay.QUICK)], [0x06, 0xE0, 0xE5])

# --- several draws in one run, as on USB --------------------------------------
at(2026, 6, 1, 9)
for button in (None, mod.NEW, mod.BACK, mod.KEEP):
    try:
        mod.draw(button, False, mod.Buttons())
    except ValueError as error:
        check(f"draws again for {button}", str(error), None)
state.held = False
state.save()
# Unplugged while waiting: go to sleep, rather than wait on the battery.
check("stops waiting once unplugged", (mod.supervisor.runtime.usb_connected,
      mod.wait_on_usb(time.monotonic() + 60, mod.Buttons())), (False, None))

# --- a board with no sheet set ------------------------------------------------
sheet = os.environ.pop("SHEET_ID")
try:
    mod.WisdomData.sync_data()
except OSError as error:
    check("says there is no sheet", (str(error), mod.WisdomData.problem),
          ("SHEET_ID is not set", "No Google Sheet has been set up."))
else:
    check("no sheet is an error", "synced", "raised")
os.environ["SHEET_ID"] = sheet

# --- sync retries ------------------------------------------------------------
tries = []


def failing(cls):
    tries.append(1)
    raise OSError("no network")


mod.WisdomData.sync_data = classmethod(failing)
nvm[:8] = bytes(8)
state.failures = state.skip = 0
gaps, last = [], 0
for wake in range(1, 130):
    before = len(tries)
    mod.WisdomData.sync_if_due(False)
    if len(tries) > before:
        gaps.append(wake - last)
        last = wake
check("retries thin out", gaps, [1, 2, 3, 5, 9, 17, 29, 29, 29])
check("the panel says why", mod.sync_notice(), "Could not join Wi-Fi")
tries.clear()
mod.WisdomData.sync_if_due(True)
check("a reset always tries", len(tries), 1)
tries.clear()
at(2026, 6, 1, 9)
state.skip = 0
mod.build_card(mod.NEW)
check("buttons do not wait for a sync", len(tries), 0)
state.trouble = riddles.key
check("a bad tab is named", mod.trouble_text(), 'No rows in "Riddles"')
mod.WisdomData.sync_data = classmethod(lambda cls: True)
mod.WisdomData.sync_if_due(True)
check("success clears it", (state.failures, state.skip, state.trouble), (0, 0, 0))
mod.WisdomData.sync_data = real_sync

mod.watchdog_start()
check("watchdog runs", mod.microcontroller.watchdog.mode is not None, True)
mod.watchdog_stop()
check("and stops", mod.microcontroller.watchdog.mode, None)

# --- the setup page ----------------------------------------------------------
settings = root / "settings.toml"
settings.write_text('# mine\nCIRCUITPY_WIFI_SSID = "old net"\nCIRCUITPY_WIFI_PASSWORD = "s3cret"\n')
page, saved = portal.handle(b"GET /hotspot-detect.html HTTP/1.1\r\n\r\n", str(settings), ['a"<b>'])
check("any address gives the page", (page[:15], saved), (b"HTTP/1.1 200 OK", False))
check("the password is not sent", b"s3cret" in page, False)
check("names are escaped", b'value="a&quot;&lt;b&gt;"' in page, True)
check("every setting is there", all(f"name={s.key}".encode() in page for s in settings_tui.SETTINGS), True)


def post(**changes):
    """Submit the form with some fields changed."""
    fields = {s.key: str(v) for s, v in zip(settings_tui.SETTINGS,
              settings_tui.read_settings(str(settings)).values())}
    fields["CIRCUITPY_WIFI_PASSWORD"] = ""
    fields.update(changes)
    body = urllib.parse.urlencode(fields).encode()
    return portal.handle(b"POST / HTTP/1.1\r\n\r\n" + body, str(settings), [])


check("empty password keeps the old", (post()[1], settings_tui.read_settings(
    str(settings))["CIRCUITPY_WIFI_PASSWORD"]), (True, "s3cret"))
page, saved = post(REFRESH_HOURS="99")
check("mistakes are explained, not saved", (b"hours must be 0 to 23" in page, saved), (True, False))
check("a network is needed", post(CIRCUITPY_WIFI_SSID="")[1], False)
post(CIRCUITPY_WIFI_SSID="café & co", CIRCUITPY_WIFI_PASSWORD="a+b %é\"\\")
values = settings_tui.read_settings(str(settings))
check("odd characters arrive whole", (values["CIRCUITPY_WIFI_SSID"], values["CIRCUITPY_WIFI_PASSWORD"]),
      ("café & co", "a+b %é\"\\"))
check("comments kept", settings.read_text().startswith("# mine"), True)
post(CIRCUITPY_WIFI_SSID="open net")
check("another network, no password", settings_tui.read_settings(
    str(settings))["CIRCUITPY_WIFI_PASSWORD"], "")

query = b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x05apple\x03com\x00\x00\x01\x00\x01"
answer = portal.dns_answer(query, "192.168.4.1")
check("dns answers any name", (answer[:2], answer[-4:]), (b"\x12\x34", bytes([192, 168, 4, 1])))
check("dns, no IPv6", portal.dns_answer(query[:-3] + b"\x1c\x00\x01", "192.168.4.1")[6:8], b"\0\0")
check("dns, rubbish", portal.dns_answer(b"abc", "192.168.4.1"), None)

# Over real sockets, with a silent connection in the way as phones make.



result = []
ports = (18080, 15353)
server = threading.Thread(target=lambda: result.append(portal.serve(
    socket, "192.168.4.1", str(settings), ["one"], 10, lambda: False, ports)))
server.start()
time.sleep(0.2)
silent = socket.create_connection(("127.0.0.1", ports[0]))
link = http.client.HTTPConnection("127.0.0.1", ports[0], timeout=8)
link.request("GET", "/")
check("served", b"Display settings" in link.getresponse().read(), True)
asker = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
asker.settimeout(3)
asker.sendto(query, ("127.0.0.1", ports[1]))
check("dns served", asker.recv(100)[-4:], bytes([192, 168, 4, 1]))
link = http.client.HTTPConnection("127.0.0.1", ports[0], timeout=8)
link.request("POST", "/", urllib.parse.urlencode({"CIRCUITPY_WIFI_SSID": "from phone"}))
check("saved over http", b"Saved" in link.getresponse().read(), True)
server.join(8)
silent.close(); asker.close(); link.close()
check("serve reports the save", result, [True])
check("settings written", settings_tui.read_settings(str(settings))["CIRCUITPY_WIFI_SSID"], "from phone")
check("gives up when idle", portal.serve(socket, "1.2.3.4", str(settings), [], 0.1, lambda: False, ports), False)

scratch.cleanup()
print("FAILURES:\n  " + "\n  ".join(failures) if failures else "all checks passed")
sys.exit(1 if failures else 0)
