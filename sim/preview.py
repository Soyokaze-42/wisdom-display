#!/usr/bin/env python3
"""Render the e-ink cards from wisdom.py to a PNG, on the desktop.

The point is layout fidelity: this imports the real wisdom.py and drives the real
adafruit_display_text and adafruit_bitmap_font against the real fonts, so
glyph metrics, wrapping and anchoring are computed by the code that runs on the
board. Only the hardware underneath is faked.

Not simulated: wifi, NTP, the sheet download, microcontroller.nvm, deep sleep,
and the UC8179 panel. Those are stubbed just hard enough to let wisdom.py import
and build a displayio.Group.

Usage:
    python preview.py                      # random fixture proverb
    python preview.py --longest            # worst case for overflow
    python preview.py --row 3 --hour 14
    python preview.py --secret
    python preview.py --text "..." --passage "Proverbs 1:1" --version WEB
    python preview.py --all -o out/        # every fixture row
    python preview.py --data-dir /Volumes/CIRCUITPY   # use the real board data
"""

import argparse
import calendar
import datetime
import importlib
import os
import struct
import sys
import time
import types
from pathlib import Path as HostPath

SIM_DIR = HostPath(__file__).resolve().parent
PROJECT = SIM_DIR.parent
WIDTH, HEIGHT = 800, 480


# --------------------------------------------------------------------------
# Hardware stubs. Installed into sys.modules before wisdom.py is imported.
# --------------------------------------------------------------------------

class _Pin:
    def __init__(self, name):
        self.name = name
    def __repr__(self):
        return f"<Pin {self.name}>"


class _VPath:
    """Stand-in for adafruit_pathlib.Path that maps device paths onto the host.

    wisdom.py refers to device-absolute paths, which are redirected at the root
    boundary to real host directories.

    Attributes:
        roots: Device prefix to host directory, for /data and /secret_messages.
    """

    roots = {}

    def __init__(self, p):
        self._p = str(p)

    def __truediv__(self, other):
        return _VPath(self._p.rstrip("/") + "/" + str(other))

    def __str__(self):
        return self._p

    def __repr__(self):
        return f"<Path {self._p} -> {self.host()}>"

    def host(self):
        for prefix, root in _VPath.roots.items():
            if self._p == prefix or self._p.startswith(prefix + "/"):
                return str(root) + self._p[len(prefix):]
        return str(PROJECT) + self._p if self._p.startswith("/") else self._p

    def absolute(self):
        return self.host()

    def exists(self):
        return os.path.exists(self.host())

    def read_text(self):
        # FileNotFoundError is an OSError, which is what wisdom.py catches.
        with open(self.host()) as fh:
            return fh.read()

    def write_text(self, text):
        with open(self.host(), "w") as fh:
            fh.write(text)


def _mod(name, **attrs):
    m = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(m, key, value)
    return m


class _RTC:
    def __init__(self):
        self.datetime = time.gmtime()


def _utc_time_module():
    """Build a time module with CircuitPython's semantics.

    CircuitPython has no notion of a host timezone: localtime() and mktime()
    both work in UTC, where CPython's use the machine's local zone. Without
    this every timezone and DST result here would be a lie.

    Returns:
        A module shadowing time, safe to install in sys.modules.
    """
    shim = types.ModuleType("time")
    for attr in dir(time):
        if not attr.startswith("__"):
            setattr(shim, attr, getattr(time, attr))
    shim.localtime = lambda secs=None: time.gmtime(time.time() if secs is None else secs)

    def mktime(t):
        if t[0] < 2000: # as on the board, whose clock starts at 2000 when unset
            raise OverflowError("timestamp out of range for platform time_t")
        return calendar.timegm(t)
    shim.mktime = mktime
    return shim


