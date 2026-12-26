"""A serial settings console for the proverbs display.

A terminal attached to the board's USB serial port while it is awake gets this
instead of the REPL. It reads and rewrites settings.toml in place, preserving
comments and any keys it does not manage.

Everything is drawn with plain ASCII and the handful of ANSI sequences below,
because serial terminals vary far more than emulators do.

Attributes:
    SETTINGS: Every setting the console edits; wisdom.py reads its defaults and
        bounds from here too, so the two cannot disagree.
"""

import os
import sys
import time

ESC = "\x1b"
CLEAR = ESC + "[2J" + ESC + "[H"
REVERSE = ESC + "[7m"
DIM = ESC + "[2m"
NORMAL = ESC + "[0m"

WIDTH = 64
IDLE_TIMEOUT = 180 # seconds before an unattended session gives up and sleeps
ERROR_PAUSE = 1.2 # how long a validation complaint stays on screen


def _pad(text, width):
    """Left justify text to width. MicroPython has no str.ljust."""
    text = str(text)
    if len(text) >= width:
        return text[:width]
    return text + " " * (width - len(text))


def parse_offset(text):
    """Read an offset from UTC such as "-6", "5:30" or "5.75".

    Args:
        text: Hours, with any part of an hour as minutes or a decimal.

    Returns:
        The offset in minutes.

    Raises:
        ValueError: The text is unusable; the message is shown to the user.
    """
    text = text.strip()
    body = text[1:] if text[:1] in ("+", "-") else text
    hours, colon, rest = body.partition(":")
    try:
        if not body[:1].isdigit() or colon and not (rest.isdigit() and len(rest) == 2):
            raise ValueError
        minutes = int(hours) * 60 + int(rest) if colon else round(float(body) * 60)
    except (ValueError, OverflowError):
        raise ValueError("hours please, as in -6 or 5:30")
    if colon and int(rest) >= 60 or minutes % 15:
        raise ValueError("part hours must be :15, :30 or :45")
    return -minutes if text[0] == "-" else minutes


