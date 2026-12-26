import adafruit_ntp
import adafruit_requests
import alarm
import analogio
import binascii
import board
import borders
import busio
import digitalio
import displayio
import epaperdisplay
import gc
import keypad
import microcontroller
import os
import portal
import rtc
import settings_tui
import socketpool
import time
import wifi
import ssl
import struct
import supervisor
import templates
from adafruit_bitmap_font import bitmap_font
from adafruit_display_text import label
from adafruit_pathlib import Path
from collections import OrderedDict
from fourwire import FourWire
from random import choice, randint, seed

displayio.release_displays()

SYNC_INTERVAL = 604800 # one week, in seconds
STALE_AFTER = 2 * SYNC_INTERVAL # when the card starts admitting to old data
LOW_BATTERY = 3.5 # volts; a lithium cell falls away quickly below this

WATCHDOG_TIMEOUT = 120 # seconds of no progress before the board restarts
SETUP_IDLE = 600 # seconds the settings page waits for someone to use it
THOROUGH_EVERY = 8 # button presses; the others get a quick refresh
HOLD_TIME = 86400 - 1800 # a day, with slack so a refresh a day on ends it
MAX_SKIP = 28 # wakes between tries once syncs keep failing; about a week

# microcontroller.nvm: the last sync time in bytes 0 to 7, then State, then the
# shuffles. The magics tell real contents from whatever the NVM held before.
STAMP_SIZE = struct.calcsize('q')
STATE_MAGIC = b"S1"
STATE_HEAD = "<2sBBBBBBII" # see State; the last two are trouble and held_since
STATE_ENTRY = "<IHH" # source key, row, random seed
HISTORY_SIZE = 8
# State.guide: not shown yet, closed, or open at its first page, the next page
# being one more. It has three bits.
GUIDE_NEW, GUIDE_CLOSED, GUIDE_OPEN = 0, 1, 2
DECK_BASE = (STAMP_SIZE + struct.calcsize(STATE_HEAD)
             + HISTORY_SIZE * struct.calcsize(STATE_ENTRY))
DECK_MAGIC = b"D2"
DECK_HEAD = "<2sH" # the magic, then how many bytes of entries follow
DECK_ENTRY = "<IH" # a source's key and bitmap length, then the bitmap


# The console owns every setting's default and bounds. Reading them back
# through the table it edits keeps the two from disagreeing.
_SPECS = {spec.key: spec for spec in settings_tui.SETTINGS}


def _setting(key):
    """Read a value from settings.toml, falling back to its default.

    settings.toml can be hand edited over USB, and a malformed entry must not
    brick the board: raising here would happen at import, long before the deep
    sleep, and leave the board awake at the REPL until the battery dies.

    Args:
        key: Name of a setting defined in settings_tui.SETTINGS.

    Returns:
        The parsed value, or the setting's default if unset or unusable.
    """
    spec = _SPECS[key]
    raw = None
    try:
        raw = os.getenv(key) # may itself refuse a bare 5:30 or 5.5
        return spec.default if raw is None else spec.parse(str(raw))
    except (ValueError, RuntimeError) as error:
        print(f"settings.toml: ignoring {key}={raw!r} ({error})")
        return spec.default


# TZ_OFFSET is hours from UTC in standard (winter) time, such as -6 or "5:30".
# TZ_DST_RULE is a key of DST_RULES, or "none" to stay on standard time all year.
UTC_OFFSET = settings_tui.parse_offset(str(_setting("TZ_OFFSET"))) * 60 # seconds
TZ_DST_RULE = _setting("TZ_DST_RULE")

# When daylight saving starts and ends: whether the hours are UTC rather than
# local standard time, then (month, first day the Sunday can fall on, hour) for
# each. If a law changes, this is the only place to edit.
DST_RULES = {
    "US": (False, (3, 8, 2), (11, 1, 1)),
    "EU": (True, (3, 25, 1), (10, 25, 1)),
    "AU": (False, (10, 1, 2), (4, 1, 2)),
    "NZ": (False, (9, 24, 2), (4, 1, 2)),
}

# parse() has already sorted these and checked every one is an hour of the day.
REFRESH_HOURS = tuple(int(hour) for hour in _setting("REFRESH_HOURS").split(",")) # local wall clock
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December")

def quote_url(text):
    """Percent-encode text for a URL query. CircuitPython has no urllib."""
    safe = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.~"
    return "".join([chr(byte) if byte in safe else "%%%02X" % byte
                    for byte in text.encode("utf-8")])

# The gviz endpoint is the one that takes a tab by name; /export only takes a
# gid, and ignores a name. Given a name that does not exist gviz answers with
# the first tab under a 200, which download_data() has to catch.
SHEET = f"https://docs.google.com/spreadsheets/d/{_setting('SHEET_ID')}/gviz/tq?tqx=out:csv&headers=1&sheet="

clock = rtc.RTC()

# The carrier's buttons, KEEP being the one next to reset.
NEW, BACK, KEEP = "new", "back", "keep"
BUTTONS = ((NEW, board.D1), (BACK, board.D2), (KEEP, board.D4))

# What State.trouble holds when it is not the key of a tab that gave no rows.
NO_WIFI, NO_SHEET = 1, 2

def csv_cells(record):
    """Split one CSV record into cells, honouring quotes.

    Args:
        record: One row of CSV, without its final line break.

    Returns:
        A list of cells. Tabs and line breaks inside a cell become spaces,
        since rows are cached tab separated, one to a file.
    """
    cells = []
    position, end = 0, len(record)
    while True:
        if record[position:position + 1] == '"':
            position += 1
            cell = ""
            while True:
                close = record.find('"', position)
                if close < 0: # truncated; take what there is
                    close = end
                cell += record[position:close]
                position = close + 1
                if record[position:position + 1] != '"':
                    break
                cell += '"' # a doubled quote is a literal one
                position += 1
        else:
            comma = record.find(",", position)
            if comma < 0:
                comma = end
            cell = record[position:comma]
            position = comma
        cells.append(cell.replace("\r", "").replace("\n", " ").replace("\t", " "))
        if record[position:position + 1] != ",":
            return cells
        position += 1


def csv_rows(body):
    """Split CSV into rows of cells.

    Broken into lines before anything is indexed: strings here are UTF-8, so
    finding character n means walking to it from the start, and doing that over
    a whole 120K sheet for every cell takes minutes on the board.

    Args:
        body: CSV text.

    Yields:
        A list of cells per row.
    """
    record = ""
    for line in body.split("\n"):
        record = record + "\n" + line if record else line
        if record.count('"') % 2:
            continue # a line break inside a quoted cell; the row goes on
        if record and record != "\r":
            yield csv_cells(record[:-1] if record[-1] == "\r" else record)
        record = ""
    if record:
        yield csv_cells(record) # truncated


class NoRows(Exception):
    """A source has nothing cached to show."""