def install_stubs():
    """Install the fake hardware modules wisdom.py imports."""
    board = _mod("board")
    for pin in ("SCK", "MOSI", "MISO", "D0", "D1", "D2", "D3", "D4", "D5", "D7",
                "CAM_XCLK", "CAM_VSYNC"):
        setattr(board, pin, _Pin(pin))

    class SPI:
        """Refuses a second opening, as the board does while the pins are held."""
        in_use = False
        def __init__(self, *a, **k):
            if SPI.in_use:
                raise ValueError("D8 in use")
            SPI.in_use = True
        def deinit(self):
            SPI.in_use = False

    class DigitalInOut:
        def __init__(self, pin):
            pass
        def switch_to_output(self, value=False):
            pass
        def deinit(self):
            pass

    class Keys:
        """keypad.Keys, with presses scripted by appending to queue."""
        def __init__(self, pins, value_when_pressed, pull):
            self.queue = list(self.at_start)
            self.events = self
        at_start = ()
        def get(self):
            if not self.queue:
                return None
            number, pressed = self.queue.pop(0)
            return type("Event", (), {"key_number": number, "pressed": pressed})()
        def deinit(self):
            pass

    class AnalogIn:
        """Reads battery_volts through the carrier's halving divider."""
        battery_volts = 4.0
        reference_voltage = 3.3
        def __init__(self, pin):
            self.value = int(self.battery_volts / 2 / 3.3 * 65535)
        def deinit(self):
            pass

    class FourWire:
        def __init__(self, *a, **k):
            pass

    class EPaperDisplay:
        def __init__(self, *a, **k):
            self.root_group = None
            self.busy = False
        def refresh(self):
            pass

    class _Radio:
        def connect(self, *a, **k):
            raise OSError("wifi is not simulated")
        def stop_station(self):
            pass

    class Session:
        def __init__(self, *a, **k):
            pass
        def get(self, *a, **k):
            raise OSError("network is not simulated")

    class NTP:
        def __init__(self, *a, **k):
            pass
        @property
        def datetime(self):
            return time.localtime()

    alarm = _mod(
        "alarm",
        wake_alarm=object(),  # truthy => WisdomData skips the weekly sync
        time=_mod("alarm.time", TimeAlarm=lambda **k: None),
        pin=_mod("alarm.pin", PinAlarm=lambda **k: None),
        exit_and_deep_sleep_until_alarms=lambda *a, **k: None,
    )

    sys.modules.update({
        "board": board,
        "analogio": _mod("analogio", AnalogIn=AnalogIn),
        "digitalio": _mod("digitalio", DigitalInOut=DigitalInOut),
        "keypad": _mod("keypad", Keys=Keys),
        "watchdog": _mod("watchdog", WatchDogMode=type("WatchDogMode", (), {"RESET": 1})),
        "busio": _mod("busio", SPI=SPI),
        "fourwire": _mod("fourwire", FourWire=FourWire),
        "epaperdisplay": _mod("epaperdisplay", EPaperDisplay=EPaperDisplay),
        "microcontroller": _mod(
            "microcontroller", nvm=bytearray(512), reset=lambda: None,
            ResetReason=type("ResetReason", (), {"WATCHDOG": "watchdog"}),
            cpu=type("Cpu", (), {"reset_reason": None, "uid": bytes(6)})(),
            watchdog=type("Watchdog", (), {"mode": None, "timeout": None,
                                           "feed": lambda self: None})()),
        "rtc": _mod("rtc", RTC=_RTC),
        "alarm": alarm,
        "wifi": _mod("wifi", radio=_Radio()),
        "socketpool": _mod("socketpool", SocketPool=lambda *a, **k: object()),
        "adafruit_requests": _mod("adafruit_requests", Session=Session),
        "adafruit_ntp": _mod("adafruit_ntp", NTP=NTP),
        "adafruit_pathlib": _mod("adafruit_pathlib", Path=_VPath),
        # Both False so a preview never diverts into the settings console or
        # offer_console(); test_tui.py drives those directly instead.
        "supervisor": _mod("supervisor",
                           runtime=type("Runtime", (), {"serial_connected": False,
                                                        "usb_connected": False,
                                                        "serial_bytes_available": 0})(),
                           reload=lambda: None),
        "time": _utc_time_module(),
    })

    import displayio
    if not hasattr(displayio, "release_displays"):
        displayio.release_displays = lambda: None

    # wisdom.py loads fonts by device-absolute path. Faces are cached here, which
    # the board deliberately does not do -- it drops a rejected face to get the
    # RAM back -- because an audit walks every row against four families and
    # caching turns minutes into seconds. Sharing one face between cards
    # measures the same as reloading it.
    from adafruit_bitmap_font import bitmap_font
    original_load = bitmap_font.load_font
    cache = {}

    def load_font(path, *a, **k):
        path = str(path)
        if path not in cache:
            host = str(PROJECT) + path if path.startswith("/") else path
            cache[path] = original_load(host, *a, **k)
        return cache[path]

    bitmap_font.load_font = load_font