def format_offset(minutes):
    """Write an offset in minutes the short way, as in "-6" or "5:30"."""
    text = ("-" if minutes < 0 else "") + str(abs(minutes) // 60)
    return text + (":%02d" % (abs(minutes) % 60) if minutes % 60 else "")


def parse_hours(text):
    """Read a stretch of the day such as "17-21", which may cross midnight.

    Args:
        text: Two hours, 0 to 24, the second not included.

    Returns:
        A (first, end) pair.

    Raises:
        ValueError: The text is unusable; the message is shown to the user.
    """
    first, _, end = text.partition("-")
    try:
        first, end = int(first.strip()), int(end.strip())
    except ValueError:
        raise ValueError("hours look like Tab:5@17-21")
    if not 0 <= first <= 23 or not 0 <= end <= 24 or first == end:
        raise ValueError("hours must be two different ones, 0 to 24")
    return first, end


def parse_sheets(raw):
    """Read a list of sheet tabs and their weights.

    Args:
        raw: Text such as "Wisdom Passages:99, Riddles:5@17-21". A tab with no
            weight counts as 1. Hours after an @ limit it to part of the day.

    Returns:
        A list of (tab name, weight, hours) in the order given, hours being a
        (first, end) pair or None for all day.

    Raises:
        ValueError: The text is unusable; the message is shown to the user.
    """
    sheets = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        name, weight, hours = part, 1, None
        if ":" in part:
            name, text = part.rsplit(":", 1)
            name = name.strip()
            text, at, when = text.partition("@")
            if at:
                hours = parse_hours(when)
            try:
                weight = int(text.strip())
            except ValueError:
                raise ValueError("a weight must be a whole number, as in Tab:5")
        if not name:
            raise ValueError("a tab name is missing")
        if not 0 <= weight <= 100000:
            raise ValueError("weights must be 0 to 100000")
        if name in [seen for seen, _, _ in sheets]:
            raise ValueError(name + " is listed twice")
        sheets.append((name, weight, hours))
    if not any(weight for _, weight, _ in sheets):
        raise ValueError("at least one tab needs a weight above 0")
    return sheets


class Setting:
    """One editable key, with everything needed to validate and show it.

    Attributes:
        key: The settings.toml key.
        label: Name shown on the list.
        kind: One of "text", "secret", "offset" or "choice".
        default: Value used when the key is absent or unusable.
        options: Permitted values, for "choice".
        low: Smallest permitted value in hours, for "offset".
        high: Largest permitted value in hours, for "offset".
        note: One line of help shown under the list.
    """

    def __init__(self, key, label, kind, default, options=None, low=None, high=None,
                 note=""):
        self.key = key
        self.label = label
        self.kind = kind
        self.default = default
        self.options = options or ()
        self.low = low
        self.high = high
        self.note = note

    def display(self, value):
        """Render a value for the list, masking secrets.

        Args:
            value: The stored value.

        Returns:
            A string safe to put on screen.
        """
        if self.kind == "secret":
            return "*" * len(str(value)) if value else "(not set)"
        if value == "" or value is None:
            return "(not set)"
        text = str(value)
        return text if len(text) <= 32 else text[:29] + "..."

    def parse(self, raw):
        """Turn typed text into a stored value.

        Args:
            raw: What the user typed.

        Returns:
            The value to store: for "offset" an int, or text such as "5:30" if
            it is not whole hours, one of options for "choice",
            a sorted comma separated string for REFRESH_HOURS, the bare id for
            SHEET_ID, tidied "tab:weight" pairs for SHEETS, else the text.

        Raises:
            ValueError: The text is unusable; the message is shown to the user.
        """
        raw = raw.strip()
        if self.kind == "offset":
            minutes = parse_offset(raw)
            if self.low is not None and minutes < self.low * 60:
                raise ValueError("must be at least " + str(self.low))
            if self.high is not None and minutes > self.high * 60:
                raise ValueError("must be at most " + str(self.high))
            # settings.toml has no fractions here, so those are kept as text.
            return format_offset(minutes) if minutes % 60 else minutes // 60
        if self.kind == "choice":
            for option in self.options:
                if raw.lower() == option.lower():
                    return option
            raise ValueError("one of " + ", ".join(self.options))
        if self.key == "SHEET_ID" and raw:
            # A pasted link is easier to come by than the id inside it.
            if "/d/" in raw:
                raw = raw.split("/d/", 1)[1].split("/")[0].split("?")[0]
            allowed = ("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
                       "0123456789-_")
            if len(raw) < 20 or any(char not in allowed for char in raw):
                raise ValueError("paste the sheet's link, or the id from it")
            return raw
        if self.key == "SHEETS":
            return ", ".join([
                name + ":" + str(weight) + ("@%d-%d" % hours if hours else "")
                for name, weight, hours in parse_sheets(raw)])
        if self.key == "REFRESH_HOURS":
            hours = []
            for part in raw.split(","):
                part = part.strip()
                if not part:
                    continue
                try:
                    hour = int(part)
                except ValueError:
                    raise ValueError("comma separated hours, 0 to 23")
                if not 0 <= hour <= 23:
                    raise ValueError("hours must be 0 to 23")
                hours.append(hour)
            if not hours:
                raise ValueError("at least one hour is needed")
            return ",".join([str(h) for h in sorted(hours)])
        return raw


SETTINGS = (
    Setting("CIRCUITPY_WIFI_SSID", "Wi-Fi network", "text", "",
            note="the network the board syncs the sheet over"),
    Setting("CIRCUITPY_WIFI_PASSWORD", "Wi-Fi password", "secret", ""),
    Setting("TZ_OFFSET", "UTC offset, standard time", "offset", -6, low=-12, high=14,
            note="hours in winter time; -6 is US Central, 5:30 India"),
    Setting("TZ_DST_RULE", "Daylight saving", "choice", "US", options=("US", "EU", "AU", "NZ", "none"),
            note="EU includes the UK; none is standard time all year"),
    Setting("SHEETS", "Tabs and weights", "text",
            "Wisdom Passages:99, Secret Messages:1",
            note="tab:weight, tab:weight@17-21; 0 is off, hours are optional"),
    Setting("REFRESH_HOURS", "Refresh hours, local", "text", "6,12,17,21",
            note="comma separated local hours to wake and redraw"),
    Setting("SHEET_ID", "Google Sheet", "text",
            "",
            note="link or id, shared by link; r afterwards to fetch it"),
)


# ---------------------------------------------------------------------------
# settings.toml, read and rewritten by hand: CircuitPython has no toml writer.
# ---------------------------------------------------------------------------

def _unquote(raw):
    """Turn a TOML right hand side into a string or int."""
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
        body = raw[1:-1]
        out = ""
        index = 0
        while index < len(body):
            char = body[index]
            if char == "\\" and index + 1 < len(body):
                index += 1
                char = body[index]
            out += char
            index += 1
        return out
    try:
        return int(raw)
    except ValueError:
        return raw


def _quote(value):
    """Turn a value into a TOML right hand side, escaping as needed."""
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return '"' + text + '"'


def read_settings(path):
    """Read every managed setting from the file.

    Straight from the file rather than os.getenv, which is cached from boot and
    so would not show an edit made in this session.

    Args:
        path: Path to settings.toml.

    Returns:
        A dict of every key in SETTINGS, absent ones filled with defaults.
    """
    values = {}
    try:
        with open(path) as handle:
            for line in handle:
                line = line.strip()
                if not line or line[0] == "#" or "=" not in line:
                    continue
                key, raw = line.split("=", 1)
                values[key.strip()] = _unquote(raw)
    except OSError:
        pass
    result = {}
    for setting in SETTINGS:
        result[setting.key] = values.get(setting.key, setting.default)
    return result


def write_settings(path, values):
    """Rewrite settings.toml, keeping comments and unmanaged keys.

    Args:
        path: Path to settings.toml.
        values: A dict holding every key in SETTINGS.

    Raises:
        OSError: The filesystem is read only, which is what boot.py leaves it
            as when the host holds write access.
    """
    try:
        with open(path) as handle:
            existing = handle.read().split("\n")
    except OSError:
        existing = []

    managed = [setting.key for setting in SETTINGS]
    lines = []
    seen = []
    for line in existing:
        stripped = line.strip()
        if stripped and stripped[0] != "#" and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in managed:
                lines.append(key + " = " + _quote(values[key]))
                seen.append(key)
                continue
        lines.append(line)
    for key in managed:
        if key not in seen:
            lines.append(key + " = " + _quote(values[key]))

    text = "\n".join(lines)
    if not text.endswith("\n"):
        text += "\n"
    # Written beside the real file and swapped, so an interrupted save cannot
    # leave settings.toml truncated and the board unable to find its network.
    temp = path + ".new"
    with open(temp, "w") as handle:
        handle.write(text)
    try:
        os.remove(path)
    except OSError:
        pass
    os.rename(temp, path)


# ---------------------------------------------------------------------------
# Console
# ---------------------------------------------------------------------------

class SerialConsole:
    """The board end of the console: USB serial in, USB serial out."""

    def __init__(self):
        import supervisor
        self.supervisor = supervisor

    def write(self, text):
        sys.stdout.write(text)

    def connected(self):
        return self.supervisor.runtime.serial_connected

    def read_key(self, timeout=None):
        """Wait for one keystroke.

        Args:
            timeout: Seconds to wait, or None to wait forever.

        Returns:
            A key name, or None if the timeout passed or the terminal went away.
        """
        deadline = None if timeout is None else time.monotonic() + timeout
        while not self.supervisor.runtime.serial_bytes_available:
            if deadline is not None and time.monotonic() > deadline:
                return None
            if not self.connected():
                return None
            time.sleep(0.02)
        char = sys.stdin.read(1)
        if char != ESC:
            return char
        # An escape alone means escape; followed by [A and so on it is an arrow.
        time.sleep(0.01)
        if not self.supervisor.runtime.serial_bytes_available:
            return "esc"
        bracket = sys.stdin.read(1)
        if bracket != "[":
            return "esc"
        final = sys.stdin.read(1)
        return {"A": "up", "B": "down", "C": "right", "D": "left"}.get(final, "esc")


# ---------------------------------------------------------------------------
# Screens
# ---------------------------------------------------------------------------

def _rule(char="-"):
    """One horizontal divider, the width of the screen."""
    return "  " + char * WIDTH + "\r\n"


def _draw(console, values, selected, status, message, dirty):
    """Redraw the whole screen: the settings list, the status block and help.

    Args:
        console: The terminal to write to.
        values: Current value of every key in SETTINGS.
        selected: Index of the highlighted row.
        status: Live (label, value) pairs to show, or None.
        message: A one line notice to show under the help, or "".
        dirty: Whether there are unsaved changes.
    """
    out = [CLEAR]
    out.append("  Proverbs Display" + DIM + "   settings" + NORMAL + "\r\n")
    out.append(_rule("="))
    for index, setting in enumerate(SETTINGS):
        marker = " >" if index == selected else "  "
        row = _pad(setting.label, 28) + setting.display(values[setting.key])
        if index == selected:
            out.append("  " + marker + REVERSE + " " + _pad(row, WIDTH - 4) + NORMAL + "\r\n")
        else:
            out.append("  " + marker + " " + row + "\r\n")
    out.append(_rule())
    note = SETTINGS[selected].note
    out.append("  " + DIM + _pad(note, WIDTH) + NORMAL + "\r\n")
    if status:
        out.append(_rule())
        for label, value in status:
            out.append("   " + _pad(label, 16) + str(value) + "\r\n")
    out.append(_rule("="))
    out.append("  " + DIM + "up/down move   enter edit   s save   r save+restart"
               "   q quit to REPL" + NORMAL + "\r\n")
    if message:
        out.append("  " + message + "\r\n")
    elif dirty:
        out.append("  unsaved changes\r\n")
    else:
        out.append("\r\n")
    console.write("".join(out))


def _edit(console, setting, current):
    """Prompt for a new value for one setting.

    Args:
        console: The terminal to read and draw on.
        setting: The Setting being edited.
        current: Its stored value, offered as the starting point.

    Returns:
        The new value, or None if cancelled or timed out.
    """
    if setting.kind == "choice":
        options = list(setting.options)
        try:
            index = options.index(current)
        except ValueError:
            index = 0
        while True:
            console.write("\r\n  " + setting.label + ": " + REVERSE + " "
                          + options[index] + " " + NORMAL
                          + DIM + "   left/right change, enter accept, esc cancel"
                          + NORMAL + "   \r")
            key = console.read_key(IDLE_TIMEOUT)
            if key in ("left", "up"):
                index = (index - 1) % len(options)
            elif key in ("right", "down", " "):
                index = (index + 1) % len(options)
            elif key in ("\r", "\n"):
                return options[index]
            elif key in ("esc", None):
                return None

    buffer = "" if setting.kind == "secret" else str(current)
    while True:
        shown = "*" * len(buffer) if setting.kind == "secret" else buffer
        console.write("\r\n  " + setting.label + ": " + shown + "_"
                      + DIM + "   enter accept, esc cancel, ctrl-u clear"
                      + NORMAL + "    \r")
        key = console.read_key(IDLE_TIMEOUT)
        if key is None or key == "esc":
            return None
        if key in ("\r", "\n"):
            try:
                return setting.parse(buffer)
            except ValueError as error:
                console.write("\r\n  " + str(error) + "\r\n")
                time.sleep(ERROR_PAUSE)
                continue
        if key in ("\x7f", "\x08"):
            buffer = buffer[:-1]
        elif key == "\x15": # ctrl-u
            buffer = ""
        elif key == "\x03": # ctrl-c
            return None
        elif len(key) == 1 and " " <= key <= "~":
            buffer += key


def _save(path, values):
    """Write the settings, turning a failure into a message.

    Args:
        path: Path to settings.toml.
        values: A dict holding every key in SETTINGS.

    Returns:
        A (saved, message) pair. A read only filesystem is reported rather than
        raised, so a save attempt cannot take the console down.
    """
    try:
        write_settings(path, values)
        return True, "saved to " + path
    except OSError as error:
        # The usual cause: boot.py handed the filesystem to the host, so the
        # microcontroller cannot write to it.
        return False, "could not write " + path + " (" + str(error) + ")"


def run(path="/settings.toml", status=None, console=None):
    """Take over the serial session with the settings console.

    Args:
        path: Path to settings.toml.
        status: Live (label, value) pairs to show, or None.
        console: The terminal to drive; a SerialConsole by default.

    Returns:
        How the session ended, which decides what the caller does next:

        "quit"
            The user closed the console on purpose, so hand them the REPL
            rather than drawing a card and deep sleeping, which would take
            the USB connection down with it.
        "idle"
            Nothing typed for IDLE_TIMEOUT, probably a board plugged in to
            charge, so get on with the normal job.
        "disconnected"
            The terminal went away.
    """
    if console is None:
        console = SerialConsole()
    values = read_settings(path)
    selected = 0
    message = ""
    dirty = False

    while True:
        _draw(console, values, selected, status, message, dirty)
        message = ""
        key = console.read_key(IDLE_TIMEOUT)

        if key is None:
            if hasattr(console, "connected") and not console.connected():
                return "disconnected"
            console.write(CLEAR + "  nothing typed, carrying on\r\n")
            return "idle"
        if key in ("up", "k"):
            selected = (selected - 1) % len(SETTINGS)
        elif key in ("down", "j"):
            selected = (selected + 1) % len(SETTINGS)
        elif key in ("\r", "\n", "right"):
            setting = SETTINGS[selected]
            new = _edit(console, setting, values[setting.key])
            if new is not None and new != values[setting.key]:
                values[setting.key] = new
                dirty = True
        elif key in ("s", "r"):
            written, message = _save(path, values)
            dirty = dirty and not written
            if key == "r" and written:
                console.write(CLEAR + "  restarting\r\n")
                import supervisor
                supervisor.reload()
        elif key == "q":
            if dirty:
                message = "unsaved changes: q again to discard, s to save and quit"
                _draw(console, values, selected, status, message, dirty)
                answer = console.read_key(IDLE_TIMEOUT)
                if answer == "s":
                    written, message = _save(path, values)
                    if not written:
                        continue # keep the changes and show why it failed
                    dirty = False
                elif answer != "q":
                    continue
            console.write(CLEAR + "  settings console closed.\r\n"
                          "  Ctrl-D reloads and brings it back; the card is drawn"
                          " on the next wake.\r\n\r\n")
            return "quit"