class State():
    """What has to be remembered between wakes, kept in NVM.

    Attributes:
        failures: Syncs that have failed in a row.
        skip: Wakes still to let pass before trying again.
        crashes: Runs in a row that the watchdog had to end.
        held: Whether the card stays up, for a day or until a button is pressed.
        held_since: When that began, UTC.
        revealed: Whether the current card's answer is showing.
        back: How far back in history the current card is.
        trouble: What stopped the last sync: 0, NO_WIFI, NO_SHEET or a tab's key.
        presses: Button presses drawn since a thorough refresh, at most 7.
        guide: Where the how-to guide has got to; see GUIDE_NEW.
        history: The latest cards, newest first, as (source key, row, seed).
            The seed makes a redrawn card pick the same font and border.
    """

    def __init__(self):
        self.failures = self.skip = self.crashes = self.back = self.trouble = 0
        self.presses = 0
        self.guide = GUIDE_NEW
        self.held_since = 0
        self.held = self.revealed = False
        self.history = []
        position = STAMP_SIZE + struct.calcsize(STATE_HEAD)
        magic, failures, skip, crashes, flags, back, count, trouble, held_since = struct.unpack(
            STATE_HEAD, microcontroller.nvm[STAMP_SIZE:position])
        if magic != STATE_MAGIC or count > HISTORY_SIZE:
            return
        self.failures, self.skip, self.crashes = failures, skip, crashes
        self.presses, self.guide = flags >> 2 & 7, flags >> 5
        self.held, self.revealed = bool(flags & 1), bool(flags & 2)
        self.back, self.trouble, self.held_since = back, trouble, held_since
        size = struct.calcsize(STATE_ENTRY)
        for _ in range(count):
            self.history.append(struct.unpack(
                STATE_ENTRY, microcontroller.nvm[position:position + size]))
            position += size

    def save(self):
        """Write it back, if anything changed."""
        blob = struct.pack(STATE_HEAD, STATE_MAGIC, self.failures, self.skip,
                           self.crashes, self.held + 2 * self.revealed + 4 * self.presses
                           + 32 * self.guide, self.back, len(self.history), self.trouble, self.held_since)
        for entry in self.history:
            blob += struct.pack(STATE_ENTRY, *entry)
        if bytes(microcontroller.nvm[STAMP_SIZE:STAMP_SIZE + len(blob)]) != blob:
            microcontroller.nvm[STAMP_SIZE:STAMP_SIZE + len(blob)] = blob

    def current(self):
        """The history entry on the panel, or None."""
        return self.history[self.back] if self.back < len(self.history) else None

    def hold_over(self):
        """Whether a hold has lasted its day, or the clock can no longer say."""
        return not 0 <= utc_now() - self.held_since < HOLD_TIME

    def push(self, entry):
        """Record a new card as the current one, which ends any hold."""
        self.history = ([entry] + self.history)[:HISTORY_SIZE]
        self.back = 0
        self.held = self.revealed = False


STATE = State()


def watchdog_start():
    """Restart the board if WATCHDOG_TIMEOUT passes without a feed()."""
    try:
        from watchdog import WatchDogMode
        microcontroller.watchdog.timeout = WATCHDOG_TIMEOUT
        microcontroller.watchdog.mode = WatchDogMode.RESET
    except Exception as error: # it is only a safety net
        print(f"No watchdog: {error}")

def watchdog_stop():
    """Stand the watchdog down, for anything that waits on a person."""
    try:
        microcontroller.watchdog.mode = None # it has no deinit()
    except Exception as error:
        print(f"Could not stop the watchdog: {error}")

def feed():
    """Tell the watchdog the run is still getting somewhere."""
    try:
        microcontroller.watchdog.feed()
    except Exception:
        pass # not running


def parse_date(text):
    """Read a Date cell.

    Args:
        text: 12-25 or 12/25 for every year; 2027-03-14 or 3/14/2027 for one.

    Returns:
        A (year, month, day), the year 0 for every year, or None if it is not
        a date.
    """
    text = text.strip()
    parts = text.split("-") if "-" in text else text.split("/")
    try:
        numbers = [int(part) for part in parts]
    except ValueError:
        return None
    if len(numbers) == 2:
        year, month, day = 0, numbers[0], numbers[1]
    elif len(numbers) == 3 and "-" in text:
        year, month, day = numbers
    elif len(numbers) == 3:
        month, day, year = numbers
        if year < 100:
            year += 2000
    else:
        return None
    if not 1 <= month <= 12 or not 1 <= day <= 31 or (year and year < 2000):
        return None
    return year, month, day


def read_dates():
    """Read which rows are tied to a date, noted at sync time.

    Returns:
        A dict by source directory of dicts of row number to (year, month, day).
    """
    dates = {}
    try:
        for line in Path("/dates.tsv").read_text().split("\n"):
            cells = line.split("\t")
            if len(cells) == 5:
                numbers = tuple([int(cell) for cell in cells[1:]])
                dates.setdefault(cells[0], {})[numbers[0]] = numbers[1:]
    except (OSError, ValueError):
        pass # none, or not synced since this was added
    return dates


def write_dates(dates):
    """Store what read_dates() returns, if it changed."""
    text = "\n".join(["%s\t%d\t%d\t%d\t%d" % ((directory, row) + date)
                      for directory, rows in dates.items()
                      for row, date in rows.items()])
    path = Path("/dates.tsv")
    try:
        if path.read_text() == text:
            return
    except OSError:
        if not text:
            return
    path.write_text(text)


def read_decks():
    """Read the record of which rows have been shown.

    Returns:
        A dict of source key to a bitmap of its rows, one bit each.
    """
    nvm = microcontroller.nvm
    start = DECK_BASE + struct.calcsize(DECK_HEAD)
    magic, length = struct.unpack(DECK_HEAD, nvm[DECK_BASE:start])
    decks = {}
    if magic != DECK_MAGIC or start + length > len(nvm):
        return decks
    data = bytes(nvm[start:start + length])
    position, entry = 0, struct.calcsize(DECK_ENTRY)
    while position + entry <= length:
        key, size = struct.unpack(DECK_ENTRY, data[position:position + entry])
        position += entry
        decks[key] = bytearray(data[position:position + size])
        position += size
    return decks


def write_decks(decks):
    """Store the record of which rows have been shown.

    Args:
        decks: A dict of source key to bitmap.

    Returns:
        False if it did not fit, in which case nothing was written.
    """
    body = b""
    for key, shown in decks.items():
        body += struct.pack(DECK_ENTRY, key, len(shown)) + bytes(shown)
    blob = struct.pack(DECK_HEAD, DECK_MAGIC, len(body)) + body
    if DECK_BASE + len(blob) > len(microcontroller.nvm):
        return False
    microcontroller.nvm[DECK_BASE:DECK_BASE + len(blob)] = blob
    return True