def load_code():
    """Import a fresh wisdom.py, so that it reads the settings again.

    Returns:
        The imported module.
    """
    if str(PROJECT) not in sys.path:
        sys.path.insert(0, str(PROJECT))
    sys.modules.pop("wisdom", None)
    return importlib.import_module("wisdom")


# --------------------------------------------------------------------------
# Rasterizer: walk the displayio tree and blit glyph bitmaps into a PIL image.
# --------------------------------------------------------------------------

def group_scale(node):
    """The scale of a Group itself.

    Label overrides scale to report that of the group inside it, so asking the
    label and then walking into that group would count the same one twice.
    """
    import displayio
    return displayio.Group.scale.fget(node)


def rasterize(group, width=WIDTH, height=HEIGHT):
    """Render a displayio.Group into an image.

    Args:
        group: The card's group.
        width: Panel width in pixels.
        height: Panel height in pixels.

    Returns:
        An (image, bounds) pair, bounds being the pixel extent actually drawn
        as [min_x, min_y, max_x, max_y], including anything past the edge.
    """
    import displayio
    from PIL import Image

    image = Image.new("RGB", (width, height), (255, 255, 255))
    px = image.load()
    bounds = [None, None, None, None]  # min_x, min_y, max_x, max_y

    def note(x, y):
        if bounds[0] is None:
            bounds[0] = bounds[2] = x
            bounds[1] = bounds[3] = y
        else:
            bounds[0] = min(bounds[0], x); bounds[2] = max(bounds[2], x)
            bounds[1] = min(bounds[1], y); bounds[3] = max(bounds[3], y)

    def blit(tg, ax, ay, scale):
        bitmap, palette = tg.bitmap, tg.pixel_shader
        tw, th = tg.tile_width, tg.tile_height
        per_row = max(1, bitmap.width // tw)
        for ty in range(tg.height):
            for tx in range(tg.width):
                index = tg[tx, ty]
                sx0, sy0 = (index % per_row) * tw, (index // per_row) * th
                for j in range(th):
                    for i in range(tw):
                        value = bitmap[sx0 + i, sy0 + j]
                        if palette is not None and palette.is_transparent(value):
                            continue
                        for dy in range(scale):
                            for dx in range(scale):
                                X = ax + (tx * tw + i) * scale + dx
                                Y = ay + (ty * th + j) * scale + dy
                                note(X, Y)
                                if 0 <= X < width and 0 <= Y < height:
                                    px[X, Y] = (0, 0, 0)  # e-ink shows ink black

    def walk(node, ox, oy, scale):
        x = ox + (getattr(node, "x", 0) or 0) * scale
        y = oy + (getattr(node, "y", 0) or 0) * scale
        if isinstance(node, displayio.TileGrid):
            blit(node, x, y, scale)
            return
        child_scale = scale * group_scale(node)
        for i in range(len(node)):
            walk(node[i], x, y, child_scale)

    walk(group, 0, 0, 1)
    return image, bounds


def measure(group):
    """Find a group's bounding box without rasterizing.

    Much faster than rasterize() when all that is wanted is whether the content
    fits on the panel.

    Args:
        group: Any displayio node.

    Returns:
        [min_x, min_y, max_x, max_y], all None if nothing was drawn.
    """
    import displayio
    box = [None, None, None, None]

    def note(x0, y0, x1, y1):
        if box[0] is None:
            box[:] = [x0, y0, x1, y1]
        else:
            box[0] = min(box[0], x0); box[1] = min(box[1], y0)
            box[2] = max(box[2], x1); box[3] = max(box[3], y1)

    def walk(node, ox, oy, scale):
        x = ox + (getattr(node, "x", 0) or 0) * scale
        y = oy + (getattr(node, "y", 0) or 0) * scale
        if isinstance(node, displayio.TileGrid):
            note(x, y,
                 x + node.tile_width * node.width * scale,
                 y + node.tile_height * node.height * scale)
            return
        child_scale = scale * group_scale(node)
        for i in range(len(node)):
            walk(node[i], x, y, child_scale)

    walk(group, 0, 0, 1)
    return box


def measure_content(card_group):
    """Find the bounds of a card's content, skipping the border at child 0.

    The border deliberately spans nearly the whole panel, so measuring it
    alongside the text would say nothing about whether the text fits.

    Args:
        card_group: A card's group, border first.

    Returns:
        [min_x, min_y, max_x, max_y], all None if nothing was drawn.
    """
    boxes = [measure(card_group[i]) for i in range(1, len(card_group))]
    boxes = [b for b in boxes if b[0] is not None]
    if not boxes:
        return [None, None, None, None]
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def mark_overflow(image, bounds):
    """Draw a red rule on any panel edge the content ran past.

    Args:
        image: The rendered card, drawn on in place.
        bounds: The extent from rasterize().

    Returns:
        True if any edge was overrun.
    """
    from PIL import ImageDraw
    if bounds[0] is None:
        return False
    min_x, min_y, max_x, max_y = bounds
    draw = ImageDraw.Draw(image)
    over = False
    if max_y >= HEIGHT:
        draw.line([(0, HEIGHT - 1), (WIDTH - 1, HEIGHT - 1)], fill=(220, 0, 0), width=3); over = True
    if max_x >= WIDTH:
        draw.line([(WIDTH - 1, 0), (WIDTH - 1, HEIGHT - 1)], fill=(220, 0, 0), width=3); over = True
    if min_y < 0:
        draw.line([(0, 0), (WIDTH - 1, 0)], fill=(220, 0, 0), width=3); over = True
    if min_x < 0:
        draw.line([(0, 0), (0, HEIGHT - 1)], fill=(220, 0, 0), width=3); over = True
    return over


# --------------------------------------------------------------------------

def read_rows(data_dir):
    """Read the numbered row files in a directory.

    Args:
        data_dir: Directory of N.tsv files.

    Returns:
        A dict of row number to raw TSV line, header included at 0.
    """
    rows = {}
    for name in os.listdir(data_dir):
        if name.endswith(".tsv"):
            with open(os.path.join(data_dir, name)) as fh:
                rows[int(name[:-4])] = fh.read()
    return rows


# A row for each template, used for its picture in docs/templates.md and as a
# check that its headings choose it.
SAMPLES = {
    "Passage": {"Passage": "Proverbs 15:1", "Text": "A gentle answer turns away "
                "wrath, but a harsh word stirs up anger.", "Version": "WEB"},
    "Cipher": {"Message": "MEET ME BY THE OLD OAK TREE", "Signature": "A friend"},
    "Quote": {"Quote": "I have not failed. I've just found 10,000 ways that won't work.",
              "Author": "Thomas Edison", "Source": "attributed"},
    "Definition": {"Word": "petrichor", "Type": "noun", "Definition": "The earthy "
                   "smell when rain falls on dry ground.",
                   "Example": "She opened the window to let the petrichor in."},
    "Question": {"Question": "What has cities but no houses, forests but no trees, "
                 "and rivers but no water?", "Answer": "A map."},
    "List": {"Title": "Buttermilk Pancakes", "Items": "2 cups flour; 2 tablespoons "
             "sugar; 2 teaspoons baking powder; 2 cups buttermilk; 2 eggs; "
             "4 tablespoons melted butter"},
    "Article": {"Title": "Why Leaves Change", "Text": "As days shorten, trees stop "
                "making chlorophyll. The green fades, and the yellow and orange "
                "pigments that were there all summer finally show through.",
                "Source": "Field notes"},
    "Number": {"Number": "8,849", "Label": "metres above sea level",
               "Detail": "The height of Mount Everest"},
    "Record": {"Plant": "Tomato", "Sow": "March, indoors", "Plant out": "After the "
               "last frost", "Spacing": "60 cm", "Harvest": "July to September"},
}


def document_templates(mod):
    """Draw each of SAMPLES into docs/templates, the same way every time."""
    import random
    folder = PROJECT / "docs" / "templates"
    folder.mkdir(parents=True, exist_ok=True)
    mod.templates.FAMILIES = tuple(
        f for f in mod.templates.FAMILIES if f[0] == "reader")
    mod.borders.BORDERS = (mod.borders.single,)
    mod.clock.datetime = time.gmtime(calendar.timegm((2026, 6, 1, 15, 0, 0)))
    setup = mod.templates.Setup("Display-7A3F", "4815162342", "192.168.4.1")
    rasterize(setup.g)[0].convert("1").save(PROJECT / "docs" / "setup.png", optimize=True)
    for page in range(len(mod.templates.GUIDE)):
        rasterize(mod.templates.Guide(page).g)[0].convert("1").save(
            PROJECT / "docs" / f"guide{page + 1}.png", optimize=True)
    for name, row in SAMPLES.items():
        random.seed(3) # the greeting on Passage
        card = mod.templates.build(row, mod.greetings, lambda x, bottom: [],
                                   dates=mod.date_texts())
        assert type(card).__name__ == name, (name, type(card).__name__)
        image, _ = rasterize(card.g)
        path = folder / f"{name.lower()}.png"
        image.convert("1").save(path, optimize=True)
        print(path)


def main():
    """Render or audit the cards. Returns a process exit status."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--row", type=int, help="fixture row number to render")
    ap.add_argument("--longest", action="store_true", help="row with the longest text")
    ap.add_argument("--all", action="store_true", help="render every row")
    ap.add_argument("--audit", action="store_true",
                    help="measure every row and report those that overflow the panel")
    ap.add_argument("--secret", action="store_true", help="render the Cipher template")
    ap.add_argument("--templates", action="store_true",
                    help="redraw the pictures in docs/templates")
    ap.add_argument("--problem", metavar="TEXT", help="render the Problem card")
    ap.add_argument("--battery", type=float, default=4.0, metavar="VOLTS",
                    help="battery voltage; below 3.5 draws the warning")
    ap.add_argument("--synced-days", type=int, default=0, metavar="N",
                    help="age of the last sync; above 14 draws the warning")
    ap.add_argument("--border", metavar="NAME",
                    help="force a border instead of the random pick; NAME or 'all'")
    ap.add_argument("--family", metavar="NAME",
                    help="force a font family instead of the random pick; "
                         "NAME or 'all'")
    ap.add_argument("--hour", type=int, help="RTC hour in UTC (drives greeting())")
    ap.add_argument("--utc", metavar="'YYYY-MM-DD HH:MM'",
                    help="exact UTC instant; drives greeting(), DST and time_diff()")
    ap.add_argument("--text", help="ad-hoc text instead of a stored proverb")
    ap.add_argument("--passage", default="Proverbs 1:1")
    ap.add_argument("--version", default="WEB")
    ap.add_argument("--data-dir", default=str(SIM_DIR / "fixtures"),
                    help="directory holding data/ and secret_messages/")
    ap.add_argument("-o", "--out", default=str(SIM_DIR / "out"))
    args = ap.parse_args()

    data_dir = HostPath(args.data_dir).expanduser().resolve()
    _VPath.roots = {
        "/data": data_dir / "data",
        "/secret_messages": data_dir / "secret_messages",
    }

    install_stubs()
    mod = load_code()
    wisdom = mod.Source("Wisdom Passages", 1) # cached in /data

    def draw(row):
        """Lay out a row as the board would."""
        return mod.templates.build(row, mod.greetings, mod.notices,
                                   dates=mod.date_texts())

    if args.templates:
        document_templates(mod)
        return 0

    if args.utc:
        parsed = datetime.datetime.strptime(args.utc, "%Y-%m-%d %H:%M")
        mod.clock.datetime = time.gmtime(calendar.timegm(parsed.timetuple()))
    elif args.hour is not None:
        now = list(time.gmtime())
        now[3] = args.hour
        now[4] = 0
        mod.clock.datetime = time.struct_time(tuple(now))
    # Drives the old data warning.
    sys.modules["analogio"].AnalogIn.battery_volts = args.battery
    sys.modules["microcontroller"].nvm[:8] = struct.pack(
        "q", int(calendar.timegm(mod.clock.datetime)) - args.synced_days * 86400)

    known = [name for name, _ in mod.templates.FAMILIES]
    if args.family and args.family != "all" and args.family not in known:
        ap.error(f"unknown family {args.family!r}; choose from "
                 + ", ".join(known) + ", or 'all'")
    # A card picks its family at random, so anything repeatable pins one first.
    chosen_families = known if args.family in (None, "all") else [args.family]

    def pin_family(name):
        """Leave only the named family for the card to choose from."""
        mod.templates.FAMILIES = tuple(
            f for f in mod.templates.FAMILIES if f[0] == name)

    if args.audit:
        rows = read_rows(data_dir / "data")
        limit = HEIGHT - mod.borders.MARGIN
        numbers = sorted(r for r in rows if r > 0)
        print(f"auditing {len(numbers)} rows against a {limit}px content area "
              f"({HEIGHT}px panel less a {mod.borders.MARGIN}px border)")
        families = tuple(mod.templates.FAMILIES)
        clean = True
        for family in chosen_families:
            mod.templates.FAMILIES = families
            pin_family(family)
            bad = []
            for i in numbers:
                box = measure_content(draw(wisdom.get_row(i)).g)
                if box[3] is not None and box[3] > limit:
                    passage = rows[i].split("\t")[0]
                    chars = len(rows[i].split("\t")[1])
                    bad.append((i, box[3], chars, passage))
            if not bad:
                print(f"\n{family}: all rows fit")
                continue
            clean = False
            print(f"\n{family}: {len(bad)} row(s) overflow:\n")
            print(f"  {'row':>5}  {'bottom':>6}  {'chars':>5}  passage")
            for i, bottom, chars, passage in sorted(bad, key=lambda r: -r[1]):
                print(f"  {i:>5}  {bottom:>6}  {chars:>5}  {passage}")
        return 0 if clean else 1

    if args.border and args.border != "all":
        chosen = getattr(mod.borders, args.border, None)
        if chosen is None:
            ap.error(f"unknown border {args.border!r}; choose from "
                     + ", ".join(b.__name__ for b in mod.borders.BORDERS) + ", or 'all'")
        mod.borders.random_border = (
            lambda w, h, fn=chosen: fn(mod.borders.palette(), w, h))

    out = HostPath(args.out)
    targets = []

    if args.border == "all":
        targets = [(b.__name__, args.row) for b in mod.borders.BORDERS]
    elif args.secret:
        targets.append(("secret", None))
    elif args.problem:
        targets.append(("problem", None))
    elif args.text:
        targets.append(("adhoc", None))
    elif args.all:
        rows = read_rows(data_dir / "data")
        targets = [(f"row{i}", i) for i in sorted(rows) if i > 0]
    elif args.longest:
        rows = read_rows(data_dir / "data")
        best = max((i for i in rows if i > 0),
                   key=lambda i: len(rows[i].split("\t")[1]))
        targets.append((f"row{best}-longest", best))
    elif args.row is not None:
        targets.append((f"row{args.row}", args.row))
    else:
        targets.append(("random", None))

    # Every target is rendered in each requested family. Left alone the card
    # keeps its own random pick: one target, one unnamed family.
    if args.family:
        targets = [(f"{name}-{family}" if len(chosen_families) > 1 else name,
                    row, family)
                   for name, row in targets for family in chosen_families]
    else:
        targets = [(name, row, None) for name, row in targets]

    multi = len(targets) > 1 or args.all
    if multi or out.suffix.lower() != ".png":
        out.mkdir(parents=True, exist_ok=True)

    families = tuple(mod.templates.FAMILIES)
    for name, row, family in targets:
        if args.border == "all":
            fn = getattr(mod.borders, name.split("-")[0])
            mod.borders.random_border = (
                lambda w, h, f=fn: f(mod.borders.palette(), w, h))
        mod.templates.FAMILIES = families
        if family:
            pin_family(family)
        if args.problem:
            card = mod.templates.Problem("Nothing to show", args.problem)
        elif args.secret:
            card = draw(mod.Source("Secret Messages", 1).random_row())
        elif args.text:
            card = draw({"Text": args.text, "Passage": args.passage,
                         "Version": args.version})
        else:
            card = draw(wisdom.random_row() if row is None else wisdom.get_row(row))
        image, bounds = rasterize(card.g)
        over = mark_overflow(image, bounds)

        path = out if (not multi and out.suffix.lower() == ".png") else out / f"{name}.png"
        image.save(path)
        extent = "empty" if bounds[0] is None else \
            f"x {bounds[0]}..{bounds[2]}  y {bounds[1]}..{bounds[3]}"
        flag = "  *** OVERFLOWS PANEL ***" if over else ""
        print(f"{path}   {extent}{flag}")


if __name__ == "__main__":
    sys.exit(main())