def draw_from_deck(key, count, reserved=()):
    """Pick a random row that has not come up since the last reshuffle.

    Marked on the pick rather than after the draw, so a row that somehow cannot
    be drawn is not dealt again straight away.

    Args:
        key: The source's key; each source is shuffled separately.
        count: How many rows it has, at least 1.
        reserved: Row numbers to leave out, being kept for their dates.

    Returns:
        A row number, 1 to count.

    Raises:
        NoRows: Every row is reserved.
    """
    allowed = [row for row in range(count) if row + 1 not in reserved]
    if not allowed:
        raise NoRows("every row is for a date")
    # Sources no longer in the settings give their space back here.
    keep = [source.key for source in SOURCES] + [key]
    decks = {k: shown for k, shown in read_decks().items() if k in keep}
    shown = decks.get(key, bytearray())
    size = (count + 7) // 8
    if len(shown) < size:
        shown = shown + bytearray(size - len(shown))

    left = [row for row in allowed if not shown[row // 8] & (1 << row % 8)]
    # Empty only if the sheet shrank to rows already shown, or has just one.
    pick = choice(left if left else allowed)
    if len(left) <= 1:
        # Reshuffle now, with this row left out, so it cannot come up twice
        # running across the join.
        shown = bytearray(size)
    shown[pick // 8] |= 1 << pick % 8
    decks[key] = shown
    if not write_decks(decks):
        print("Too many rows to track in NVM; rows may repeat")
    return pick + 1


def sync_age():
    """Find how long ago the last good sync was.

    Returns:
        Seconds, or None if there has never been one. Negative means the clock
        is unset, as it is after losing power until NTP is reached.
    """
    last_synced, = struct.unpack('q', microcontroller.nvm[:STAMP_SIZE])
    if last_synced <= 0:
        return None
    return time.mktime(clock.datetime) - last_synced


class Source():
    """One tab of the sheet, cached with one file per row.

    One file per row trades filesystem overhead for the ability to read a
    single random proverb without parsing 900 rows into RAM.

    Attributes:
        name: The tab's name.
        weight: Its share of the draws against the other sources; 0 is off.
        hours: The (first, end) local hours it may be drawn in, or None.
        key: A number identifying it in NVM.
        directory: Where its rows are cached, without the leading slash.
        path: The same, as a Path.
    """

    # The two original tabs keep the directories they have always had, so an
    # update does not have to download and store every row again.
    directories = {"Wisdom Passages": "data", "Secret Messages": "secret_messages"}
    prefix = "sheet_"
    counts_path = Path('/counts.tsv') # a line of directory and row count for each

    def __init__(self, name, weight, hours=None):
        self.name = name
        self.weight = weight
        self.hours = hours
        self.key = binascii.crc32(name.encode("utf-8")) & 0xFFFFFFFF
        self.directory = self.directories.get(name, "%s%08x" % (self.prefix, self.key))
        self.path = Path("/" + self.directory)

    @classmethod
    def read_counts(cls):
        """Read the row counts written at sync time, as a dict by directory."""
        counts = {}
        try:
            for line in cls.counts_path.read_text().split("\n"):
                directory, _, count = line.partition("\t")
                try:
                    counts[directory] = int(count)
                except ValueError:
                    pass # blank
        except OSError:
            pass # never synced
        return counts

    @classmethod
    def write_counts(cls, counts):
        """Store a dict of row counts by directory."""
        cls.counts_path.write_text(
            "\n".join([f"{directory}\t{count}" for directory, count in counts.items()]))

    def has_rows(self):
        """Whether there is at least one cached row, without listing them."""
        try:
            (self.path / "1.tsv").read_text()
            return True
        except OSError:
            return False

    def row_count(self):
        """Count the cached rows, not counting the header at 0.tsv.

        Prefers the count written at sync time, since building a 900 entry
        directory listing costs real RAM. That count is trusted only if the row
        it names still reads, so a partial sync cannot leave random_row()
        pointing past the end of the data.

        Returns:
            The number of data rows, never negative.
        """
        try:
            count = self.read_counts()[self.directory]
            (self.path / f"{count}.tsv").read_text()
            return count
        except (OSError, KeyError):
            pass
        try:
            return max(len(os.listdir(self.path.absolute())) - 1, 0)
        except OSError:
            return 0 # not downloaded yet

    def get_row(self, row_num):
        """Read one row as a dict keyed by the header row.

        Args:
            row_num: Row number, 1 being the first data row.

        Returns:
            A mapping of header to cell, missing trailing cells as "".
        """
        data = (self.path / f"{row_num}.tsv").read_text().split("\t")
        headers = (self.path / "0.tsv").read_text().split("\t")
        # Trailing empty cells may be trimmed, so a row can be shorter than the
        # header. Indexing blindly would lose the card.
        # Ordered because a plain dict is not on CircuitPython, and the Record
        # template shows the columns as the sheet has them.
        return OrderedDict([(header, data[index] if index < len(data) else "")
                            for index, header in enumerate(headers)])

    def is_open(self, hour):
        """Whether it may be drawn at this local hour."""
        if self.hours is None:
            return True
        first, end = self.hours
        if first < end:
            return first <= hour < end
        return hour >= first or hour < end # across midnight

    def pick(self, reserved=()):
        """Pick a row not seen since this source was last reshuffled.

        Args:
            reserved: Row numbers being kept for their dates.

        Returns:
            A row number.

        Raises:
            NoRows: Nothing is cached to pick from.
        """
        if not self.has_rows():
            raise NoRows(f"nothing cached for {self.name}")
        return draw_from_deck(self.key, self.row_count(), reserved)

    def random_row(self):
        """Pick a row and read it, as a dict keyed by the header row."""
        return self.get_row(self.pick())


SOURCES = [Source(name, weight, hours)
           for name, weight, hours in settings_tui.parse_sheets(_setting("SHEETS"))]


def weighted_choice(sources):
    """Pick a source at random, in proportion to the weights.

    Args:
        sources: Sources to choose between, all with a weight above 0.

    Returns:
        One of them.
    """
    ticket = randint(1, sum([source.weight for source in sources]))
    for source in sources:
        ticket -= source.weight
        if ticket <= 0:
            return source


class WisdomData():
    """Keeps the cached sources in step with the Google Sheet.

    Attributes:
        problem: Why the last sync got nothing, worded for the panel, or None.
    """

    problem = None

    @classmethod
    def sync_if_due(cls, cold):
        """Sync on a cold boot, once a week, or if a source has no rows.

        A sync that fails is retried less and less often, since each try costs
        the radio. The wait is counted in wakes, not hours, so it still works
        with the clock lost. With nothing to show at all it tries every time.

        Args:
            cold: Whether the board has just been reset or powered up.
        """
        active = [source for source in SOURCES if source.weight]
        cached = [source for source in active if source.has_rows()]
        age = sync_age()
        # A negative age means the clock was lost, and waiting for it to pass a
        # week would mean never syncing again.
        wanted = age is None or not 0 <= age <= SYNC_INTERVAL or len(cached) < len(active)
        if not cold and cached:
            if not wanted:
                return
            if STATE.skip:
                STATE.skip -= 1
                STATE.save()
                return
        STATE.trouble = NO_WIFI
        done = False
        try:
            done = cls.sync_data()
        except Exception as error:
            # Rows from the last good sync are still on disk, and a failed
            # sync must not stop the board reaching deep sleep.
            print(f"Sync failed, using cached data: {error}")
        if done:
            STATE.failures = STATE.skip = STATE.trouble = 0
        else:
            STATE.failures = min(STATE.failures + 1, 10)
            STATE.skip = min(2 ** (STATE.failures - 1), MAX_SKIP)
        STATE.save()

    @classmethod
    def sync_data(cls):
        """Set the clock from NTP and refresh every source with a weight.

        Returns:
            Whether every source was refreshed and the clock set. If not,
            STATE.trouble says what went wrong.
        """
        ssid = os.getenv("CIRCUITPY_WIFI_SSID")
        if not ssid:
            cls.problem = "No Wi-Fi network has been set up."
            raise OSError("CIRCUITPY_WIFI_SSID is not set")
        if not _setting("SHEET_ID"):
            STATE.trouble = NO_SHEET
            cls.problem = "No Google Sheet has been set up."
            raise OSError("SHEET_ID is not set")
        cls.problem = "Could not connect to the Wi-Fi network \"" + str(ssid) + "\"."
        wifi.radio.connect(ssid, os.getenv("CIRCUITPY_WIFI_PASSWORD") or "")
        cls.problem = ("Connected to Wi-Fi, but could not read the Google Sheet. "
                       "Check that it is shared, and the tab names.")
        STATE.trouble = NO_SHEET
        feed()
        try:
            # Built here rather than at import so the network stack only comes
            # up on the runs that actually sync, roughly one wake in 28.
            pool = socketpool.SocketPool(wifi.radio)
            requests = adafruit_requests.Session(pool, ssl.create_default_context())
            # Pinned so the RTC is unambiguously UTC: this library ignores
            # CIRCUITPY_NTP_TZ_OFFSET, and an upgrade that started honouring it
            # would silently shift every boundary in greeting() and time_diff().
            ntp = adafruit_ntp.NTP(pool, server="pool.ntp.org", tz_offset=0)

            clock_set = False
            ntp_tries = 0
            while ntp_tries <= 5:
                try:
                    clock.datetime = ntp.datetime
                    clock_set = True
                    break
                except OSError:
                    ntp_tries += 1
                    feed()
                    time.sleep(1 * ntp_tries)
            if not clock_set:
                # The rows are worth fetching anyway, but the stamp is read
                # back as an age: one taken from an unset clock would claim a
                # sync from decades ago, or suppress the next one for a week.
                print("NTP failed after 6 tries; the clock is unset, "
                      "so this sync will not be stamped and will run again")

            counts = Source.read_counts()
            dates = read_dates()
            fingerprints = {}
            complete = True
            trouble = 0
            for source in SOURCES:
                if not source.weight:
                    continue # turned off, so it has no say in the outcome
                rows = 0
                fault = source.key # it answered, but not with usable rows
                try:
                    rows = cls.download_data(requests, source, fingerprints)
                except (OSError, RuntimeError, ValueError) as error:
                    print(f"Could not refresh {source.name}: {error}")
                    fault = NO_SHEET
                gc.collect()
                feed()
                if rows:
                    counts[source.directory] = rows - 1
                    dates[source.directory] = source.dates
                    cls.problem = None
                else:
                    complete = False
                    trouble = trouble or fault

            STATE.trouble = trouble
            if complete:
                cls.remove_unlisted(counts, dates)
            Source.write_counts(counts)
            write_dates(dates)
            # Stamped only on a real success; otherwise one bad response would
            # mark the cache fresh for a week.
            if complete and clock_set:
                microcontroller.nvm[:STAMP_SIZE] = struct.pack("q", time.mktime(clock.datetime))
            return complete and clock_set
        finally:
            wifi.radio.stop_station()

    @staticmethod
    def remove_unlisted(counts, dates):
        """Delete the cached rows of tabs no longer in SHEETS, to free flash.

        A tab listed with a weight of 0 keeps its rows.

        Args:
            counts: Row counts by directory; removed ones are dropped from it.
            dates: Dated rows by directory, treated the same.
        """
        listed = [source.directory for source in SOURCES]
        for name in os.listdir(Path("/").absolute()):
            ours = name in Source.directories.values() or name.startswith(Source.prefix)
            if not ours or name in listed:
                continue
            directory = Path("/" + name).absolute()
            for file in os.listdir(directory):
                os.remove(f"{directory}/{file}")
                feed()
            os.rmdir(directory)
            counts.pop(name, None)
            dates.pop(name, None)

    @classmethod
    def download_data(cls, requests, source, fingerprints):
        """Download a source's tab into its directory, one file per row.

        Args:
            requests: An adafruit_requests.Session to fetch over.
            source: The Source to refresh.
            fingerprints: Checksum to tab name for the tabs already fetched in
                this sync; this one is added.

        Returns:
            The number of rows written including the header, or 0 if the tab
            could not be fetched or is not usable.
        """
        feed()
        response = requests.get(SHEET + quote_url(source.name))
        try:
            if not 200 <= response.status_code < 300:
                print(f"Fetching {source.name} failed with error code {response.status_code}")
                return 0
            body = response.text
        finally:
            # Frees the socket now; the next download waits behind this one.
            response.close()

        if body.lstrip()[:1] == "<":
            # A sign-in page under a 200, not CSV.
            print(f"{source.name} came back as a web page; is the sheet shared "
                  "with anyone who has the link? Keeping cached data")
            return 0

        # Cached tab separated, without the unnamed columns gviz pads with, and
        # without blank rows, which get_row would choke on.
        rows = []
        width = 0
        fingerprint = 0
        date_column = None
        source.dates = {}
        for cells in csv_rows(body):
            if not rows:
                width = len(cells)
                while width and not cells[width - 1]:
                    width -= 1
                for index, name in enumerate(cells):
                    if name.strip().lower() == "date":
                        date_column = index
                if templates.find(cells) is None:
                    print(f"No template suits the headings of {source.name}. "
                          "Keeping cached data")
                    return 0
            row = "\t".join(cells[:width])
            if row.strip():
                if rows and date_column is not None and cells[date_column:date_column + 1] not in ([], [""]):
                    date = parse_date(cells[date_column])
                    if date:
                        source.dates[len(rows)] = date
                    else:
                        print(f"{source.name} row {len(rows)}: {cells[date_column]!r} "
                              "is not a date, so it can come up on any day")
                rows.append(row)
                fingerprint = binascii.crc32(row.encode("utf-8"), fingerprint)

        # The endpoint answers some throttling conditions with an empty body
        # under a 200. Read as a sheet that lost all its rows, the sweep below
        # would delete the whole cache and leave the next wake nothing to draw.
        # A real sheet has a header and at least one row.
        if len(rows) < 2:
            print(f"{source.name} returned {len(rows)} row(s); keeping cached data")
            return 0

        # A tab that does not exist comes back as a copy of the first one.
        if fingerprint in fingerprints:
            print(f"{source.name} is identical to {fingerprints[fingerprint]}; "
                  "is one of those names misspelled? Keeping cached data")
            return 0
        fingerprints[fingerprint] = source.name

        path = source.path
        try:
            os.mkdir(path.absolute())
        except OSError:
            pass # already there

        for index, row in enumerate(rows):
            if index % 10 == 0:
                feed()
            file = path / f"{index}.tsv"
            try:
                if row == file.read_text():
                    continue # unchanged, skip the write to spare the flash
            except OSError:
                pass # not written yet
            file.write_text(row)

        # Rows dropped from the sheet would otherwise linger, keeping the count
        # too high and leaving random_row reaching past the real last row.
        for name in os.listdir(path.absolute()):
            try:
                stale = int(name.split(".")[0]) >= len(rows)
            except ValueError:
                continue # not one of our row files
            if stale:
                os.remove(f"{path.absolute()}/{name}")

        return len(rows)


class CardDisplay():
    """The UC8179 panel and the SPI bus under it.

    Driven here rather than through adafruit_uc8179, which raises the select
    line after every byte and so takes two seconds to send a card, and which
    has no quick refresh. rotation and black_bits_inverted were tuned by eye.
    """

    # Each command is followed by its number of data bytes, then the data.
    START = (b"\x01\x04\x07\x07\x3f\x3f" # drive voltages
             b"\x04\x00" # power on
             b"\x00\x01\x13" # black and white, waveform from the panel's memory
             b"\x61\x04\x03\x20\x01\xe0" # 800x480
             b"\x15\x01\x00" # single SPI
             b"\x50\x02\x10\x07" # border and data polarity
             b"\x60\x01\x22") # gate timing
    # The panel picks a waveform by temperature, and the one for 90 degrees is
    # the shortest. Waveshare and GxEPD2 get their fast refresh the same way.
    QUICK = (b"\x06\x04\x27\x27\x18\x17" # stronger booster to go with it
             b"\xe0\x01\x02" # use the temperature given
             b"\xe5\x01\x5a") # which is 90
    # Then its controller sleeps until the reset that begins the next refresh.
    # 0x80 adds a delay, in ms, after the data: the power takes 40 to go off.
    STOP = (b"\x02\x80\x64" # power off
            b"\x07\x01\xa5") # deep sleep, with its check code

    # Pinout for the Seeed XIAO ePaper Display carrier, not the board defaults.
    epd_cs = board.D7
    epd_dc = board.CAM_XCLK
    epd_reset = board.CAM_VSYNC
    epd_busy = board.D3
    refresh_timeout = 60 # seconds; the panel needs 1.5, or 4 if thorough

    def __init__(self, card, thorough=False):
        """Open the panel.

        Args:
            card: What to show, as its g.
            thorough: Whether to take longer and clear any ghosting.
        """
        self.card = card
        # Built here rather than at import time so the panel is only powered up
        # once the card has been assembled.
        self.spi = busio.SPI(board.SCK, board.MOSI)
        display_bus = FourWire(self.spi, command=self.epd_dc, chip_select=self.epd_cs,
                               reset=self.epd_reset)
        self.display = epaperdisplay.EPaperDisplay(
            display_bus,
            self.START if thorough else self.START + self.QUICK,
            self.STOP,
            width=templates.WIDTH,
            height=templates.HEIGHT,
            ram_width=templates.WIDTH,
            ram_height=templates.HEIGHT,
            rotation=180,
            black_bits_inverted=False,
            write_black_ram_command=0x13,
            # The panel's copy of the last image, which is random after a power
            # cut. With no colour to put in it this fills it with zeros.
            write_color_ram_command=0x10,
            refresh_display_command=0x12,
            start_up_time=0.02, # to wake from that reset
            busy_pin=self.epd_busy,
            busy_state=False,
        )

    def show(self):
        """Draw the card, then wait for the panel to finish.

        refresh() only starts the update, and deep sleeping
        before it ends leaves the panel half drawn. The deadline caps what a
        stuck busy pin can cost at one refresh window.
        """
        self.display.root_group = self.card.g
        self.display.refresh()
        deadline = time.monotonic() + self.refresh_timeout
        while self.display.busy and time.monotonic() < deadline:
            time.sleep(0.1)
        feed()

    def close(self):
        """Let go of the panel and its pins, so that another card can be drawn.

        On USB one run draws many. release_displays() alone leaves the SPI bus
        open, and opening it again raises.
        """
        displayio.release_displays()
        self.spi.deinit()

def show_card(card, thorough=False):
    """Put a card on the panel and let go of it again."""
    display = CardDisplay(card, thorough)
    try:
        display.show()
    finally:
        display.close()

def measure_battery():
    """Measure the battery through the EE04 carrier's switched divider.

    The divider halves the voltage and is only connected while D5 is high.
    That ratio is inferred from Seeed's sample code, which does not state it.

    Returns:
        Volts, or None if there is no plausible reading.
    """
    enable = adc = None
    try:
        enable = digitalio.DigitalInOut(board.D5)
        enable.switch_to_output(value=True)
        adc = analogio.AnalogIn(board.D0)
        time.sleep(0.01) # let the divider settle
        total = 0
        for _ in range(8):
            total += adc.value
        volts = total / 8 / 65535 * adc.reference_voltage * 2
    except Exception as error: # a gauge must never cost the card
        print(f"Could not read the battery: {error}")
        return None
    finally:
        if adc is not None:
            adc.deinit()
        if enable is not None:
            enable.deinit()
    if not 2.5 < volts < 5:
        print("Ignoring a battery reading of %.2f V" % volts)
        return None
    return volts

_battery = [] # this run's reading, once taken

def battery_voltage():
    """Get this run's battery reading, measuring on the first call.

    Measured once, and called for first thing, because after a sync and a panel
    draw in the same run the ADC has been seen stuck at full scale.

    Returns:
        Volts, or None if there was no plausible reading.
    """
    if not _battery:
        _battery.append(measure_battery())
    return _battery[0]

def battery_low():
    """Whether to warn about the battery. Never on USB, where it is charging."""
    if supervisor.runtime.usb_connected:
        return False
    volts = battery_voltage()
    return volts is not None and volts < LOW_BATTERY

def trouble_text():
    """Word what stopped the last sync, or "" if nothing did."""
    if STATE.trouble == NO_WIFI:
        return "Could not join Wi-Fi"
    if STATE.trouble == NO_SHEET:
        return "Could not reach the sheet"
    for source in SOURCES:
        if STATE.trouble == source.key:
            name = source.name if len(source.name) <= 16 else source.name[:15] + "..."
            return f'No rows in "{name}"'
    return ""

def sync_notice():
    """Word the note for the foot of a card, or "" if there is nothing to say."""
    if STATE.held:
        return "Held"
    if trouble_text():
        return trouble_text()
    age = sync_age()
    if age is None:
        return "Not synced yet"
    if age < 0:
        return "Clock not set"
    if age > STALE_AFTER:
        return "Last synced %d days ago" % (age // 86400)
    return ""

def notices(x, bottom):
    """Build the small warnings for the foot of a card.

    Args:
        x: Left edge.
        bottom: Panel y they must stay above.

    Returns:
        A list of displayio nodes, usually empty.
    """
    found = []
    if battery_low():
        found.append(borders.low_battery(x, bottom - borders.BATTERY_HEIGHT))
        x += borders.BATTERY_WIDTH + 10
    text = sync_notice()
    if text:
        area = label.Label(bitmap_font.load_font("/fonts/vollkorn/vollkorn16.pcf"), text=text)
        area.anchor_point = (0.0, 1.0)
        area.anchored_position = (x, bottom)
        found.append(area)
    return found

def lay_out(entry, revealed=True):
    """Build the card for a history entry.

    Args:
        entry: A (source key, row, seed). The seed settles the random choices,
            so the same entry always gives the same card.
        revealed: Whether a question shows its answer.

    Returns:
        A template, whose g is the displayio.Group to show.

    Raises:
        NoRows: Its tab is no longer in the settings.
    """
    key, row, number = entry
    for source in SOURCES:
        if source.key == key:
            seed(number)
            return templates.build(source.get_row(row), greetings, notices,
                                   revealed, date_texts())
    raise NoRows("that tab is gone")

def rows_for_today(dates):
    """List the (source, row number) pairs whose date is today."""
    today = card_day()
    if not today:
        return []
    return [(source, row) for source in SOURCES if source.weight
            for row, (year, month, day) in dates.get(source.directory, {}).items()
            if (month, day) == (today.tm_mon, today.tm_mday) and year in (0, today.tm_year)]

def dates_change(entry):
    """Whether a new day calls for another card: one dated today, or not today.

    Args:
        entry: The history entry on the panel.
    """
    dates = read_dates()
    if rows_for_today(dates):
        return True
    return any([source.key == entry[0] and entry[1] in dates.get(source.directory, ())
                for source in SOURCES])

def new_card(button):
    """Choose and lay out a fresh card, or one explaining why there is none.

    Rows dated today come first, unless the button was pressed for something
    else. Then the tabs open at this hour, by weight, then any others. One that
    cannot supply a card is passed over for the next.

    Args:
        button: The button that asked for it, or None.

    Returns:
        A template or templates.Problem.
    """
    dates = read_dates()
    today = [] if button == NEW else rows_for_today(dates)
    current = STATE.current()
    if len(today) > 1 and current:
        today = [(source, row) for source, row in today
                 if (source.key, row) != current[:2]]
    hour = local_time().tm_hour
    active = [source for source in SOURCES if source.weight]
    waiting = [source for source in active if source.is_open(hour)]
    closed = [source for source in active if source not in waiting]
    faulty = False
    while today or waiting or closed:
        row = None
        if today:
            source, row = today.pop(randint(0, len(today) - 1))
        else:
            if not waiting:
                waiting, closed = closed, []
            source = weighted_choice(waiting)
        try:
            if row is None:
                row = source.pick(dates.get(source.directory, ()))
            entry = (source.key, row, randint(0, 65535))
            before = STATE.held
            STATE.held = False # so that the card does not say it is
            try:
                card = lay_out(entry, revealed=False)
            except Exception:
                STATE.held = before
                raise
            STATE.push(entry)
            return card
        except NoRows as error:
            print(f"Skipping {source.name}: {error}")
        except Exception as error:
            if supervisor.runtime.serial_connected:
                raise # someone is watching; let them see the traceback
            print(f"Could not lay out a card from {source.name}: {error}")
            faulty = True
        if source in waiting:
            waiting.remove(source)
        gc.collect()
    if faulty:
        return templates.Problem("Something went wrong", "This card could not be drawn.")
    return templates.Problem("Nothing to show",
                             WisdomData.problem or "Nothing has been downloaded yet.")

def build_card(button=None, cold=False):
    """Decide what this run puts on the panel.

    Updates STATE but leaves saving it until the card has been shown.

    Args:
        button: NEW, BACK or KEEP if one was pressed, else None.
        cold: Whether the board has just been reset or powered up.

    Returns:
        An object whose g is the displayio.Group to show, or None to leave the
        panel as it is.
    """
    current = STATE.current()
    midnight = bool(current) and not button and not cold and only_date_due()
    # A button press should be answered now, not after a sync. Midnight only
    # changes the date, and the refresh after it syncs.
    if not any([source.has_rows() for source in SOURCES if source.weight]) or not (
            button or midnight):
        WisdomData.sync_if_due(cold)

    try:
        if button == BACK or (button == NEW and STATE.back):
            # NEW first returns through the cards BACK went past, newest last.
            steps = (range(STATE.back + 1, len(STATE.history)) if button == BACK
                     else range(STATE.back - 1, -1, -1))
            for back in steps:
                STATE.held = False
                try:
                    card = lay_out(STATE.history[back])
                except (NoRows, OSError):
                    continue # gone from the sheet since
                STATE.back, STATE.revealed = back, True
                return card
            if button == BACK:
                return None # nothing older
        if button == KEEP and current:
            source = [source for source in SOURCES if source.key == current[0]]
            question = source and templates.find(
                source[0].get_row(current[1])) is templates.Question
            if question and not STATE.revealed:
                STATE.revealed = True
            else:
                STATE.held = not STATE.held
                STATE.held_since = utc_now()
            return lay_out(current, STATE.revealed)
        if STATE.held and not button and current and not STATE.hold_over():
            # The same card, drawn again for its greeting and date.
            return lay_out(current, STATE.revealed)
        if midnight and not STATE.held and not dates_change(current):
            return lay_out(current, STATE.revealed)
    except (NoRows, OSError) as error:
        print(f"That card is gone: {error}")
    return new_card(button)

def seed_random():
    """Reseed the PRNG for this run.

    Deep sleep restarts the VM, so without an explicit seed the sequence can
    replay identically on every wake and show the same proverb over and over.
    Prefers the hardware RNG, falling back to the RTC, which keeps running
    across deep sleep.
    """
    try:
        seed(int.from_bytes(os.urandom(4), 'big'))
    except (AttributeError, NotImplementedError):
        seed(time.mktime(clock.datetime))

def utc_now():
    """Read the RTC, which holds UTC, as a timestamp safe to do local time on.

    A board that has never reached NTP starts at midnight on 1 January 2000,
    and anywhere west of Greenwich that is 1999 locally, which CircuitPython's
    mktime() refuses with an OverflowError. That would cost the wake alarm, so
    an unset clock is read a day ahead; it is wrong either way.

    Returns:
        Seconds since the epoch.
    """
    now = clock.datetime
    return time.mktime(now) + (86400 if now.tm_year <= 2000 else 0)

def sunday_from(year, month, day):
    """Find the day of the month of the first Sunday on or after day.

    From 1 that is the first Sunday, from 8 the second, and from 25 the last
    of a month with 31 days, or from 24 with 30.
    """
    start = time.mktime((year, month, day, 0, 0, 0, 0, -1, -1))
    return day + (6 - time.localtime(start).tm_wday) % 7

def dst_offset(utc):
    """Find the daylight saving adjustment at a UTC timestamp.

    Derived from DST_RULES rather than a table of dates, so it does not expire.
    Both ends of a rule are on one clock that daylight saving does not move.

    Args:
        utc: Seconds since the epoch, UTC.

    Returns:
        Seconds to add, 3600 or 0.
    """
    if TZ_DST_RULE not in DST_RULES:
        return 0
    in_utc, begins, finishes = DST_RULES[TZ_DST_RULE]
    now = utc if in_utc else utc + UTC_OFFSET
    year = time.localtime(now).tm_year
    starts, ends = [
        time.mktime((year, month, sunday_from(year, month, day), hour, 0, 0, 0, -1, -1))
        for month, day, hour in (begins, finishes)]
    if starts < ends:
        summer = starts <= now < ends
    else: # south of the equator it runs over the new year
        summer = now >= starts or now < ends
    return 3600 if summer else 0

def local_time(utc=None):
    """Convert a UTC timestamp to the local wall clock.

    Args:
        utc: Seconds since the epoch. Defaults to the RTC, which holds UTC.

    Returns:
        A struct_time in local time.
    """
    if utc is None:
        utc = utc_now()
    return time.localtime(utc + UTC_OFFSET + dst_offset(utc))

def local_to_utc(local):
    """Turn a local wall clock timestamp back into UTC.

    The offset is read at the target instant, not the current one, or a refresh
    scheduled across a transition lands an hour out. Standard time comes off
    first, which is close enough for dst_offset to answer for the right side of
    the boundary. A time the clocks skip in spring is read as the hour after,
    so midnight still falls on the new day where they change at midnight.

    Args:
        local: Seconds since the epoch, read as a local wall clock.

    Returns:
        The same instant in UTC.
    """
    utc = local - UTC_OFFSET
    return utc - dst_offset(utc - dst_offset(utc))

def status_lines():
    """Gather live board information for the settings console.

    Returns:
        A tuple of (label, value) pairs.
    """
    now = utc_now()
    local = local_time(now)
    offset = (UTC_OFFSET + dst_offset(now)) // 60
    when = "%04d-%02d-%02d %02d:%02d  (UTC%s%s)" % (
        local.tm_year, local.tm_mon, local.tm_mday, local.tm_hour, local.tm_min,
        "" if offset < 0 else "+", settings_tui.format_offset(offset))

    age = sync_age()
    if age is None:
        synced = "never"
    elif age < 0:
        synced = "unknown, clock not set"
    elif age < 3600:
        synced = "%d minutes ago" % (age // 60)
    elif age < 86400:
        synced = "%d hours ago" % (age // 3600)
    else:
        synced = "%d days ago" % (age // 86400)

    active = [source for source in SOURCES if source.weight]
    rows = sum([source.row_count() for source in active])
    content = "%d rows from %d tab%s" % (rows, len(active), "" if len(active) == 1 else "s")

    if trouble_text():
        synced += ", then: " + trouble_text()

    volts = battery_voltage()
    return (("Local time", when),
            ("Next refresh", "in %d minutes" % (time_diff() // 60)),
            ("Content", content),
            ("Last sync", synced),
            ("Battery", "no reading" if volts is None else "%.2f V" % volts))

def card_day():
    """Find the local time a card being drawn now should be dated by.

    A minute ahead, because a wake for midnight can come a little early and the
    panel takes a while to draw. Yesterday's date would then stay up till morning.

    Returns:
        A struct_time, or None if the clock is unset.
    """
    local = local_time(utc_now() + 60)
    return local if local.tm_year > 2000 else None

def date_texts():
    """Word today's date for the header.

    Returns:
        A tuple, longest first, as in "Friday, December 25" and "Friday, Dec 25".
        Empty if the clock is unset.
    """
    day = card_day()
    if not day:
        return ()
    month = MONTHS[day.tm_mon - 1]
    return tuple(["%s, %s %d" % (WEEKDAYS[day.tm_wday], name, day.tm_mday)
                  for name in (month, month[:3])])

def only_date_due():
    """Whether it is midnight, and that is not a refresh hour as well."""
    day = card_day()
    return bool(day) and day.tm_hour == 0 and 0 not in REFRESH_HOURS

def greeting_hour():
    """Find the local hour a greeting should describe.

    The middle of the stretch the card will hang there for, not the moment it
    was drawn: one put up at 05:00 that stays until 11:00 is a morning card.
    This is also what keeps the wording right when REFRESH_HOURS is edited,
    without greetings() having to know the schedule.

    Returns:
        A local hour, 0 to 23.
    """
    return local_time(utc_now() + time_diff() // 2).tm_hour

def greetings():
    """List every phrase suiting the stretch this card will hang on the panel.

    The whole set rather than one pick, because the Passage template reserves room for
    the tallest of them. The boundaries below are facts about the day rather
    than a second copy of REFRESH_HOURS, so they stay put when the schedule
    moves. Ends in an else, so it is total by construction.

    Returns:
        A list of phrases, never empty.
    """
    hour = greeting_hour()
    if hour < 6 or hour >= 21:
        return ['Good Night', 'Rest Well', 'Sleep in Peace', 'Until the Morning']
    elif hour < 12:
        return ['Top of the Morning!', 'Good Morning', 'Morning Has Broken', 'Rise and Shine!']
    elif hour < 17:
        return ['Good Afternoon', 'Good Day', 'A Fine Afternoon']
    else:
        return ['Good Evening', 'Evening Falls', 'At Day\'s End']


def greeting():
    """Pick one greeting for the stretch this card will hang on the panel."""
    return choice(greetings())

def time_diff(hours=REFRESH_HOURS):
    """Find how long until the next refresh.

    The targets are local wall clock hours, so the schedule keeps its place
    across a daylight saving change: the interval spanning a transition is 23
    or 25 hours rather than 24, which is the point.

    Args:
        hours: Local hours to look for, in order.

    Returns:
        Seconds until the next of them.
    """
    now = utc_now()
    local = local_time(now)
    midnight = time.mktime((local.tm_year, local.tm_mon, local.tm_mday,
                            0, 0, 0, 0, -1, -1))
    for day in (0, 1):
        for hour in hours:
            target = local_to_utc(midnight + day * 86400 + hour * 3600)
            if target > now:
                return target - now
    return 3600 # unreachable while hours is non-empty

def next_wake():
    """Find how long to sleep: to the next refresh, or midnight for the date."""
    return min(time_diff(), time_diff((0,))) if card_day() else time_diff()

def wake_button():
    """Find which button woke the board: NEW, BACK, KEEP or None."""
    pin = getattr(alarm.wake_alarm, "pin", None)
    for name, button_pin in BUTTONS:
        if pin is not None and pin == button_pin:
            return name
    return None

class Buttons():
    """The buttons, watched in the background for as long as the board is up.

    A redraw blocks for several seconds, and a press during it still has to
    count. keypad scans on a timer and queues what it sees meanwhile.
    """

    def __init__(self):
        self.keys = keypad.Keys([pin for _, pin in BUTTONS],
                                value_when_pressed=False, pull=True)
        self.down = []
        # One still down is the press that woke the board, dealt with already.
        time.sleep(0.05)
        self.poll()

    def poll(self):
        """Catch up on what has happened since last asked.

        Returns:
            The latest button pressed, or None. Earlier ones are dropped:
            someone who sees no change yet presses again, meaning it once.
        """
        pressed = None
        event = self.keys.events.get()
        while event:
            name = BUTTONS[event.key_number][0]
            if event.pressed:
                pressed = name
                self.down.append(name)
            elif name in self.down:
                self.down.remove(name)
            event = self.keys.events.get()
        return pressed

    def still_held(self, name, seconds):
        """Whether a button stays down for this many seconds from now."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.poll()
            if name not in self.down:
                return False
            time.sleep(0.05)
        return True

    def close(self):
        """Release the pins, which the wake alarms need."""
        self.keys.deinit()

def run_setup(buttons):
    """Offer the settings page on the board's own Wi-Fi network.

    Restarts the board if settings are saved. Returns if nobody uses it, or
    the button for a new card is pressed.

    Args:
        buttons: The Buttons to watch.
    """
    # Encrypted, with a password only the panel shows, because the page carries
    # the home network's password and is not itself encrypted.
    password = "".join([str(byte % 10) for byte in os.urandom(10)])
    network = "Display-%02X%02X" % tuple(microcontroller.cpu.uid[-2:])
    found = []
    try:
        for seen in wifi.radio.start_scanning_networks():
            if seen.ssid and seen.ssid not in found:
                found.append(seen.ssid)
    except (OSError, RuntimeError) as error:
        print(f"Could not list networks: {error}") # the name can be typed
    finally:
        wifi.radio.stop_scanning_networks()
    feed()

    wifi.radio.start_ap(network, password)
    try:
        for _ in range(50):
            if wifi.radio.ipv4_address_ap:
                break
            time.sleep(0.1)
        address = str(wifi.radio.ipv4_address_ap)
        show_card(templates.Setup(network, password, address), thorough=True)
        buttons.poll() # anything pressed before the page was up

        def tick():
            feed()
            return buttons.poll() == NEW

        if portal.serve(socketpool.SocketPool(wifi.radio), address,
                        "/settings.toml", found, SETUP_IDLE, tick):
            microcontroller.reset()
    finally:
        wifi.radio.stop_ap()

def wait_on_usb(deadline, buttons):
    """Watch for a terminal or a button until it is time to sleep.

    Nothing re-runs the program when a terminal connects, so the only way to greet
    one is to still be running when it arrives. Waiting costs nothing on USB,
    where exit_and_deep_sleep_until_alarms() holds the connection open and
    waits for these same alarms anyway; on battery every second is real, so the
    caller skips it.

    Args:
        deadline: A time.monotonic() value to give up at. The same one the wake
            alarm uses, so watching cannot push the refresh late.
        buttons: The Buttons to watch.

    Returns:
        "quit" if the console was closed deliberately, meaning hand over the
        REPL instead of sleeping; the button pressed; or None.
    """
    while time.monotonic() < deadline:
        if not supervisor.runtime.usb_connected:
            return None # unplugged, so every second is off the battery now
        if supervisor.runtime.serial_connected:
            outcome = settings_tui.run(status=status_lines())
            if outcome == "quit":
                return "quit"
            if outcome == "idle":
                return None # attached but nobody typing; stop offering
            # "disconnected": the terminal went away, so watch for the next
        pressed = buttons.poll()
        if pressed:
            return pressed
        time.sleep(0.05)
    return None

def turn_guide(button, cold, buttons):
    """Open, turn or close the how-to guide.

    It opens by itself the first time the board ever starts, and when NEW is
    held. The page is kept in STATE, so the board can sleep while it is read.

    Args:
        button: As for build_card().
        cold: As for build_card().
        buttons: The Buttons to watch.

    Returns:
        The index of the page to show, or None if the guide is not open.
    """
    page = STATE.guide - GUIDE_OPEN
    if button == NEW and buttons.still_held(NEW, 3):
        page = 0
    elif cold:
        page = 0 if STATE.guide == GUIDE_NEW else -1
    elif page < 0:
        return None
    elif button == NEW:
        page += 1
    elif button == BACK:
        page = max(page - 1, 0)
    elif button or not only_date_due():
        page = -1 # closed, or left open until the next card was due
    if not 0 <= page < len(templates.GUIDE):
        STATE.guide = GUIDE_CLOSED
        return None
    STATE.guide = GUIDE_OPEN + page
    return page

def card_under_guide():
    """Bring back the card the guide covered, or None if a new one is needed."""
    current = STATE.current()
    if not current or not card_day():
        return None # nothing yet, or no clock, which a sync will set
    try:
        return lay_out(current, STATE.revealed)
    except (NoRows, OSError):
        return None

def draw(button, cold, buttons):
    """Do one run's work: the guide or settings page if asked for, or the card."""
    page = card = None
    setup = button == KEEP and buttons.still_held(KEEP, 3)
    if setup:
        STATE.guide = GUIDE_CLOSED
    else:
        reading = STATE.guide >= GUIDE_OPEN
        page = turn_guide(button, cold, buttons)
        closed = reading and page is None and button
        # With no network there are no cards to go to, only the settings.
        setup = page is None and (cold or closed) and not os.getenv("CIRCUITPY_WIFI_SSID")
        if closed and not setup:
            card = card_under_guide()
            if not card:
                seed_random()
                button = None # that press was for the guide
    if setup:
        run_setup(buttons)
        button = None
        cold = False
    try:
        if page is not None:
            card = templates.Guide(page)
        elif not card:
            card = build_card(button, cold)
        if card:
            # Quick refreshes leave ghosting. Midnight's clears it, when the
            # flashing is least likely to bother anyone, and so does every
            # eighth press.
            if button:
                thorough = STATE.presses >= THOROUGH_EVERY - 1
            else:
                day = card_day()
                thorough = cold or (day is not None and day.tm_hour == 0)
            show_card(card, thorough)
            if thorough:
                STATE.presses = 0
            elif button:
                STATE.presses += 1
    except Exception:
        STATE.__init__() # so that BACK never leads to a card nobody saw
        raise
    STATE.save()

def sleep_until(wake_at):
    """Deep sleep until a time.monotonic() value or a button. Does not return."""
    time_alarm = alarm.time.TimeAlarm(monotonic_time=wake_at)
    pin_alarms = [alarm.pin.PinAlarm(pin=pin, value=False) for _, pin in BUTTONS]
    alarm.exit_and_deep_sleep_until_alarms(time_alarm, *pin_alarms)


def main():
    """Do one run: draw, then sleep. Returns only to hand over to the REPL."""

    seed_random()
    battery_voltage() # before the radio or the panel is used

    button = wake_button()
    buttons = Buttons()
    cold = alarm.wake_alarm is None
    if microcontroller.cpu.reset_reason == microcontroller.ResetReason.WATCHDOG and cold:
        # The last run hung. Go again without the network, and if that hangs as
        # well just sleep until the next refresh.
        STATE.crashes = min(STATE.crashes + 1, 2)
        STATE.save()
        print(f"The watchdog ended the last run ({STATE.crashes} in a row)")
        cold = False

    # Offered before the card is drawn, so a terminal need not wait out a
    # refresh. Closing it deliberately falls through to the REPL below; an idle
    # timeout or a vanished terminal carries on with the normal job, so a board
    # plugged in only to charge still draws its card and sleeps.
    console_outcome = None
    if supervisor.runtime.serial_connected:
        console_outcome = settings_tui.run(status=status_lines())

    while console_outcome != "quit":
        watchdog_start()
        try:
            if STATE.crashes < 2:
                draw(button, cold, buttons)
        except Exception as error:
            # An exception escaping here drops to the REPL with the panel
            # still powered and no alarm set, and the battery is flat long
            # before anyone notices the card went stale.
            print(f"Could not draw a card: {error}")
            if supervisor.runtime.serial_connected:
                raise # someone is watching on USB power; let them see it
        finally:
            watchdog_stop()
        if STATE.crashes:
            STATE.crashes = 0
            STATE.save()

        # One deadline for both the wait and the alarm, so time spent watching
        # for a terminal cannot push the next refresh late.
        wake_at = time.monotonic() + next_wake()

        # Skipped after an idle timeout: nobody is at the keyboard, and
        # re-offering would redraw the console over them.
        event = buttons.poll() # pressed while the panel was busy
        if not event and supervisor.runtime.usb_connected and console_outcome != "idle":
            event = wait_on_usb(wake_at, buttons)
        if event == "quit":
            break
        if event:
            seed_random() # laying out a card left a known seed behind
            button, cold = event, False
            continue
        buttons.close()
        sleep_until(wake_at)

    # Falling off the end hands the session to the REPL, which is what someone
    # who closed the settings console asked for.
